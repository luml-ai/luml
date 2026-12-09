import asyncio
import hashlib
import os
import shutil
import stat
import time
from collections.abc import AsyncIterator, Generator
from contextlib import contextmanager
from functools import partial
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory
from typing import TypedDict
from uuid import UUID
from zipfile import ZIP_STORED, ZipFile, ZipInfo

import httpx2

from luml_prisma.updates import ActivityGate

CHUNK_SIZE = 256 * 1024


class Receipt(TypedDict):
    size: int
    sha256: str


@contextmanager
def open_memory_entry(
    path: Path, parent_fd: int | None, expected_type: int
) -> Generator[tuple[int, os.stat_result], None, None]:
    if os.name == "nt":
        import _winapi
        import msvcrt

        # A pinned directory must allow neither renames nor reparse-point changes.
        file_share_read = 1
        file_share_write = 2
        file_share_delete = 4
        sharing = file_share_read
        if expected_type == stat.S_IFREG:
            sharing |= file_share_write | file_share_delete
        open_reparse_point = 0x00200000
        backup_semantics = 0x02000000
        handle = _winapi.CreateFile(
            str(path),
            _winapi.GENERIC_READ,
            sharing,
            0,
            _winapi.OPEN_EXISTING,
            open_reparse_point | backup_semantics,
            0,
        )
        try:
            fd = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
        except OSError:
            _winapi.CloseHandle(handle)
            raise
    else:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        if expected_type == stat.S_IFDIR:
            flags |= os.O_DIRECTORY
        fd = os.open(path, flags, dir_fd=parent_fd)
    try:
        info = os.fstat(fd)
        if stat.S_IFMT(info.st_mode) != expected_type or (
            os.name == "nt"
            and info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT
        ):
            raise ValueError("Memory contains a link or special file")
        if expected_type == stat.S_IFREG and info.st_nlink > 1:
            raise ValueError("Memory contains a hard link")
        yield fd, info
        if expected_type == stat.S_IFDIR and not os.path.samestat(
            info, os.stat(path, dir_fd=parent_fd, follow_symlinks=False)
        ):
            raise ValueError("Memory directory changed during backup")
    finally:
        os.close(fd)


def pack_directory(
    output: ZipFile, memory: Path, directory: Path, directory_fd: int
) -> None:
    for child in sorted(os.listdir(directory if os.name == "nt" else directory_fd)):
        path = directory / child
        name = path.relative_to(memory).as_posix()
        safe_parts(name)
        lookup = path if os.name == "nt" else Path(child)
        parent_fd = None if os.name == "nt" else directory_fd
        mode = os.stat(lookup, dir_fd=parent_fd, follow_symlinks=False).st_mode
        kind = stat.S_IFMT(mode)
        if kind not in {stat.S_IFDIR, stat.S_IFREG}:
            raise ValueError("Memory contains a link or special file")
        with open_memory_entry(lookup, parent_fd, kind) as (fd, info):
            if kind == stat.S_IFDIR:
                output.mkdir(name, mode=info.st_mode & 0o777)
                pack_directory(output, memory, path, fd)
            else:
                modified = time.localtime(info.st_mtime)[:6]
                modified = min(
                    max(modified, (1980, 1, 1, 0, 0, 0)), (2107, 12, 31, 23, 59, 59)
                )
                entry = ZipInfo(name, modified)
                entry.external_attr = info.st_mode << 16
                with (
                    open(fd, "rb", closefd=False) as reader,
                    output.open(entry, "w", force_zip64=True) as writer,
                ):
                    shutil.copyfileobj(reader, writer, CHUNK_SIZE)


def pack_folder(memory: Path, archive: Path) -> Receipt:
    with (
        open_memory_entry(memory, None, stat.S_IFDIR) as (root_fd, _),
        ZipFile(archive, "w", strict_timestamps=False) as output,
    ):
        pack_directory(output, memory, memory, root_fd)

    with archive.open("rb") as stream:
        return {
            "size": archive.stat().st_size,
            "sha256": hashlib.file_digest(stream, "sha256").hexdigest(),
        }


def safe_parts(name: str) -> list[str]:
    parts = name.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise ValueError("Invalid memory archive path")
    if os.name == "nt" and any(
        PureWindowsPath(part).drive
        or any(char in part for char in '\\:<>"|?*')
        or part.endswith((" ", "."))
        or PureWindowsPath(part).is_reserved()
        for part in parts
    ):
        raise ValueError("Invalid Windows archive path")
    return parts


def unpack_folder(archive: Path, destination: Path) -> None:
    with ZipFile(archive) as source:
        for entry in source.infolist():
            parts = safe_parts(entry.filename.removesuffix("/"))
            mode = entry.external_attr >> 16
            if entry.compress_type != ZIP_STORED or stat.S_IFMT(mode) not in {
                0,
                stat.S_IFREG,
                stat.S_IFDIR,
            }:
                raise ValueError("Invalid memory archive entry")
            path = destination.joinpath(*parts)
            if entry.is_dir():
                path.mkdir(parents=True, exist_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                with source.open(entry) as reader, path.open("xb") as writer:
                    shutil.copyfileobj(reader, writer, CHUNK_SIZE)
                if entry.create_system == 3:
                    path.chmod(mode & 0o777)


def recover_restore(memory: Path) -> None:
    journal = memory.parent / ".memory-restore"
    if not journal.exists():
        return
    previous = journal / "previous"
    if previous.exists():
        if not memory.exists():
            previous.rename(memory)
        elif (journal / "id").exists():
            (journal / "id").replace(memory.parent / ".last-memory-restore")
    shutil.rmtree(journal)


def install_checkpoint(memory: Path, archive: Path, message_id: UUID) -> None:
    journal = memory.parent / ".memory-restore"
    journal.mkdir(mode=0o700)
    try:
        incoming = journal / "incoming"
        incoming.mkdir(mode=0o700)
        unpack_folder(archive, incoming)
        (journal / "id").write_text(str(message_id))
        memory.rename(journal / "previous")
        incoming.rename(memory)
    finally:
        recover_restore(memory)


def bucket_url(address: object) -> str:
    if isinstance(address, str):
        url = httpx2.URL(address)
        if url.scheme in {"https", "http"} and url.host and not url.userinfo:
            return address
    raise ValueError("Invalid bucket URL")


async def upload(
    bucket: httpx2.AsyncClient,
    url: str,
    azure: bool,
    archive: Path,
    *,
    offset: int = 0,
    size: int | None = None,
) -> None:
    length = archive.stat().st_size if size is None else size

    async def chunks() -> AsyncIterator[bytes]:
        with archive.open("rb") as stream:
            stream.seek(offset)
            remaining = length
            while remaining:
                chunk = stream.read(min(CHUNK_SIZE, remaining))
                if not chunk:
                    raise ValueError("Incomplete checkpoint archive")
                remaining -= len(chunk)
                yield chunk

    headers = {
        "Content-Length": str(length),
        "Content-Type": "application/octet-stream",
    }
    if azure:
        headers["x-ms-blob-type"] = "BlockBlob"
    try:
        response = await bucket.put(url, headers=headers, content=chunks())
    except httpx2.RequestError:
        raise ValueError("Bucket unavailable") from None
    if response.is_server_error or response.status_code == 404:
        raise ValueError("Bucket unavailable")
    if not response.is_success:
        raise ValueError("Bucket refused the checkpoint upload")


async def upload_checkpoint(
    bucket: httpx2.AsyncClient, details: dict[str, object], archive: Path
) -> None:
    azure = details.get("azure") is True
    parts = details.get("parts")
    if parts is None:
        await upload(bucket, bucket_url(details.get("url")), azure, archive)
        return
    size = archive.stat().st_size
    part_size = details.get("part_size")
    if (
        type(part_size) is not int
        or part_size <= 0
        or not isinstance(parts, list)
        or len(parts) != (size + part_size - 1) // part_size
    ):
        raise ValueError("Invalid checkpoint upload parts")
    for number, address in enumerate(parts):
        offset = number * part_size
        await upload(
            bucket,
            bucket_url(address),
            azure,
            archive,
            offset=offset,
            size=min(size - offset, part_size),
        )


async def download(
    bucket: httpx2.AsyncClient, url: str, archive: Path, receipt: object
) -> None:
    if not isinstance(receipt, dict) or type(receipt.get("size")) is not int:
        raise ValueError("Invalid checkpoint receipt")
    size = 0
    digest = hashlib.sha256()
    async with bucket.stream("GET", url) as response:
        if not response.is_success:
            raise ValueError("Bucket unavailable")
        with archive.open("xb") as stream:
            async for chunk in response.aiter_raw(CHUNK_SIZE):
                size += len(chunk)
                if size > receipt["size"]:
                    raise ValueError("Checkpoint exceeds its recorded size")
                digest.update(chunk)
                stream.write(chunk)
    if size != receipt["size"] or digest.hexdigest() != receipt.get("sha256"):
        raise ValueError("Checkpoint integrity check failed")


async def transfer_details(
    client: httpx2.AsyncClient, endpoint: str, receipt: Receipt | None = None
) -> dict[str, object] | None:
    response = await client.post(f"{endpoint}/transfer", json=receipt)
    if response.status_code == 204:
        return None
    if response.status_code == 503:
        raise ValueError("Bucket unavailable")
    if response.is_client_error:
        raise ValueError("Memory operation unavailable")
    response.raise_for_status()
    details = response.json()
    if not isinstance(details, dict):
        raise ValueError("Invalid memory transfer")
    return details


async def transfer_memory(
    client: httpx2.AsyncClient,
    memory: Path,
    message_id: UUID,
    memory_access: ActivityGate,
    *,
    restore: bool,
) -> None:
    endpoint = f"memory/{message_id}"
    marker = memory.parent / ".last-memory-restore"
    if restore and marker.exists() and marker.read_text() == str(message_id):
        return
    with TemporaryDirectory(dir=memory.parent) as temp:
        archive = Path(temp) / "checkpoint"
        receipt = None
        if not restore:
            async with memory_access.updating():
                receipt = await asyncio.to_thread(pack_folder, memory, archive)
        details = await transfer_details(client, endpoint, receipt)
        if details is None:
            return
        # The bucket must never receive the platform client's Authorization header.
        # trust_env only selects proxies and CA files: httpx2 never reads .netrc
        # by itself, so no credentials are added to a signed URL.
        async with httpx2.AsyncClient(trust_env=True) as bucket:
            if restore:
                try:
                    await download(
                        bucket,
                        bucket_url(details.get("url")),
                        archive,
                        details.get("receipt"),
                    )
                except httpx2.RequestError:
                    raise ValueError("Bucket unavailable") from None
                # Revalidate after waiting for work that still uses the memory folder.
                async with memory_access.updating(
                    check=partial(transfer_details, client, endpoint)
                ):
                    await asyncio.to_thread(
                        install_checkpoint, memory, archive, message_id
                    )
            else:
                await upload_checkpoint(bucket, details, archive)
                response = await client.put(f"{endpoint}/checkpoint", json=receipt)
                if response.status_code == 503:
                    raise ValueError("Bucket unavailable")
                if response.is_client_error:
                    raise ValueError("Checkpoint is no longer pending")
                response.raise_for_status()
