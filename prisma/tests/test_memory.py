import asyncio
import hashlib
import os
from contextlib import suppress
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

    def bucket(request: httpx2.Request) -> httpx2.Response:
        assert "Authorization" not in request.headers
        if request.method == "PUT":
            assert request.content == original
            assert (request.headers.get("x-ms-blob-type") == "BlockBlob") == azure
            return httpx2.Response(200)
        return httpx2.Response(200, stream=httpx2.ByteStream(b"x" * len(original)))

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(bucket)) as client:
        url = "https://bucket.test/checkpoint"
        await upload(client, url, azure, archive)
        with pytest.raises(ValueError, match="integrity"):
            await download(client, url, tmp_path / "download", receipt)
    assert (memory / "file").read_bytes() == b"memory"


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
