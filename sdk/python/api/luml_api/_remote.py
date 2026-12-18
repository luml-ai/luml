from functools import cached_property
from typing import TYPE_CHECKING

import httpx2

from luml_api._exceptions import FileDownloadError
from luml_api._types import Artifact

if TYPE_CHECKING:
    from luml_api.resources.artifacts import ArtifactResource


class RemoteArtifact:
    """Indexed bucket reads within a client.artifacts.open_remote() context."""

    def __init__(
        self, resource: "ArtifactResource", artifact: Artifact, bucket: httpx2.Client
    ) -> None:
        for start, length in artifact.file_index.values():
            if (
                start < 0
                or length < 0
                or start + length > artifact.size
                or length == artifact.size
            ):
                raise ValueError("Invalid artifact member range")
        self.artifact: Artifact = artifact
        self._resource: ArtifactResource = resource
        self._bucket: httpx2.Client = bucket

    @cached_property
    def _url(self) -> httpx2.URL:
        info = self._resource.download_url(
            self.artifact.id, collection_id=self.artifact.collection_id
        )
        if not isinstance(info, dict) or not isinstance(info.get("url"), str):
            raise FileDownloadError(" Missing download URL.")
        try:
            url = httpx2.URL(info["url"])
        except httpx2.InvalidURL:
            raise FileDownloadError(" Invalid download URL.") from None
        if url.scheme not in ("http", "https") or not url.host or url.userinfo:
            raise FileDownloadError(" Invalid download URL.")
        return url

    def read_member(
        self, name: str, *, offset: int = 0, size: int | None = None
    ) -> bytes:
        """Read a member or a byte range relative to the start of its data."""
        if name not in self.artifact.file_index:
            raise ValueError(f"Artifact member {name!r} not found")
        start, length = self.artifact.file_index[name]
        if (
            type(offset) is not int
            or not 0 <= offset <= length
            or (
                size is not None
                and (type(size) is not int or not 0 <= size <= length - offset)
            )
        ):
            raise ValueError("Invalid range within artifact member")
        size = length - offset if size is None else size
        if size == 0:
            return b""

        start += offset
        span = f"{start}-{start + size - 1}"
        headers = {"Range": f"bytes={span}", "Accept-Encoding": "identity"}
        url = self._url
        try:
            with self._bucket.stream("GET", url, headers=headers) as response:
                if response.status_code != 206:
                    reason = (
                        "refused range request"
                        if response.status_code == 200
                        else "request failed"
                    )
                    raise FileDownloadError(
                        f" Bucket {reason} (HTTP {response.status_code})."
                    )
                if (
                    response.headers.get("content-range")
                    != f"bytes {span}/{self.artifact.size}"
                    or response.headers.get("content-encoding", "identity")
                    != "identity"
                ):
                    raise FileDownloadError(" Invalid range response from bucket.")
                data = bytearray()
                for chunk in response.iter_bytes():
                    if len(data) + len(chunk) > size:
                        raise FileDownloadError(" Oversized range response.")
                    data.extend(chunk)
        except (httpx2.HTTPError, httpx2.InvalidURL):
            # HTTP exception text can include the signed download URL.
            raise FileDownloadError(" Bucket range request failed.") from None
        if len(data) != size:
            raise FileDownloadError(" Incomplete range response.")
        return bytes(data)
