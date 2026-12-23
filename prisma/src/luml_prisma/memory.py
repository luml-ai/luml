import asyncio
import hashlib
import logging
import os
import shutil
import stat
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Generator
from contextlib import contextmanager
from functools import partial
from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory
from typing import TypedDict
from uuid import UUID
from xml.etree import ElementTree
from zipfile import ZIP_STORED, ZipFile, ZipInfo

import httpx2

from luml_prisma.updates import ActivityGate

CHUNK_SIZE = 256 * 1024
TRANSFER_PREFIX = ".memory-transfer-"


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
        after = os.stat(path, dir_fd=parent_fd, follow_symlinks=False)
        if (
            not os.path.samestat(info, after)
            or info.st_size != after.st_size
            or info.st_mtime_ns != after.st_mtime_ns
            or info.st_ctime_ns != after.st_ctime_ns
        ):
            raise ValueError("Memory entry changed during backup")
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


def sync_directory(path: Path) -> None:
    if os.name == "nt":
        return
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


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
                    writer.flush()
                    if entry.create_system == 3:
                        path.chmod(mode & 0o777)
                    os.fsync(writer.fileno())
    if os.name != "nt":
        for directory, _, _ in destination.walk(top_down=False):
            sync_directory(directory)


def remove_journal(journal: Path) -> None:
    try:
        shutil.rmtree(journal)
    except PermissionError:
        if os.name == "nt":
            raise
        # The old tree can contain read-only directories. Never follow links.
        for _, _, _, fd in os.fwalk(journal):
            os.fchmod(fd, 0o700)
        shutil.rmtree(journal)


@contextmanager
def temporary_checkpoint(memory: Path) -> Generator[Path, None, None]:
    with (
        TemporaryDirectory(dir=memory.parent, prefix=TRANSFER_PREFIX) as temp,
        (Path(temp) / ".active").open("xb") as lock,
    ):
        if os.name != "nt":
            import fcntl

            fcntl.flock(lock, fcntl.LOCK_EX)
        yield Path(temp) / "checkpoint"


def recover_memory(memory: Path) -> None:
    recover_restore(memory)
    for folder in memory.parent.glob(f"{TRANSFER_PREFIX}*"):
        try:
            if folder.is_symlink() or folder.is_junction() or not folder.is_dir():
                continue
            if {entry.name for entry in folder.iterdir()} != {".active", "checkpoint"}:
                continue
            lock = folder / ".active"
            archive = folder / "checkpoint"
            if (
                lock.is_symlink()
                or not lock.is_file()
                or archive.is_symlink()
                or not archive.is_file()
            ):
                continue
            if os.name != "nt":
                import fcntl

                with open_memory_entry(lock, None, stat.S_IFREG) as (fd, _):
                    fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            # Windows disallows removal while the transfer holds the file open.
            lock.unlink()
            archive.unlink()
            folder.rmdir()
        except (FileNotFoundError, BlockingIOError, PermissionError):
            continue
        except (OSError, ValueError) as error:
            logging.warning("Could not remove a partial memory transfer: %s", error)


def recover_restore(memory: Path) -> None:
    journal = memory.parent / ".memory-restore"
    if not journal.exists():
        return
    previous = journal / "previous"
    if previous.exists():
        if (journal / "incoming").exists() and memory.exists():
            # A failed rollback can leave a newly recreated, empty mount point.
            # Refuse to discard either tree if later work wrote to it.
            memory.rmdir()
        if not memory.exists():
            previous.rename(memory)
        elif (journal / "id").exists():
            # The replacement tree must survive before the receipt certifies it.
            sync_directory(memory.parent)
            (journal / "id").replace(memory.parent / ".last-memory-restore")
        sync_directory(memory.parent)
        sync_directory(journal)
    try:
        remove_journal(journal)
    except OSError as error:
        if not memory.is_dir():
            raise
        logging.warning("Could not remove the old memory snapshot: %s", error)


def install_checkpoint(memory: Path, archive: Path, message_id: UUID) -> None:
    recover_restore(memory)
    marker = memory.parent / ".last-memory-restore"
    if marker.exists() and marker.read_text() == str(message_id):
        return
    journal = memory.parent / ".memory-restore"
    journal.mkdir(mode=0o700)
    try:
        incoming = journal / "incoming"
        incoming.mkdir(mode=0o700)
        unpack_folder(archive, incoming)
        with (journal / "id").open("x") as operation:
            operation.write(str(message_id))
            operation.flush()
            os.fsync(operation.fileno())
        sync_directory(journal)
        sync_directory(memory.parent)
        memory.rename(journal / "previous")
        sync_directory(journal)
        sync_directory(memory.parent)
        incoming.rename(memory)
    finally:
        recover_restore(memory)


def bucket_url(address: object) -> str:
    if isinstance(address, str):
        url = httpx2.URL(address)
        if url.scheme in {"https", "http"} and url.host and not url.userinfo:
            return address
    raise ValueError("Invalid bucket URL")


class TemporaryBucketError(ValueError):
    pass


def check_bucket_available(response: httpx2.Response) -> None:
    if response.is_server_error or response.status_code in (408, 429):
        raise TemporaryBucketError("Bucket unavailable")


async def transfer_data[T](operation: Callable[[], Awaitable[T]]) -> T:
    # Only retry the same bytes. Multipart creation and completion are separate.
    for delay in (0.5, 1.0):
        try:
            return await operation()
        except (TemporaryBucketError, httpx2.TransportError):
            await asyncio.sleep(delay)
    return await operation()


async def upload_request(
    bucket: httpx2.AsyncClient,
    method: str,
    url: str,
    *,
    headers: dict[str, str] | None = None,
    content: bytes | AsyncIterator[bytes] | None = None,
) -> httpx2.Response:
    try:
        response = await bucket.request(method, url, headers=headers, content=content)
    except httpx2.TransportError:
        raise TemporaryBucketError("Bucket unavailable") from None
    except httpx2.RequestError:
        raise ValueError("Bucket unavailable") from None
    check_bucket_available(response)
    if response.status_code == 404:
        raise ValueError("Bucket unavailable")
    if not response.is_success:
        raise ValueError("Bucket refused the checkpoint upload")
    if method == "PUT" and (
        response.status_code not in (200, 201, 204) or response.content
    ):
        raise ValueError("Bucket unavailable")
    return response


def s3_result(response: httpx2.Response, expected: str) -> ElementTree.Element:
    # S3 can report a failed completion inside a successful HTTP response.
    try:
        root = ElementTree.fromstring(response.content.lstrip())
    except ElementTree.ParseError:
        raise ValueError("Invalid multipart upload response") from None
    if root.tag.rsplit("}", 1)[-1] != expected:
        raise ValueError("Bucket refused the checkpoint upload")
    return root


async def upload(
    bucket: httpx2.AsyncClient,
    url: str,
    azure: bool,
    archive: Path,
    *,
    offset: int = 0,
    size: int | None = None,
) -> httpx2.Response:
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
    if azure and size is None:
        headers["x-ms-blob-type"] = "BlockBlob"

    async def put() -> httpx2.Response:
        return await upload_request(
            bucket, "PUT", url, headers=headers, content=chunks()
        )

    return await transfer_data(put)


async def upload_checkpoint(
    bucket: httpx2.AsyncClient, details: dict[str, object], archive: Path
) -> None:
    azure = details.get("azure") is True
    if not details.get("multipart"):
        await upload(bucket, bucket_url(details.get("url")), azure, archive)
        return
    parts = details.get("parts")
    complete_url = bucket_url(details.get("complete_url"))
    if not isinstance(parts, list) or not parts:
        raise ValueError("Invalid checkpoint upload parts")
    size = archive.stat().st_size
    offset = 0
    root = ElementTree.Element("BlockList" if azure else "CompleteMultipartUpload")
    for number, part in enumerate(parts, 1):
        if not isinstance(part, dict):
            raise ValueError("Invalid checkpoint upload part")
        length = part.get("part_size")
        if (
            type(length) is not int
            or not 0 < length <= size - offset
            or part.get("part_number") != number
            or part.get("start_byte") != offset
            or part.get("end_byte") != offset + length - 1
        ):
            raise ValueError("Invalid checkpoint upload range")
        url = bucket_url(part.get("url"))
        response = await upload(bucket, url, azure, archive, offset=offset, size=length)
        offset += length
        part_id = (
            httpx2.URL(url).params.get("blockid")
            if azure
            else response.headers.get("ETag")
        )
        if not part_id:
            raise ValueError("Missing checkpoint block ID or part ETag")
        if azure:
            ElementTree.SubElement(root, "Latest").text = part_id
        else:
            node = ElementTree.SubElement(root, "Part")
            ElementTree.SubElement(node, "PartNumber").text = str(number)
            ElementTree.SubElement(node, "ETag").text = part_id
    if offset != size:
        raise ValueError("Incomplete checkpoint upload")
    response = await upload_request(
        bucket,
        "PUT" if azure else "POST",
        complete_url,
        headers={"Content-Type": "application/xml"},
        content=ElementTree.tostring(root, encoding="utf-8"),
    )
    if not azure:
        s3_result(response, "CompleteMultipartUploadResult")


async def download(
    bucket: httpx2.AsyncClient, url: str, archive: Path, receipt: object
) -> None:
    if not isinstance(receipt, dict) or type(receipt.get("size")) is not int:
        raise ValueError("Invalid checkpoint receipt")

    async def fetch() -> None:
        size = 0
        digest = hashlib.sha256()
        async with bucket.stream("GET", url) as response:
            check_bucket_available(response)
            if not response.is_success:
                raise ValueError("Bucket unavailable")
            stream.seek(0)
            stream.truncate()
            async for chunk in response.aiter_raw(CHUNK_SIZE):
                size += len(chunk)
                if size > receipt["size"]:
                    raise ValueError("Checkpoint exceeds its recorded size")
                digest.update(chunk)
                stream.write(chunk)
        if size != receipt["size"] or digest.hexdigest() != receipt.get("sha256"):
            raise ValueError("Checkpoint integrity check failed")

    with archive.open("xb") as stream:
        await transfer_data(fetch)


def check_memory_response(response: httpx2.Response, rejected: str) -> None:
    if response.status_code == 503:
        raise ValueError("Bucket unavailable")
    if response.is_client_error:
        raise ValueError(rejected)
    response.raise_for_status()


async def transfer_details(
    client: httpx2.AsyncClient,
    endpoint: str,
    receipt: Receipt | None = None,
    upload_id: str | None = None,
) -> dict[str, object] | None:
    data = {**receipt, "upload_id": upload_id} if receipt and upload_id else receipt
    response = await client.post(f"{endpoint}/transfer", json=data)
    if response.status_code == 204:
        return None
    check_memory_response(response, "Memory operation unavailable")
    details = response.json()
    if not isinstance(details, dict):
        raise ValueError("Invalid memory transfer")
    return details


async def memory_worker[T](operation: Callable[[], T]) -> T:
    # Cancelling to_thread cannot stop the filesystem operation. Keep the gate
    # and temporary archive until the worker has finished with both.
    worker = asyncio.create_task(asyncio.to_thread(operation))
    try:
        return await asyncio.shield(worker)
    except asyncio.CancelledError:
        while not worker.done():
            try:
                await asyncio.shield(worker)
            except asyncio.CancelledError:
                continue
        raise


async def install_restore(memory: Path, archive: Path, message_id: UUID) -> None:
    try:
        await memory_worker(partial(install_checkpoint, memory, archive, message_id))
    except OSError:
        if not (memory.parent / ".memory-restore" / "previous").exists():
            raise
        # The swap started. Keep memory exclusive until rollback or the receipt
        # is durable, even if the filesystem is temporarily unavailable.
        delay = 1
        while True:
            try:
                await memory_worker(partial(recover_restore, memory))
                break
            except OSError:
                logging.warning("Could not complete memory recovery. Retrying.")
                await asyncio.sleep(delay)
                delay = min(delay * 2, 30)
        marker = memory.parent / ".last-memory-restore"
        if not marker.exists() or marker.read_text() != str(message_id):
            raise


async def restore_checkpoint(
    client: httpx2.AsyncClient,
    bucket: httpx2.AsyncClient,
    endpoint: str,
    details: dict[str, object],
    memory: Path,
    archive: Path,
    message_id: UUID,
    memory_access: ActivityGate,
) -> None:
    try:
        await download(
            bucket,
            bucket_url(details.get("url")),
            archive,
            details.get("receipt"),
        )
    except httpx2.RequestError:
        raise ValueError("Bucket unavailable") from None
    expected = details.get("receipt")

    async def revalidate() -> None:
        current = await transfer_details(client, endpoint)
        if current is None or current.get("receipt") != expected:
            raise ValueError("Memory operation unavailable")

    async with memory_access.updating(check=revalidate):
        await install_restore(memory, archive, message_id)


async def record_checkpoint(
    client: httpx2.AsyncClient, endpoint: str, receipt: Receipt
) -> None:
    # The platform accepts the same receipt again for this message.
    for attempt in range(3):
        try:
            response = await client.put(f"{endpoint}/checkpoint", json=receipt)
            if response.is_success and response.status_code != 204:
                raise httpx2.RemoteProtocolError("Missing checkpoint confirmation")
        except httpx2.TransportError:
            if attempt == 2:
                raise
        else:
            transient = response.is_server_error or response.status_code in (408, 429)
            if not transient or attempt == 2:
                check_memory_response(response, "Checkpoint is no longer pending")
                return
        await asyncio.sleep(0.5 * (attempt + 1))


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
    with temporary_checkpoint(memory) as archive:
        receipt = None
        if not restore:
            async with memory_access.updating():
                receipt = await memory_worker(partial(pack_folder, memory, archive))
        details = await transfer_details(client, endpoint, receipt)
        if details is None:
            if restore:
                raise httpx2.RemoteProtocolError("Missing restore details")
            return
        # The bucket must never receive the platform client's Authorization header.
        # trust_env only selects proxies and CA files: httpx2 never reads .netrc
        # by itself, so no credentials are added to a signed URL.
        async with httpx2.AsyncClient(trust_env=True) as bucket:
            if restore:
                await restore_checkpoint(
                    client,
                    bucket,
                    endpoint,
                    details,
                    memory,
                    archive,
                    message_id,
                    memory_access,
                )
            else:
                if details.get("multipart") and not details.get("azure"):
                    response = await upload_request(
                        bucket, "POST", bucket_url(details.get("url"))
                    )
                    root = s3_result(response, "InitiateMultipartUploadResult")
                    upload_id = root.findtext("{*}UploadId")
                    if not upload_id:
                        raise ValueError("Missing checkpoint upload ID")
                    details = await transfer_details(
                        client, endpoint, receipt, upload_id
                    )
                    if details is None:
                        return
                await upload_checkpoint(bucket, details, archive)
                assert receipt is not None
                await record_checkpoint(client, endpoint, receipt)
