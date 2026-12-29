import asyncio
import hashlib
import logging
import os
from collections.abc import AsyncIterator
from dataclasses import dataclass
from math import isfinite
from pathlib import Path
from typing import BinaryIO
from uuid import UUID

import httpx2
from luml_prisma.messages import json_payload
from pydantic import ValidationError

from luml_runner_protocol import LOG_SIZE_HEADER, LogUpload
from luml_session_runner.files import nofollow
from luml_session_runner.redaction import Redactor

logger = logging.getLogger(__name__)
BLOCK_SIZE = 256 * 1024


def log_interval() -> float:
    try:
        seconds = float(os.getenv("LUML_RUNNER_LOG_SECONDS", "300"))
    except ValueError:
        raise ValueError("Invalid log upload interval") from None
    if not isfinite(seconds) or seconds <= 0:
        raise ValueError("Invalid log upload interval")
    return seconds


async def filtered_blocks(
    events: Path,
    redactor: Redactor,
    offset: int,
    *,
    final: bool,
    limit: int | None = None,
) -> AsyncIterator[tuple[int, bytes]]:
    with open(events, "rb", opener=nofollow) as source:
        remaining = (
            os.fstat(source.fileno()).st_size if limit is None else limit
        ) - offset
        if remaining < 0:
            raise OSError("Session events truncated")
        source.seek(offset)
        tail = b""
        while remaining:
            block = source.read(min(remaining, BLOCK_SIZE))
            if not block:
                raise OSError("Session events truncated")
            remaining -= len(block)
            data, tail = redactor.chunk(tail + block, final=final and not remaining)
            yield source.tell() - len(tail), data
            if remaining:
                await asyncio.sleep(0)


async def append_log(
    events: Path,
    path: Path,
    redactor: Redactor,
    offset: int,
    size: int,
    *,
    final: bool,
    limit: int | None = None,
) -> tuple[int, int]:
    if (
        events.stat(follow_symlinks=False).st_size if limit is None else limit
    ) == offset:
        return offset, size
    with open(path, "ab", buffering=0, opener=nofollow) as log:
        if log.tell() < size:
            raise OSError("Session log truncated")
        # Discard an append interrupted before the offsets were saved.
        saved = size
        log.truncate(saved)
        try:
            async for end, data in filtered_blocks(
                events, redactor, offset, final=final, limit=limit
            ):
                if log.write(data) != len(data):
                    raise OSError("Incomplete log write")
                offset = end
                size += len(data)
            os.fsync(log.fileno())
        except OSError:
            log.truncate(saved)
            raise
        return offset, size


async def blocks(stream: BinaryIO, remaining: int) -> AsyncIterator[bytes]:
    while remaining:
        block = stream.read(min(BLOCK_SIZE, remaining))
        if not block:
            raise OSError("Session log truncated")
        remaining -= len(block)
        yield block


@dataclass
class StreamingLog:
    """Upload a saved prefix and filter the remaining events without a disk copy."""

    path: Path
    saved: int
    events: Path
    offset: int
    redactor: Redactor
    limit: int | None = None
    cursor: tuple[int, int] | None = None

    async def measure(self) -> tuple[int, str]:
        digest = hashlib.sha256()
        total = self.saved
        async for _, data in filtered_blocks(
            self.events, self.redactor, self.offset, final=True, limit=self.limit
        ):
            digest.update(data)
            total += len(data)
        return total, digest.hexdigest()

    async def read(self, start: int, length: int) -> AsyncIterator[bytes]:
        if start < self.saved:
            count = min(self.saved - start, length)
            with open(self.path, "rb", opener=nofollow) as stream:
                stream.seek(start)
                async for block in blocks(stream, count):
                    yield block
            start += count
            length -= count
        if not length:
            return
        # Resume at a complete block, including on a retry with a smaller chunk.
        position, offset = self.cursor or (self.saved, self.offset)
        if position > start:
            position, offset = self.saved, self.offset
        stop = start + length
        async for end, data in filtered_blocks(
            self.events, self.redactor, offset, final=True, limit=self.limit
        ):
            part = data[max(0, start - position) : stop - position]
            if part:
                yield part
                length -= len(part)
            position += len(data)
            if position <= stop:
                self.cursor = (position, end)
            if not length:
                return
        raise OSError("Session events truncated")


async def chunk_blocks(
    source: Path | StreamingLog, start: int, length: int, size: int
) -> AsyncIterator[bytes]:
    if isinstance(source, StreamingLog):
        async for block in source.read(start, length):
            yield block
    else:
        with open(source, "rb", opener=nofollow) as stream:
            if os.fstat(stream.fileno()).st_size < size:
                raise OSError("Session log truncated")
            stream.seek(start)
            async for block in blocks(stream, length):
                yield block


def check_upload(response: httpx2.Response) -> None:
    response.raise_for_status()
    # Both PutObject and Put Blob complete with an empty response.
    if response.status_code not in (200, 201, 204) or response.content:
        raise httpx2.RemoteProtocolError("Missing bucket confirmation")


async def upload_chunk(
    transfer: LogUpload, path: Path | StreamingLog, size: int, length: int
) -> int:
    headers = {"x-ms-blob-type": "BlockBlob"} if transfer.azure else {}
    # The signed URLs are the only credentials the bucket should receive.
    async with httpx2.AsyncClient() as bucket:
        if transfer.index_url:
            index = await bucket.put(transfer.index_url, content=b"", headers=headers)
            check_upload(index)
        while True:
            parts = chunk_blocks(path, transfer.offset, length, size)
            if length > BLOCK_SIZE:
                content = parts
                request_headers = {**headers, "Content-Length": str(length)}
            else:
                content = b"".join([data async for data in parts])
                request_headers = headers
            chunk = await bucket.put(
                transfer.url, content=content, headers=request_headers
            )
            if chunk.status_code == 413 and transfer.max_bytes and length > BLOCK_SIZE:
                length = max(BLOCK_SIZE, length // 2)
                continue
            check_upload(chunk)
            return length


def final_log_size(response: httpx2.Response, size: int) -> int:
    if response.status_code != 409:
        return size
    # A previous client may have appended bytes after submitting the result.
    end = response.headers.get(LOG_SIZE_HEADER, "")
    if len(end) <= 19 and end.isascii() and end.isdecimal() and 0 < int(end) < size:
        return int(end)
    return size


async def upload_log(
    client: httpx2.AsyncClient, run_id: UUID, path: Path | StreamingLog, size: int
) -> bool:
    limit = size
    offset = 0
    try:
        while offset < size:
            response = await client.put(f"{run_id}/log?size={size}")
            if not offset and (end := final_log_size(response, size)) != size:
                size = end
                response = await client.put(f"{run_id}/log?size={size}")
            if response.status_code == 204 or (
                response.status_code == 404
                and json_payload(response) == {"detail": "Session not found"}
            ):
                # Already confirmed, or the board no longer accepts this session.
                return True
            response.raise_for_status()
            transfer = LogUpload.model_validate_json(response.content)
            if not offset <= transfer.offset < size:
                return False
            # Older platforms always confirm the whole suffix.
            limit = min(limit, transfer.max_bytes) if transfer.max_bytes else size
            length = min(limit, size - transfer.offset)
            limit = await upload_chunk(transfer, path, size, length)
            offset = transfer.offset + limit
            receipt = f"{run_id}/log/{transfer.number}"
            if offset < size:
                receipt += f"/through/{offset}"
            confirmed = await client.put(receipt)
            confirmed.raise_for_status()
            if confirmed.status_code != 204:
                raise httpx2.RemoteProtocolError("Missing log confirmation")
    except (httpx2.HTTPError, ValidationError, httpx2.InvalidURL, OSError) as error:
        # Never the error's text: it can hold the signed URL.
        status = getattr(getattr(error, "response", None), "status_code", None)
        logger.warning(
            "Could not upload the log of session %s (%s%s); it is tried again",
            run_id,
            type(error).__name__,
            f", status {status}" if status else "",
        )
        return False
    return True
