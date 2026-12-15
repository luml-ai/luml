import asyncio
import hashlib
import json
import os
from contextlib import suppress
from functools import partial
from pathlib import Path
from uuid import uuid4
from zipfile import ZipFile, ZipInfo

import httpx2
import pytest

from luml_prisma.memory import (
    download,
    install_checkpoint,
    pack_folder,
    recover_restore,
    transfer_memory,
    upload,
)
from luml_prisma.updates import WorkGate


@pytest.mark.parametrize(
    "name", ["../outside", "/absolute", "safe/../outside", "bad//path"]
)
def test_invalid_archive_preserves_current_folder(tmp_path: Path, name: str) -> None:
    memory = tmp_path / "memory"
    memory.mkdir()
    (memory / "keep").write_text("unchanged")
    archive = tmp_path / "archive"
    with ZipFile(archive, "w") as output:
        output.writestr("valid", b"first")
        output.writestr(name, b"invalid")
    with pytest.raises(ValueError, match="archive path"):
        install_checkpoint(memory, archive, uuid4())
    assert [item.name for item in memory.iterdir()] == ["keep"]
    assert (memory / "keep").read_text() == "unchanged"
    assert not (tmp_path / "outside").exists()


def test_links_are_rejected_on_backup_and_restore(tmp_path: Path) -> None:
    memory = tmp_path / "memory"
    memory.mkdir()
    identity = tmp_path / "identity"
    identity.touch()
    (memory / "linked").symlink_to(identity)
    archive = tmp_path / "archive"
    with pytest.raises(ValueError, match="link"):
        pack_folder(memory, archive)
    with ZipFile(archive, "w") as output:
        link = ZipInfo("alias")
        link.external_attr = 0o120777 << 16
        output.writestr(link, "../identity")
    with pytest.raises(ValueError, match="archive entry"):
        install_checkpoint(memory, archive, uuid4())
    assert (memory / "linked").is_symlink()


def test_backup_rejects_hard_link_to_external_file(tmp_path: Path) -> None:
    memory = tmp_path / "memory"
    memory.mkdir()
    private = tmp_path / "private"
    private.write_bytes(b"private file contents")
    (memory / "alias").hardlink_to(private)
    with pytest.raises(ValueError, match="link"):
        pack_folder(memory, tmp_path / "archive")


def test_changed_directory_cannot_capture_outside_memory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    memory = tmp_path / "memory"
    nested = memory / "nested"
    nested.mkdir(parents=True)
    (nested / "local").touch()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "private").touch()
    mkdir = ZipFile.mkdir

    def replace_directory(
        output: ZipFile, name: str | ZipInfo, mode: int = 0o777
    ) -> None:
        mkdir(output, name, mode)
        try:
            nested.rename(tmp_path / "original")
        except PermissionError:
            if os.name == "nt":
                return  # An open Windows directory can deny renames.
            raise
        nested.symlink_to(outside, target_is_directory=True)

    monkeypatch.setattr(ZipFile, "mkdir", replace_directory)
    archive = tmp_path / "archive"
    with suppress(OSError, ValueError):
        pack_folder(memory, archive)
    with ZipFile(archive) as checkpoint:
        assert "nested/private" not in checkpoint.namelist()


@pytest.mark.parametrize("already_installed", [False, True])
def test_recover_interrupted_restore(tmp_path: Path, already_installed: bool) -> None:
    memory = tmp_path / "memory"
    journal = tmp_path / ".memory-restore"
    previous = journal / "previous"
    previous.mkdir(parents=True)
    (previous / "old").touch()
    operation = str(uuid4())
    (journal / "id").write_text(operation)
    if already_installed:
        memory.mkdir()
        (memory / "restored").touch()
    recover_restore(memory)
    assert not journal.exists()
    marker = tmp_path / ".last-memory-restore"
    if already_installed:
        assert (memory / "restored").exists()
        assert marker.read_text() == operation
    else:
        assert (memory / "old").exists()
        assert not marker.exists()


async def test_restore_withdrawn_while_work_uses_memory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    memory = tmp_path / "memory"
    memory.mkdir()
    (memory / "note").write_text("current")
    downloaded = asyncio.Event()
    work = WorkGate()
    pending = True

    async def fetch(
        bucket: httpx2.AsyncClient, url: str, archive: Path, receipt: object
    ) -> None:
        with ZipFile(archive, "w") as checkpoint:
            checkpoint.writestr("note", "obsolete")
        downloaded.set()

    def platform(request: httpx2.Request) -> httpx2.Response:
        if pending:
            return httpx2.Response(200, json={"url": "https://bucket.test/checkpoint"})
        return httpx2.Response(404)

    monkeypatch.setattr("luml_prisma.memory.download", fetch)
    async with (
        asyncio.timeout(3),
        httpx2.AsyncClient(
            base_url="https://platform.test", transport=httpx2.MockTransport(platform)
        ) as client,
    ):
        async with work.running():
            restore = asyncio.create_task(
                transfer_memory(client, memory, uuid4(), work.memory, restore=True)
            )
            await downloaded.wait()
            pending = False
        with pytest.raises(ValueError, match="unavailable"):
            await restore
    assert (memory / "note").read_text() == "current"


@pytest.mark.parametrize("azure", [False, True])
async def test_archive_transfer_and_corrupt_download(
    tmp_path: Path, azure: bool
) -> None:
    memory = tmp_path / "memory"
    memory.mkdir()
    (memory / "file").write_bytes(b"memory")
    archive = tmp_path / "archive"
    packed = pack_folder(memory, archive)
    original = archive.read_bytes()
    receipt = {"size": len(original), "sha256": hashlib.sha256(original).hexdigest()}

    assert packed == receipt
    (memory / "file").write_bytes(b"edited")
    replacement = tmp_path / "replacement"
    assert pack_folder(memory, replacement)["size"] == packed["size"]

    def bucket(request: httpx2.Request) -> httpx2.Response:
        assert "Authorization" not in request.headers
        if request.method == "PUT":
            assert request.content == original
            assert (request.headers.get("x-ms-blob-type") == "BlockBlob") == azure
            return httpx2.Response(200)
        return httpx2.Response(200, stream=httpx2.ByteStream(replacement.read_bytes()))

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(bucket)) as client:
        url = "https://bucket.test/checkpoint"
        await upload(client, url, azure, archive)
        with pytest.raises(ValueError, match="integrity"):
            await download(client, url, tmp_path / "download", receipt)
    assert (memory / "file").read_bytes() == b"edited"


@pytest.mark.parametrize("recorded_size", [3, 5])
async def test_restore_rejects_wrong_size_even_with_a_matching_checksum(
    tmp_path: Path, recorded_size: int
) -> None:
    data = b"data"
    receipt = {"size": recorded_size, "sha256": hashlib.sha256(data).hexdigest()}

    def bucket(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, stream=httpx2.ByteStream(data))

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(bucket)) as client:
        with pytest.raises(ValueError, match="recorded size|integrity"):
            await download(
                client, "https://bucket.test/archive", tmp_path / "zip", receipt
            )


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        ("bad_xml", "Invalid multipart upload response"),
        ("missing_id", "Missing checkpoint upload ID"),
        ("bad_range", "Invalid checkpoint upload range"),
        ("missing_etag", "part ETag"),
        ("missing_block", "block ID"),
        ("incomplete", "Incomplete checkpoint upload"),
        ("refused", "Bucket refused"),
        ("unavailable", "Bucket unavailable"),
        ("embedded_error", "Bucket refused"),
    ],
)
async def test_multipart_failure_never_records_a_checkpoint(
    tmp_path: Path, failure: str, reason: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    memory = tmp_path / "memory"
    memory.mkdir()
    azure = failure == "missing_block"
    url = "https://bucket.test/checkpoint"

    def platform(request: httpx2.Request) -> httpx2.Response:
        assert request.url.path.endswith("/transfer")
        body = json.loads(request.content)
        if not azure and "upload_id" not in body:
            return httpx2.Response(200, json={"multipart": True, "url": url})
        if not azure:
            assert body["upload_id"] == "upload"
        size = body["size"] - 1 if failure == "incomplete" else body["size"]
        part = {
            "part_number": 1,
            "start_byte": 1 if failure == "bad_range" else 0,
            "end_byte": size - 1,
            "part_size": size,
            "url": url,
        }
        return httpx2.Response(
            200,
            json={
                "multipart": True,
                "azure": azure,
                "parts": [part],
                "complete_url": url + "?complete",
            },
        )

    def bucket(request: httpx2.Request) -> httpx2.Response:
        assert "Authorization" not in request.headers
        if request.method == "PUT":
            headers = {} if failure == "missing_etag" else {"ETag": "part"}
            return httpx2.Response(200, headers=headers)
        if request.url.query:
            if failure == "embedded_error":
                return httpx2.Response(
                    200, text="<Error><Code>InvalidPart</Code></Error>"
                )
            return httpx2.Response(503 if failure == "unavailable" else 403)
        if failure == "bad_xml":
            return httpx2.Response(200, text="invalid")
        identifier = "" if failure == "missing_id" else "<UploadId>upload</UploadId>"
        return httpx2.Response(
            200,
            text=f"<InitiateMultipartUploadResult>{identifier}</InitiateMultipartUploadResult>",
        )

    async with httpx2.AsyncClient(
        base_url="https://platform.test",
        headers={"Authorization": "Bearer test"},
        transport=httpx2.MockTransport(platform),
    ) as client:
        monkeypatch.setattr(
            httpx2,
            "AsyncClient",
            partial(httpx2.AsyncClient, transport=httpx2.MockTransport(bucket)),
        )
        with pytest.raises(ValueError, match=reason):
            await transfer_memory(client, memory, uuid4(), WorkGate(), restore=False)


async def test_bucket_transfer_uses_proxy_settings_without_netrc_credentials(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    netrc = tmp_path / "netrc"
    netrc.write_text("machine bucket.test login user password secret\n")
    netrc.chmod(0o600)
    monkeypatch.setenv("NETRC", str(netrc))
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("NO_PROXY", "")
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.test:3128")
    memory = tmp_path / "memory"
    memory.mkdir()
    url = "https://bucket.test/checkpoint"
    seen: list[httpx2.Request] = []

    async def fetch(
        bucket: httpx2.AsyncClient, address: str, archive: Path, receipt: object
    ) -> None:
        request = bucket.build_request("GET", address)
        auth_flow = bucket._build_request_auth(request).sync_auth_flow(request)
        seen.append(next(auth_flow))
        assert bucket._transport_for_url(request.url) is not bucket._transport
        raise httpx2.ConnectError("proxy unavailable")

    def platform(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json={"url": url})

    monkeypatch.setattr("luml_prisma.memory.download", fetch)
    async with httpx2.AsyncClient(
        base_url="https://platform.test", transport=httpx2.MockTransport(platform)
    ) as client:
        with pytest.raises(ValueError, match="Bucket unavailable"):
            await transfer_memory(client, memory, uuid4(), WorkGate(), restore=True)
    [request] = seen
    assert "Authorization" not in request.headers
