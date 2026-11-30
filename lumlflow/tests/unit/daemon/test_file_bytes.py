import io
import os
import tarfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from luml.artifacts.dataset import save_tabular_dataset
from lumlflow.file_response import FileChanged, file_bytes_response, file_version
from lumlflow.flow.daemon import web
from lumlflow.flow.daemon.api import Api
from lumlflow.flow.daemon.hub import Hub
from lumlflow.flow.daemon.stream import Streams

from tests.helpers.daemon_fixtures import SESSION_TOKEN

TOKEN = "file-preview-token"


@pytest.fixture
def http(tmp_path: Path) -> Iterator[TestClient]:
    streams = Streams()
    hub = Hub(streams=streams)
    app = web.build_app(
        hub,
        Api(hub, directory=tmp_path),
        streams,
        token=TOKEN,
        session_token=SESSION_TOKEN,
        static=tmp_path,
    )
    with TestClient(app) as client:
        yield client


@pytest.fixture(params=["regular file", "archive member"])
def preview(
    request: pytest.FixtureRequest, tmp_path: Path
) -> tuple[str, dict[str, str]]:
    source = tmp_path / "series.csv"
    source.write_bytes(b"0123456789")
    if request.param == "archive member":
        archive = tmp_path / "dataset.luml"
        save_tabular_dataset(source, file_format="csv", output_path=str(archive))
        return web.FILE_ENTRY_PATH, {
            "path": str(archive),
            "name": "data/default/train/chunk_000.csv",
        }
    link = tmp_path / "latest.csv"
    link.symlink_to(source)
    return web.FILE_PATH, {"path": str(link)}


def test_file_bytes_require_the_workspace_token(http: TestClient, preview):
    route, params = preview
    assert http.get(route, params=params).status_code == 401
    assert http.get(route, params={**params, "token": "wrong"}).status_code == 401
    response = http.get(route, params=params, headers={web.TOKEN_HEADER: TOKEN})
    assert response.status_code == 200
    assert response.content == b"0123456789"
    assert response.headers["content-length"] == "10"
    assert response.headers["accept-ranges"] == "bytes"
    assert response.headers["content-disposition"] == "inline"
    assert response.headers["content-type"].startswith("text/csv")


def test_ranges_are_relative_to_the_requested_file(http: TestClient, preview):
    route, params = preview
    for interval, content_range, expected in (
        ("2-5", "2-5", b"2345"),
        ("8-", "8-9", b"89"),
        ("-3", "7-9", b"789"),
        ("7-99", "7-9", b"789"),
    ):
        response = http.get(
            route,
            params={**params, "token": TOKEN},
            headers={"Range": f"bytes={interval}"},
        )
        assert response.status_code == 206
        assert response.headers["content-range"] == f"bytes {content_range}/10"
        assert int(response.headers["content-length"]) == len(expected)
        assert response.content == expected
    refused = http.get(
        route, params={**params, "token": TOKEN}, headers={"Range": "bytes=10-"}
    )
    assert refused.status_code == 416
    assert refused.headers["content-range"] == "bytes */10"


def test_seek_near_the_end_of_a_large_video(http: TestClient, tmp_path: Path):
    video = tmp_path / "run.mp4"
    offset = 300 * 1024 * 1024
    with video.open("wb") as stream:
        stream.seek(offset)
        stream.write(b"frame")
    response = http.get(
        web.FILE_PATH,
        params={"path": str(video), "token": TOKEN},
        headers={"Range": f"bytes={offset}-"},
    )
    assert response.status_code == 206
    assert response.headers["content-type"] == "video/mp4"
    assert response.headers["content-length"] == "5"
    assert response.content == b"frame"


def test_file_bytes_reject_notebook_internals_and_relative_paths(
    http: TestClient, tmp_path: Path
):
    forbidden = tmp_path / "example.flow" / "test.txt"
    forbidden.parent.mkdir()
    forbidden.touch()
    for path in (str(forbidden), "relative.txt"):
        response = http.get(web.FILE_PATH, params={"path": path, "token": TOKEN})
        assert response.status_code == 400
        assert response.json()["error"]["kind"]
    missing = http.get(
        web.FILE_PATH, params={"path": str(tmp_path / "absent"), "token": TOKEN}
    )
    assert missing.status_code == 404


def test_html_previews_are_sandboxed(http: TestClient, tmp_path: Path):
    document = tmp_path / "report.html"
    document.write_text("<main>Report</main>")
    response = http.get(web.FILE_PATH, params={"path": str(document), "token": TOKEN})
    assert response.text == "<main>Report</main>"
    assert response.headers["content-type"].startswith("text/html")
    assert "sandbox" in response.headers["content-security-policy"]
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "no-referrer"


def test_only_regular_members_of_luml_archives_are_served(
    http: TestClient, tmp_path: Path
):
    source = tmp_path / "source.csv"
    source.write_text("x\n1\n")
    package = tmp_path / "package.luml"
    save_tabular_dataset(source, file_format="csv", output_path=str(package))
    with tarfile.open(package, "a") as archive:
        link = tarfile.TarInfo("link")
        link.type = tarfile.SYMTYPE
        link.linkname = str(source)
        archive.addfile(link)
    for member in ("missing", "link"):
        response = http.get(
            web.FILE_ENTRY_PATH,
            params={"path": str(package), "name": member, "token": TOKEN},
        )
        assert response.status_code == 404
    for invalid in (source, tmp_path / "invalid.luml"):
        invalid.write_bytes(b"not an archive")
        response = http.get(
            web.FILE_ENTRY_PATH,
            params={"path": str(invalid), "name": "manifest.json", "token": TOKEN},
        )
        assert response.status_code == 400


def test_compressed_archive_is_rejected_without_inflating_payloads(
    tmp_path: Path, http: TestClient, monkeypatch: pytest.MonkeyPatch
):
    import gzip
    import io

    package = tmp_path / "compressed.luml"
    member = tarfile.TarInfo("chunk")
    member.size = 2 * 1024 * 1024
    with tarfile.open(package, "w:gz") as archive:
        archive.addfile(member, io.BytesIO(bytes(member.size)))

    inflated = 0
    read = gzip._GzipReader.read

    def measured_read(*args, **kwargs):
        nonlocal inflated
        chunk = read(*args, **kwargs)
        inflated += len(chunk)
        return chunk

    monkeypatch.setattr(gzip._GzipReader, "read", measured_read)
    inspection = http.post(
        web.RPC_PATH,
        headers={web.TOKEN_HEADER: TOKEN},
        json={"method": "file.inspect", "params": {"path": str(package)}},
    )
    assert inspection.json()["result"]["kind"] == "unknown"
    assert inflated == 0
    response = http.get(
        web.FILE_ENTRY_PATH,
        params={"path": str(package), "name": member.name, "token": TOKEN},
        headers={"Range": "bytes=0-0"},
    )
    assert response.status_code == 400
    assert inflated == 0


def test_scoped_ticket_reads_only_the_selected_preview(http, preview, monkeypatch):
    route, params = preview
    assert http.post(web.FILE_PATH, params=params).status_code == 401
    issued = http.post(web.FILE_PATH, params=params, headers={web.TOKEN_HEADER: TOKEN})
    assert issued.status_code == 200
    ticket = issued.json()
    assert http.get(route, params=params | ticket).content == b"0123456789"
    assert (
        http.get(route, params=params | ticket | {"path": "/other"}).status_code == 401
    )
    assert (
        http.get(
            web.FILE_ENTRY_PATH, params=params | ticket | {"name": "other"}
        ).status_code
        == 401
    )
    if route == web.FILE_ENTRY_PATH:
        assert http.get(web.FILE_PATH, params=params | ticket).status_code == 401
    assert http.post(web.RPC_PATH, params=ticket).status_code == 401
    monkeypatch.setattr(web.time, "time", lambda: ticket["expires"] + 1)
    assert http.get(route, params=params | ticket).status_code == 401


def _experiment_archive(path: Path, database: bytes) -> None:
    """Write an archive the way a re-run cell does: a new file over the old path."""
    staged = path.with_suffix(".staged")
    with tarfile.open(staged, "w") as archive:
        member = tarfile.TarInfo("exp.db")
        member.size = len(database)
        archive.addfile(member, io.BytesIO(database))
    os.replace(staged, path)


def _inspect(http: TestClient, path: Path) -> dict:
    response = http.post(
        web.RPC_PATH,
        headers={web.TOKEN_HEADER: TOKEN},
        json={"method": "file.inspect", "params": {"path": str(path)}},
    )
    return response.json()["result"]


def test_range_reads_bound_to_an_opened_archive_refuse_its_replacement(
    http: TestClient, tmp_path: Path
):
    archive = tmp_path / "run.luml"
    old, new = bytes(range(256)) * 64, bytes(reversed(range(256))) * 64
    _experiment_archive(archive, old)
    version = _inspect(http, archive)["version"]
    params = {"path": str(archive), "name": "exp.db", web.VERSION_PARAM: version}
    ticket = http.post(
        web.FILE_PATH, params=params, headers={web.TOKEN_HEADER: TOKEN}
    ).json()
    url = params | ticket
    first = http.get(web.FILE_ENTRY_PATH, params=url, headers={"Range": "bytes=0-4095"})
    assert first.status_code == 206
    assert first.content == old[:4096]
    assert first.headers["etag"] == f'"{version}"'

    _experiment_archive(archive, new)

    # Unbound, the same range is served from the new archive: what a reader
    # with a page cache would otherwise splice onto the old pages.
    unbound = {key: value for key, value in url.items() if key != web.VERSION_PARAM}
    later = http.get(
        web.FILE_ENTRY_PATH, params=unbound, headers={"Range": "bytes=4096-8191"}
    )
    assert later.content == new[4096:8192]
    for bound in (
        http.get(web.FILE_ENTRY_PATH, params=url, headers={"Range": "bytes=4096-8191"}),
        http.get(web.FILE_ENTRY_PATH, params=url),
        http.post(web.FILE_PATH, params=params, headers={web.TOKEN_HEADER: TOKEN}),
    ):
        assert bound.status_code == 409
        assert bound.json()["error"]["kind"] == web.ARCHIVE_CHANGED
    renewed = _inspect(http, archive)["version"]
    assert renewed != version
    reopened = http.get(
        web.FILE_ENTRY_PATH,
        params=url | {web.VERSION_PARAM: renewed},
        headers={"Range": "bytes=4096-8191"},
    )
    assert reopened.content == new[4096:8192]


def _without_member(path: Path) -> None:
    staged = path.with_suffix(".staged")
    with tarfile.open(staged, "w") as archive:
        member = tarfile.TarInfo("other.db")
        member.size = 4
        archive.addfile(member, io.BytesIO(b"data"))
    os.replace(staged, path)


def _partly_written(path: Path) -> None:
    staged = path.with_suffix(".staged")
    staged.write_bytes(b"not a complete tar yet")
    os.replace(staged, path)


@pytest.fixture(params=[_without_member, _partly_written])
def unreadable_replacement(request: pytest.FixtureRequest):
    return request.param


def test_a_replacement_that_does_not_parse_is_still_a_change(
    tmp_path: Path, unreadable_replacement, monkeypatch: pytest.MonkeyPatch
):
    archive = tmp_path / "run.luml"
    _experiment_archive(archive, b"database")
    version = file_version(archive.stat())
    unreadable_replacement(archive)
    opened: list = []
    path_open = Path.open

    def recorded_open(self, *args, **kwargs):
        handle = path_open(self, *args, **kwargs)
        opened.append(handle)
        return handle

    monkeypatch.setattr(Path, "open", recorded_open)
    for headers in ([], [(b"range", b"bytes=0-3")]):
        request = Request({"type": "http", "headers": headers})
        with pytest.raises(FileChanged):
            file_bytes_response(request, archive, "exp.db", version=version)
    assert opened
    assert all(handle.closed for handle in opened)


def test_a_bound_request_for_an_unreadable_replacement_reports_the_change(
    http: TestClient, tmp_path: Path, unreadable_replacement
):
    archive = tmp_path / "run.luml"
    _experiment_archive(archive, b"database")
    version = _inspect(http, archive)["version"]
    unreadable_replacement(archive)
    params = {
        "path": str(archive),
        "name": "exp.db",
        web.VERSION_PARAM: version,
        "token": TOKEN,
    }
    for headers in ({}, {"Range": "bytes=0-3"}):
        response = http.get(web.FILE_ENTRY_PATH, params=params, headers=headers)
        assert response.status_code == 409
        assert response.json()["error"]["kind"] == web.ARCHIVE_CHANGED


def test_a_ticket_for_a_removed_archive_reports_the_change(
    http: TestClient, tmp_path: Path
):
    archive = tmp_path / "run.luml"
    _experiment_archive(archive, b"database")
    version = _inspect(http, archive)["version"]
    archive.unlink()
    response = http.post(
        web.FILE_PATH,
        params={"path": str(archive), "name": "exp.db", web.VERSION_PARAM: version},
        headers={web.TOKEN_HEADER: TOKEN},
    )
    assert response.status_code == 409
