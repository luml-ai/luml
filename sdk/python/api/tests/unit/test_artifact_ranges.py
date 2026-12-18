from collections.abc import Iterator
from unittest.mock import Mock

import httpx2
import pytest

from luml_api import FileDownloadError, LumlAPIError, LumlClient
from luml_api._types import Artifact
from luml_api.resources.artifacts import ArtifactResource

ORG = "0199c337-09f2-7af1-af5e-83fd7a5b51a0"
ORBIT = "0199c337-09f3-753e-9def-b27745e69be6"
COLLECTION = "0199c337-09f4-7a01-9f5f-5f68db62cf70"


@pytest.fixture
def resource(mock_sync_client: Mock, sample_artifact: Artifact) -> ArtifactResource:
    sample_artifact.size = 10_000_000_000
    sample_artifact.file_index = {"file": (9_000_000_000, 4), "empty": (512, 0)}
    mock_sync_client.timeout = 10
    mock_sync_client.get.side_effect = [
        sample_artifact.model_dump(),
        {"url": "https://bucket.test/artifact?signature=private"},
    ]
    return ArtifactResource(mock_sync_client)


def test_one_request_per_member_or_slice(
    resource: ArtifactResource,
    mock_sync_client: Mock,
    sample_artifact: Artifact,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ranges: list[str] = []

    def serve(
        transport: httpx2.HTTPTransport, request: httpx2.Request
    ) -> httpx2.Response:
        assert request.method == "GET"
        assert request.url.host == "bucket.test"
        assert "authorization" not in request.headers
        assert request.headers["accept-encoding"] == "identity"
        ranges.append(request.headers["range"])
        span = ranges[-1].removeprefix("bytes=")
        return httpx2.Response(
            206,
            headers={"Content-Range": f"bytes {span}/10000000000"},
            content=b"abcd" if len(ranges) == 1 else b"bc",
        )

    monkeypatch.setattr(httpx2.HTTPTransport, "handle_request", serve)
    with resource.open_remote(sample_artifact.id) as remote:
        assert remote.artifact.name == sample_artifact.name
        assert remote.read_member("empty") == b""
        assert mock_sync_client.get.call_count == 1
        assert remote.read_member("file") == b"abcd"
        assert remote.read_member("file", offset=1, size=2) == b"bc"
    assert mock_sync_client.get.call_count == 2
    assert ranges == ["bytes=9000000000-9000000003", "bytes=9000000001-9000000002"]


def test_bad_ranges_never_reach_the_bucket(
    resource: ArtifactResource, sample_artifact: Artifact, mock_sync_client: Mock
) -> None:
    with resource.open_remote(sample_artifact.id) as remote:
        with pytest.raises(ValueError, match="not found"):
            remote.read_member("missing")
        for offset, size in [(-1, 1), (0, -1), (2, 3), (5, None), (True, 1)]:
            with pytest.raises(ValueError, match="range"):
                remote.read_member("file", offset=offset, size=size)
    assert mock_sync_client.get.call_count == 1


@pytest.mark.parametrize(
    "url", [None, "file:///private", "https://private@bucket.test"]
)
def test_invalid_download_link(
    mock_sync_client: Mock, sample_artifact: Artifact, url: str | None
) -> None:
    sample_artifact.file_index = {"file": (512, 2)}
    mock_sync_client.timeout = 10
    mock_sync_client.get.side_effect = [sample_artifact.model_dump(), {"url": url}]
    with (
        ArtifactResource(mock_sync_client).open_remote(sample_artifact.id) as remote,
        pytest.raises(FileDownloadError, match="download URL") as error,
    ):
        remote.read_member("file")
    assert "private" not in str(error.value)


def test_network_error_does_not_expose_signed_link(
    resource: ArtifactResource,
    sample_artifact: Artifact,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fail(
        transport: httpx2.HTTPTransport, request: httpx2.Request
    ) -> httpx2.Response:
        raise httpx2.ReadError(str(request.url), request=request)

    monkeypatch.setattr(httpx2.HTTPTransport, "handle_request", fail)
    with (
        resource.open_remote(sample_artifact.id) as remote,
        pytest.raises(FileDownloadError, match="range") as error,
    ):
        remote.read_member("file")
    assert "private" not in str(error.value)


@pytest.mark.parametrize("entry", [(-1, 8), (1, -2), (0, 1024), (1, 10**12)])
def test_invalid_member_index(
    mock_sync_client: Mock, sample_artifact: Artifact, entry: tuple[int, int]
) -> None:
    sample_artifact.file_index = {"file": entry}
    mock_sync_client.get.return_value = sample_artifact.model_dump()
    mock_sync_client.timeout = 10
    with (
        pytest.raises(ValueError, match="range"),
        ArtifactResource(mock_sync_client).open_remote(sample_artifact.id),
    ):
        pytest.fail("Invalid member index accepted")


@pytest.mark.parametrize(
    ("status", "span", "body", "message"),
    [
        (200, "", b"", r"refused range request \(HTTP 200\)"),
        (403, "", b"", r"request failed \(HTTP 403\)"),
        (416, "", b"", r"request failed \(HTTP 416\)"),
        (206, "", b"abcd", "range"),
        (206, "bytes 0-3/10000000000", b"abcd", "range"),
        (206, "bytes 9000000000-9000000003/9000000004", b"abcd", "range"),
        (206, "bytes 9000000000-9000000003/10000000000", b"abc", "range"),
        (206, "bytes 9000000000-9000000003/10000000000", b"abcde", "range"),
    ],
)
def test_refused_or_corrupt_range_is_never_retried_or_exposed(
    resource: ArtifactResource,
    sample_artifact: Artifact,
    monkeypatch: pytest.MonkeyPatch,
    status: int,
    span: str,
    body: bytes,
    message: str,
) -> None:
    calls: list[str] = []

    class Body(httpx2.SyncByteStream):
        def __iter__(self) -> Iterator[bytes]:
            assert status == 206
            assert span == "bytes 9000000000-9000000003/10000000000"
            yield body

    def serve(
        transport: httpx2.HTTPTransport, request: httpx2.Request
    ) -> httpx2.Response:
        calls.append(request.headers["range"])
        return httpx2.Response(status, headers={"Content-Range": span}, stream=Body())

    monkeypatch.setattr(httpx2.HTTPTransport, "handle_request", serve)
    with (
        resource.open_remote(sample_artifact.id) as remote,
        pytest.raises(FileDownloadError, match=message) as error,
    ):
        remote.read_member("file")
    assert "private" not in str(error.value)
    assert len(calls) == 1


def test_work_token_stays_in_its_orbit(
    monkeypatch: pytest.MonkeyPatch, sample_artifact: Artifact
) -> None:
    paths: list[str] = []
    prefix = f"/api/v1/organizations/{ORG}/orbits/{ORBIT}"

    def serve(
        transport: httpx2.HTTPTransport, request: httpx2.Request
    ) -> httpx2.Response:
        assert request.url.host == "platform.test"
        assert request.headers["authorization"] == "Bearer work_test"
        paths.append(request.url.path)
        return httpx2.Response(200, json=sample_artifact.model_dump())

    monkeypatch.setattr(httpx2.HTTPTransport, "handle_request", serve)
    with pytest.raises(LumlAPIError, match="orbit"):
        LumlClient(api_key="work_test")
    with LumlClient(
        base_url="https://platform.test/api",
        api_key="work_test",
        organization=ORG,
        orbit=ORBIT,
        collection=COLLECTION,
    ) as client:
        with client.artifacts.open_remote(sample_artifact.id) as remote:
            assert remote.artifact == sample_artifact
        for url in (
            "/v1/users/me/organizations",
            f"https://elsewhere.test{prefix}/artifacts",
            f"https://platform.test{prefix}/%2e%2e/other",
        ):
            with pytest.raises(LumlAPIError, match="orbit"):
                client.get(url)
        client.orbit = ORG
        with pytest.raises(LumlAPIError, match="orbit"):
            client.artifacts.list()
    assert paths == [
        f"{prefix}/collections/{COLLECTION}/artifacts/{sample_artifact.id}"
    ]
