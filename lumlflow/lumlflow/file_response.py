import contextlib
import mimetypes
import os
import re
import tarfile
from collections.abc import Iterator
from pathlib import Path
from typing import IO

from fastapi import Request
from fastapi.responses import Response, StreamingResponse
from starlette.types import Receive, Scope, Send

from lumlflow.flow.errors import FlowError

# A MimeTypes of its own reads only the built-in table. The module-level
# functions also read the Windows registry, which can map `.csv` to
# `application/vnd.ms-excel` when Office is installed.
_MIME_TYPES = mimetypes.MimeTypes()


class _FileStream(StreamingResponse):
    """Keep the file and any containing tar open until the response ends."""

    def __init__(
        self,
        resources: contextlib.ExitStack,
        chunks: Iterator[bytes],
        *,
        status: int,
        headers: dict[str, str],
        media_type: str,
    ) -> None:
        super().__init__(
            chunks, status_code=status, headers=headers, media_type=media_type
        )
        self.resources = resources

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        with self.resources:
            await super().__call__(scope, receive, send)


def _chunks(source: IO[bytes], length: int) -> Iterator[bytes]:
    while length:
        chunk = source.read(min(length, 64 * 1024))
        if not chunk:
            break
        yield chunk
        length -= len(chunk)


def _byte_range(value: str, size: int) -> tuple[int, int]:
    """Return [start, stop) in the file, or raise for an unsatisfiable range."""
    match = re.fullmatch(r"bytes=([0-9]*)-([0-9]*)", value, re.IGNORECASE)
    if not match or not any(match.groups()):
        raise ValueError
    first, last = match.groups()
    if first:
        start = int(first)
        stop = min(int(last) + 1, size) if last else size
    else:
        start = max(0, size - int(last))
        stop = size
    if start >= stop:
        raise ValueError
    return start, stop


class FileChanged(Exception):
    """The file at the path is no longer the version the request is bound to."""


def file_version(status: os.stat_result) -> str:
    """A strong validator of one version of a file.

    A file regenerated at the same path is a new inode or, rewritten in place,
    a new modification time; either changes the validator.
    """
    return f"{status.st_ino:x}-{status.st_mtime_ns:x}-{status.st_size:x}"


def _open_bytes(
    resources: contextlib.ExitStack,
    path: Path,
    member: str | None,
    expected: str | None,
) -> tuple[IO[bytes], int, str, str]:
    if member is not None and path.suffix.lower() != ".luml":
        raise FlowError("archive entries require a .luml file")
    # The validator is taken from the open file, so it describes the bytes
    # served even when the path is replaced while the request runs.
    source = resources.enter_context(path.open("rb"))
    status = os.fstat(source.fileno())
    version = file_version(status)
    # Compared before the archive is parsed: a replacement that lacks the
    # member or is still being written is a change, not a missing entry.
    if expected is not None and expected != version:
        raise FileChanged(path)
    if member is None:
        return source, status.st_size, path.name, version
    archive = resources.enter_context(tarfile.open(fileobj=source, mode="r:"))
    info = archive.getmember(member)
    if not info.isfile():
        raise KeyError(member)
    entry = archive.extractfile(info)
    assert entry is not None
    return resources.enter_context(entry), info.size, info.name, version


def file_bytes_response(
    request: Request,
    path: Path,
    member: str | None = None,
    *,
    version: str | None = None,
) -> Response:
    """Serve a file or archive member, with Range support.

    With `version`, a request for any other version of the file raises
    `FileChanged` instead of serving the bytes at the path now.
    """
    with contextlib.ExitStack() as resources:
        source, size, name, current = _open_bytes(resources, path, member, version)
        headers = {
            "ETag": f'"{current}"',
            "Accept-Ranges": "bytes",
            "Content-Disposition": "inline",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "no-referrer",
            "Cache-Control": "no-store",
        }
        media_type = _MIME_TYPES.guess_type(name)[0] or "application/octet-stream"
        # HTML, SVG and other active documents opened directly have an
        # opaque origin and cannot run scripts under the daemon's origin.
        if media_type == "text/html" or media_type.endswith(("/xml", "+xml")):
            headers["Content-Security-Policy"] = "sandbox; default-src 'none'"
        start, stop, status = 0, size, 200
        requested = request.headers.get("range")
        # Multiple ranges and conditional ranges without a validator
        # fall back to the complete representation.
        if (
            requested is not None
            and "," not in requested
            and "if-range" not in request.headers
        ):
            try:
                start, stop = _byte_range(requested, size)
            except ValueError:
                return Response(
                    status_code=416, headers={"Content-Range": f"bytes */{size}"}
                )
            source.seek(start)
            status = 206
            headers["Content-Range"] = f"bytes {start}-{stop - 1}/{size}"
        headers["Content-Length"] = str(stop - start)
        return _FileStream(
            resources.pop_all(),
            _chunks(source, stop - start),
            status=status,
            headers=headers,
            media_type=media_type,
        )
