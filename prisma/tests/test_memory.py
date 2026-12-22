import asyncio
import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import threading
from collections.abc import AsyncIterator
from contextlib import suppress
from functools import partial
from pathlib import Path
from typing import BinaryIO
from uuid import UUID, uuid4
from zipfile import ZipFile, ZipInfo

import httpx2
import pytest

from luml_prisma.memory import (
    CHUNK_SIZE,
    download,
    install_checkpoint,
    pack_folder,
    recover_memory,
    recover_restore,
    temporary_checkpoint,
    transfer_memory,
    upload,
    upload_checkpoint,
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


@pytest.mark.parametrize("change", ["withdrawn", "completed", "replaced"])
async def test_restore_withdrawn_while_work_uses_memory(
    change: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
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
        if not pending and change != "replaced":
            return httpx2.Response(404 if change == "withdrawn" else 204)
        return httpx2.Response(
            200,
            json={
                "url": "https://bucket.test/checkpoint",
                "receipt": {"size": 1 if pending else 2, "sha256": "a" * 64},
            },
        )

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


@pytest.mark.parametrize("azure", [False, True])
async def test_multipart_retries_only_the_unconfirmed_range(
    tmp_path: Path, azure: bool
) -> None:
    archive = tmp_path / "snapshot"
    archive.write_bytes(b"firstfinal")
    parts = [
        {
            "part_number": n + 1,
            "part_size": 5,
            "start_byte": n * 5,
            "end_byte": n * 5 + 4,
            "url": f"https://bucket.test/checkpoint?blockid={n}",
        }
        for n in range(2)
    ]
    details = {
        "azure": azure,
        "parts": parts,
        "multipart": True,
        "complete_url": "https://bucket.test/complete",
    }
    writes: list[tuple[str, bytes]] = []
    completed: list[bytes] = []

    def store(request: httpx2.Request) -> httpx2.Response:
        if request.url.path == "/complete":
            completed.append(request.content)
            if azure:
                return httpx2.Response(201)
            return httpx2.Response(200, text="<CompleteMultipartUploadResult/>")
        block = request.url.params["blockid"]
        writes.append((block, request.content))
        if len(writes) == 2:
            raise httpx2.ReadError("Part stored, response lost")
        return httpx2.Response(200, headers={"ETag": f"part-{block}"})

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(store)) as bucket:
        await upload_checkpoint(bucket, details, archive)
    assert writes == [("0", b"first"), ("1", b"final"), ("1", b"final")]
    assert len(completed) == 1


@pytest.mark.parametrize(
    "failure", ["disconnect", "overloaded", "forbidden", "offline"]
)
async def test_snapshot_put_is_bounded_and_replays_the_same_data(
    tmp_path: Path, failure: str
) -> None:
    archive = tmp_path / "snapshot"
    archive.write_bytes(b"unchanged")
    attempts: list[bytes] = []

    def store(request: httpx2.Request) -> httpx2.Response:
        attempts.append(request.content)
        if failure == "forbidden":
            return httpx2.Response(403)
        if failure == "offline":
            return httpx2.Response(503)
        if len(attempts) == 1:
            if failure == "disconnect":
                raise httpx2.WriteError("Disconnected during upload")
            return httpx2.Response(429)
        return httpx2.Response(201)

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(store)) as bucket:
        put = upload(bucket, "https://bucket.test/file", True, archive)
        if failure in ("forbidden", "offline"):
            with pytest.raises(ValueError, match="Bucket"):
                await put
            count = 1 if failure == "forbidden" else 3
        else:
            await put
            count = 2
    assert attempts == [b"unchanged"] * count


async def test_download_restarts_after_a_partial_stream(tmp_path: Path) -> None:
    data = b"m" * CHUNK_SIZE + b"tail"
    archive = tmp_path / "snapshot"
    receipt = {"size": len(data), "sha256": hashlib.sha256(data).hexdigest()}
    attempts = 0

    class Broken(httpx2.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            yield data[:CHUNK_SIZE]
            raise httpx2.ReadError("Disconnected during download")

    def get(request: httpx2.Request) -> httpx2.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx2.Response(200, stream=Broken())
        assert archive.read_bytes() == data[:CHUNK_SIZE]
        return httpx2.Response(200, stream=httpx2.ByteStream(data))

    async with httpx2.AsyncClient(transport=httpx2.MockTransport(get)) as bucket:
        await download(bucket, "https://bucket.test/file", archive, receipt)
    assert attempts == 2
    assert archive.read_bytes() == data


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


def test_backup_rejects_a_file_modified_during_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    memory = tmp_path / "memory"
    memory.mkdir()
    note = memory / "note"
    note.write_text("before")
    copy = shutil.copyfileobj

    def change(reader: BinaryIO, writer: BinaryIO, length: int) -> None:
        copy(reader, writer, length)
        note.write_text("changed")

    monkeypatch.setattr(shutil, "copyfileobj", change)
    with pytest.raises(ValueError, match="changed during backup"):
        pack_folder(memory, tmp_path / "archive")


@pytest.mark.parametrize("restore", [False, True])
async def test_cancelled_snapshot_keeps_exclusive_access_until_worker_exits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, restore: bool
) -> None:
    memory = tmp_path / "memory"
    memory.mkdir()
    gate = WorkGate()
    loop = asyncio.get_running_loop()
    started = asyncio.Event()
    release = threading.Event()
    finished = threading.Event()

    def worker(folder: Path, archive: Path, message_id: UUID | None = None) -> None:
        loop.call_soon_threadsafe(started.set)
        release.wait(5)
        assert archive.parent.exists()
        finished.set()

    async def fetch(
        bucket: httpx2.AsyncClient, url: str, archive: Path, receipt: object
    ) -> None:
        archive.touch()

    def platform(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json={"url": "https://bucket.test/checkpoint"})

    monkeypatch.setattr("luml_prisma.memory.download", fetch)
    operation = "install_checkpoint" if restore else "pack_folder"
    monkeypatch.setattr(f"luml_prisma.memory.{operation}", worker)
    async with (
        asyncio.timeout(5),
        httpx2.AsyncClient(
            base_url="https://platform.test", transport=httpx2.MockTransport(platform)
        ) as client,
    ):
        task = asyncio.create_task(
            transfer_memory(client, memory, uuid4(), gate.memory, restore=restore)
        )
        try:
            await started.wait()
            task.cancel()
            await asyncio.sleep(0)
            assert gate.memory._admission.locked()
        finally:
            release.set()
            with pytest.raises(asyncio.CancelledError):
                await task
        assert finished.is_set()


@pytest.mark.parametrize(
    "failure", ["disconnect", "overloaded", "withdrawn", "gateway"]
)
async def test_checkpoint_recording_reuses_the_uploaded_archive(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    memory = tmp_path / "memory"
    memory.mkdir()
    (memory / "note").write_text("initial")
    message = uuid4()
    uploads: list[bytes] = []
    receipts: list[bytes] = []

    def bucket(request: httpx2.Request) -> httpx2.Response:
        uploads.append(request.content)
        (memory / "note").write_text("later")
        return httpx2.Response(200)

    def platform(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/transfer"):
            return httpx2.Response(200, json={"url": "https://bucket.test/checkpoint"})
        assert request.url.path == f"/memory/{message}/checkpoint"
        receipts.append(request.content)
        if failure == "withdrawn":
            return httpx2.Response(409)
        if len(receipts) == 1:
            if failure == "disconnect":
                raise httpx2.ReadError("Lost receipt response")
            if failure == "gateway":
                return httpx2.Response(200, text="gateway login")
            return httpx2.Response(503)
        return httpx2.Response(204)

    async with httpx2.AsyncClient(
        base_url="https://platform.test", transport=httpx2.MockTransport(platform)
    ) as client:
        monkeypatch.setattr(
            httpx2,
            "AsyncClient",
            partial(httpx2.AsyncClient, transport=httpx2.MockTransport(bucket)),
        )
        backup = transfer_memory(client, memory, message, WorkGate(), restore=False)
        if failure == "withdrawn":
            with pytest.raises(ValueError, match="no longer pending"):
                await backup
            assert len(receipts) == 1
        else:
            await backup
            assert receipts == [receipts[0], receipts[0]]
    [archive] = uploads
    assert json.loads(receipts[0]) == {
        "size": len(archive),
        "sha256": hashlib.sha256(archive).hexdigest(),
    }


def test_restore_retry_after_a_marker_write_failure_preserves_later_work(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    memory = tmp_path / "memory"
    memory.mkdir()
    archive = tmp_path / "checkpoint"
    with ZipFile(archive, "w") as checkpoint:
        checkpoint.writestr("note", "snapshot")
    message = uuid4()

    def unavailable(source: Path, target: Path) -> Path:
        raise OSError("Temporary marker write failure")

    with monkeypatch.context() as patch:
        patch.setattr(Path, "replace", unavailable)
        with pytest.raises(OSError, match="Temporary marker"):
            install_checkpoint(memory, archive, message)
    assert (memory / "note").read_text() == "snapshot"
    (memory / "note").write_text("later")
    install_checkpoint(memory, archive, message)
    assert (memory / "note").read_text() == "later"
    assert (tmp_path / ".last-memory-restore").read_text() == str(message)
    assert not (tmp_path / ".memory-restore").exists()


def test_restore_and_restart_after_replacing_read_only_memory(tmp_path: Path) -> None:
    memory = tmp_path / "memory"
    readonly = memory / "old"
    readonly.mkdir(parents=True)
    (readonly / "note").write_text("before")
    readonly.chmod(0o555)
    archive = tmp_path / "checkpoint"
    with ZipFile(archive, "w") as checkpoint:
        checkpoint.writestr("note", "after")
    message = uuid4()
    install_checkpoint(memory, archive, message)
    recover_restore(memory)
    assert (memory / "note").read_text() == "after"
    assert (tmp_path / ".last-memory-restore").read_text() == str(message)
    assert not (tmp_path / ".memory-restore").exists()


def test_cleanup_failure_does_not_block_startup_after_restore(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    journal = tmp_path / ".memory-restore"
    (journal / "previous").mkdir(parents=True)
    (journal / "id").write_text(str(uuid4()))
    memory = tmp_path / "memory"
    memory.mkdir()
    (memory / "note").write_text("installed")

    def busy(path: Path) -> None:
        raise OSError("Temporary storage outage")

    with monkeypatch.context() as patch:
        patch.setattr(shutil, "rmtree", busy)
        recover_restore(memory)
    assert (memory / "note").read_text() == "installed"
    assert (tmp_path / ".last-memory-restore").exists()
    recover_restore(memory)
    assert not journal.exists()


@pytest.mark.skipif(os.name == "nt", reason="Requires SIGKILL")
@pytest.mark.parametrize("after", ["previous", "memory"])
def test_restart_after_kill_during_restore(tmp_path: Path, after: str) -> None:
    memory = tmp_path / "memory"
    memory.mkdir()
    (memory / "note").write_text("before")
    archive = tmp_path / "checkpoint"
    with ZipFile(archive, "w") as checkpoint:
        checkpoint.writestr("note", "after")
    message = uuid4()
    child = """
import os, signal, sys
from pathlib import Path
from uuid import UUID
from luml_prisma.memory import install_checkpoint

rename = Path.rename
def interrupt(path: Path, target: Path) -> Path:
    moved = rename(path, target)
    if target.name == sys.argv[1]:
        os.kill(os.getpid(), signal.SIGKILL)
    return moved

Path.rename = interrupt
install_checkpoint(Path(sys.argv[2]), Path(sys.argv[3]), UUID(sys.argv[4]))
"""
    process = subprocess.run(
        [sys.executable, "-c", child, after, memory, archive, str(message)],
        timeout=10,
        check=False,
    )
    assert process.returncode == -signal.SIGKILL
    recover_restore(memory)
    marker = tmp_path / ".last-memory-restore"
    if after == "previous":
        assert (memory / "note").read_text() == "before"
        assert not marker.exists()
    else:
        assert (memory / "note").read_text() == "after"
        assert marker.read_text() == str(message)
    assert not (tmp_path / ".memory-restore").exists()


@pytest.mark.skipif(os.name == "nt", reason="POSIX directory synchronization")
def test_restore_syncs_files_and_renames_before_discarding_old_memory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    memory = tmp_path / "memory"
    memory.mkdir()
    (memory / "old").write_text("before")
    archive = tmp_path / "checkpoint"
    with ZipFile(archive, "w") as checkpoint:
        checkpoint.writestr("a/b/note", "after")
    journal = tmp_path / ".memory-restore"
    incoming = journal / "incoming"
    marker = tmp_path / ".last-memory-restore"
    synced: set[int] = set()
    sync, rename, remove = os.fsync, Path.rename, shutil.rmtree

    def observe(fd: int) -> None:
        sync(fd)
        synced.add(os.fstat(fd).st_ino)

    def move(path: Path, target: Path) -> Path:
        if path == memory:
            for required in (
                incoming / "a/b/note",
                incoming / "a/b",
                incoming / "a",
                incoming,
                journal / "id",
            ):
                assert required.stat().st_ino in synced
        assert journal.stat().st_ino in synced
        assert tmp_path.stat().st_ino in synced
        synced.clear()
        return rename(path, target)

    def cleanup(path: Path) -> None:
        assert path == journal
        assert marker.exists()
        assert tmp_path.stat().st_ino in synced
        remove(path)

    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", observe)
        patch.setattr(Path, "rename", move)
        patch.setattr(shutil, "rmtree", cleanup)
        install_checkpoint(memory, archive, uuid4())
    assert (memory / "a/b/note").read_text() == "after"
    assert not journal.exists()


@pytest.mark.parametrize("filename", ["note", "id"])
def test_failed_fsync_preserves_previous_memory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, filename: str
) -> None:
    memory = tmp_path / "memory"
    memory.mkdir()
    (memory / "note").write_text("before")
    marker = tmp_path / ".last-memory-restore"
    marker.write_text("previous")
    archive = tmp_path / "checkpoint"
    with ZipFile(archive, "w") as checkpoint:
        checkpoint.writestr("note", "after")
    journal = tmp_path / ".memory-restore"
    target = journal / "id" if filename == "id" else journal / "incoming/note"
    sync = os.fsync

    def fail(fd: int) -> None:
        if target.exists() and os.path.samestat(target.stat(), os.fstat(fd)):
            raise OSError("flush failure")
        sync(fd)

    monkeypatch.setattr(os, "fsync", fail)
    with pytest.raises(OSError, match="flush failure"):
        install_checkpoint(memory, archive, uuid4())
    assert (memory / "note").read_text() == "before"
    assert marker.read_text() == "previous"
    assert not journal.exists()


@pytest.mark.parametrize("status", [200, 202])
async def test_bucket_must_finish_upload_before_checkpoint_is_recorded(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    memory = tmp_path / "memory"
    memory.mkdir()
    (memory / "note").write_text("current")
    recorded: list[bytes] = []

    def bucket(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            status, content=b"<html>Login</html>" if status == 200 else b""
        )

    def platform(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/transfer"):
            return httpx2.Response(200, json={"url": "https://bucket.test/checkpoint"})
        recorded.append(request.content)
        return httpx2.Response(204)

    async with httpx2.AsyncClient(
        base_url="https://platform.test", transport=httpx2.MockTransport(platform)
    ) as client:
        monkeypatch.setattr(
            httpx2,
            "AsyncClient",
            partial(httpx2.AsyncClient, transport=httpx2.MockTransport(bucket)),
        )
        with pytest.raises(ValueError, match="Bucket unavailable"):
            await transfer_memory(client, memory, uuid4(), WorkGate(), restore=False)
    assert not recorded


async def test_empty_restore_details_cannot_confirm_an_uninstalled_snapshot(
    tmp_path: Path,
) -> None:
    memory = tmp_path / "memory"
    memory.mkdir()
    (memory / "note").write_text("current")
    async with httpx2.AsyncClient(
        base_url="https://platform.test",
        transport=httpx2.MockTransport(lambda request: httpx2.Response(204)),
    ) as client:
        with pytest.raises(httpx2.RemoteProtocolError):
            await transfer_memory(client, memory, uuid4(), WorkGate(), restore=True)
    assert (memory / "note").read_text() == "current"


@pytest.mark.parametrize("restore", [False, True])
async def test_waiting_snapshot_precedes_new_work_but_allows_controls(
    tmp_path: Path, restore: bool
) -> None:
    gate = WorkGate()
    order: list[str] = []
    waiting = asyncio.Event()
    queued = asyncio.Event()
    memory = tmp_path / "memory"
    memory.mkdir()
    note = memory / "note"
    note.write_text("before")
    archive = tmp_path / "checkpoint"
    if restore:
        with ZipFile(archive, "w") as checkpoint:
            checkpoint.writestr("note", "restored")

    async def revalidate() -> None:
        await asyncio.sleep(0)
        order.append("validated")

    async def snapshot() -> None:
        waiting.set()
        async with gate.memory.updating(check=revalidate if restore else None):
            if restore:
                install_checkpoint(memory, archive, uuid4())
            else:
                pack_folder(memory, archive)
            order.append("snapshot")

    async def later() -> None:
        queued.set()
        async with gate.running():
            order.append(note.read_text())
            note.write_text("after")

    async with asyncio.timeout(3), asyncio.TaskGroup() as tasks, gate.running():
        tasks.create_task(snapshot())
        await waiting.wait()
        tasks.create_task(later())
        await queued.wait()
        async with gate.running(uses_memory=False):
            order.append("control")

    if restore:
        assert order == ["control", "validated", "snapshot", "restored"]
    else:
        assert order == ["control", "snapshot", "before"]
        with ZipFile(archive) as checkpoint:
            assert checkpoint.read("note") == b"before"
    assert note.read_text() == "after"


@pytest.mark.skipif(os.name == "nt", reason="Requires SIGKILL")
def test_startup_discards_only_orphaned_memory_archives(tmp_path: Path) -> None:
    memory = tmp_path / "memory"
    memory.mkdir()
    (memory / "note").write_bytes(b"saved" * 100000)
    unrelated = tmp_path / "tmp12345678"
    unrelated.mkdir()
    (unrelated / "checkpoint").write_text("keep")
    (tmp_path / ".memory-transfer-link").symlink_to(unrelated)
    child = """
import asyncio, os, signal, sys
from pathlib import Path
from uuid import uuid4

import httpx2
from luml_prisma.memory import transfer_memory
from luml_prisma.updates import WorkGate

def exit_after_packing(request: httpx2.Request) -> httpx2.Response:
    os.kill(os.getpid(), signal.SIGKILL)
    raise AssertionError

async def backup() -> None:
    async with httpx2.AsyncClient(
        base_url="https://platform.test",
        transport=httpx2.MockTransport(exit_after_packing),
    ) as client:
        await transfer_memory(
            client, Path(sys.argv[1]), uuid4(), WorkGate().memory, restore=False
        )

asyncio.run(backup())
"""
    original = set(tmp_path.iterdir())
    process = subprocess.run(
        [sys.executable, "-c", child, memory], timeout=10, check=False
    )
    assert process.returncode == -signal.SIGKILL
    [orphan] = set(tmp_path.iterdir()) - original
    assert (orphan / "checkpoint").stat().st_size > 500000
    recover_memory(memory)
    assert set(tmp_path.iterdir()) == original
    assert (memory / "note").read_bytes() == b"saved" * 100000
    assert (unrelated / "checkpoint").read_text() == "keep"


def test_recovery_leaves_another_live_transfer_untouched(tmp_path: Path) -> None:
    memory = tmp_path / "memory"
    memory.mkdir()
    with temporary_checkpoint(memory) as archive:
        archive.write_text("still packing")
        recover_memory(memory)
        assert archive.read_text() == "still packing"
    assert not archive.parent.exists()


@pytest.mark.parametrize("later", [False, True])
def test_uninstalled_snapshot_cannot_be_certified_over_recreated_memory(
    tmp_path: Path, later: bool
) -> None:
    journal = tmp_path / ".memory-restore"
    previous = journal / "previous"
    previous.mkdir(parents=True)
    (previous / "note").write_text("previous")
    incoming = journal / "incoming"
    incoming.mkdir()
    (incoming / "note").write_text("incoming")
    (journal / "id").write_text(str(uuid4()))
    memory = tmp_path / "memory"
    memory.mkdir()
    if later:
        (memory / "note").write_text("new work")
        with pytest.raises(OSError, match="memory"):
            recover_restore(memory)
        assert (previous / "note").read_text() == "previous"
        assert (memory / "note").read_text() == "new work"
    else:
        recover_restore(memory)
        assert (memory / "note").read_text() == "previous"
        assert not journal.exists()
    assert not (tmp_path / ".last-memory-restore").exists()
