import errno
import logging
from pathlib import Path
from uuid import uuid4

import httpx2
import pytest

from luml_session_runner import logs
from luml_session_runner.redaction import Redactor

SIGNED = "https://bucket.example/logs/1?X-Amz-Signature=topsecret"


async def test_failed_log_upload_is_logged_without_the_signed_url(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    path = tmp_path / "log"
    path.write_bytes(b"Train\n")

    def platform(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(
            200,
            json={
                "url": SIGNED,
                "number": 1,
                "offset": 0,
                "index_url": None,
                "azure": False,
            },
        )

    def bucket(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(507)

    real = httpx2.AsyncClient
    monkeypatch.setattr(
        logs.httpx2,
        "AsyncClient",
        lambda: real(transport=httpx2.MockTransport(bucket)),
    )
    run = uuid4()
    with caplog.at_level(logging.WARNING):
        async with real(
            transport=httpx2.MockTransport(platform), base_url="http://platform/"
        ) as client:
            assert not await logs.upload_log(client, run, path, 6)
    assert f"Could not upload the log of session {run}" in caplog.text
    assert "status 507" in caplog.text
    assert "topsecret" not in caplog.text


@pytest.mark.parametrize(
    ("response", "settled"),
    [
        (httpx2.Response(204), True),
        (httpx2.Response(404, json={"detail": "Session not found"}), True),
        (httpx2.Response(404, json={"detail": "Not Found"}), False),
        (httpx2.Response(404, text="gateway"), False),
        (httpx2.Response(200, text="not a transfer"), False),
    ],
)
async def test_only_confirmed_or_withdrawn_logs_can_be_discarded(
    tmp_path: Path, response: httpx2.Response, settled: bool
) -> None:
    async with httpx2.AsyncClient(
        transport=httpx2.MockTransport(lambda request: response),
        base_url="http://platform/",
    ) as client:
        assert await logs.upload_log(client, uuid4(), tmp_path / "log", 6) is settled


@pytest.mark.parametrize("azure", [False, True])
async def test_large_log_upload_streams_only_the_announced_suffix(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, azure: bool
) -> None:
    path = tmp_path / "log"
    prefix = b"previous\n"
    data = b"training\n" * 300_000
    size = len(prefix + data)
    path.write_bytes(prefix + data + b"next upload")
    received: list[bytes] = []
    confirmed = False

    class Bucket(httpx2.AsyncBaseTransport):
        async def handle_async_request(
            self, request: httpx2.Request
        ) -> httpx2.Response:
            assert "authorization" not in request.headers
            assert "transfer-encoding" not in request.headers
            assert request.headers["content-length"] == str(len(data))
            assert ("x-ms-blob-type" in request.headers) is azure
            assert isinstance(request.stream, httpx2.AsyncByteStream)
            async for block in request.stream:
                received.append(block)
            return httpx2.Response(201 if azure else 200)

    def platform(request: httpx2.Request) -> httpx2.Response:
        nonlocal confirmed
        if request.url.path.endswith("/log/7"):
            confirmed = True
            return httpx2.Response(204)
        return httpx2.Response(
            200,
            json={
                "url": SIGNED,
                "number": 7,
                "offset": len(prefix),
                "index_url": None,
                "azure": azure,
            },
        )

    real = httpx2.AsyncClient
    monkeypatch.setattr(logs.httpx2, "AsyncClient", lambda: real(transport=Bucket()))
    async with real(
        transport=httpx2.MockTransport(platform), base_url="http://platform/"
    ) as client:
        assert await logs.upload_log(client, uuid4(), path, size)
    assert confirmed
    assert b"".join(received) == data
    assert max(map(len, received)) < len(data) // 2


@pytest.mark.parametrize("part", ["index", "chunk"])
@pytest.mark.parametrize("status", [200, 202])
async def test_storage_gateway_reply_cannot_confirm_missing_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, part: str, status: int
) -> None:
    path = tmp_path / "log"
    path.write_bytes(b"epoch 1")
    receipts: list[str] = []

    def platform(request: httpx2.Request) -> httpx2.Response:
        if request.url.path.endswith("/log"):
            return httpx2.Response(
                200,
                json={
                    "url": SIGNED,
                    "index_url": "https://bucket.example/index",
                    "number": 1,
                    "offset": 0,
                    "azure": False,
                },
            )
        receipts.append(request.url.path)
        return httpx2.Response(204)

    def bucket(request: httpx2.Request) -> httpx2.Response:
        if (request.url.path == "/index") == (part == "index"):
            return httpx2.Response(
                status, content=b"<html>Login</html>" if status == 200 else b""
            )
        return httpx2.Response(200)

    real = httpx2.AsyncClient
    monkeypatch.setattr(
        logs.httpx2, "AsyncClient", lambda: real(transport=httpx2.MockTransport(bucket))
    )
    async with real(
        transport=httpx2.MockTransport(platform), base_url="http://platform/"
    ) as client:
        assert not await logs.upload_log(client, uuid4(), path, 7)
    assert not receipts


async def test_streamed_suffix_survives_partial_receipts_and_restarts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(logs, "BLOCK_SIZE", 29)
    events = tmp_path / "events"
    saved = tmp_path / "log"
    redactor = Redactor({"TOKEN": "private-value"})
    events.write_bytes(b"Already captured: private-value\nfirst privat")
    offset, size = await logs.append_log(events, saved, redactor, 0, 0, final=False)
    assert saved.read_bytes().endswith(b"first ")
    with events.open("ab") as output:
        output.write(b"e-value\n" + "epoch ✓ private-value\n".encode() * 53)
    expected = redactor.text(events.read_text()).encode()
    stream = logs.StreamingLog(saved, size, events, offset, redactor)
    assert (await stream.measure())[0] == len(expected)
    for start, count in [(0, 311), (0, 91), (91, 147), (100, 212)]:
        received = b"".join([part async for part in stream.read(start, count)])
        assert received == expected[start : start + count]
    resumed = logs.StreamingLog(saved, size, events, offset, redactor)
    received = expected[:312]
    while len(received) < len(expected):
        count = min(117, len(expected) - len(received))
        received += b"".join(
            [part async for part in resumed.read(len(received), count)]
        )
    assert received == expected
    assert saved.stat().st_size == size


async def test_failed_log_sync_reclaims_space_for_the_saved_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "log"
    events = tmp_path / "events"
    prefix = b"already confirmed\n"
    path.write_bytes(prefix)
    events.write_bytes(prefix + b"unconfirmed\n" * 8192)

    def no_space(descriptor: int) -> None:
        raise OSError(errno.ENOSPC, "Disk full")

    monkeypatch.setattr(logs.os, "fsync", no_space)
    with pytest.raises(OSError, match="Disk full"):
        await logs.append_log(
            events, path, Redactor({}), len(prefix), len(prefix), final=True
        )
    assert path.read_bytes() == prefix


@pytest.mark.parametrize("size", ["", "-1", "unknown", "0", "6", "7", "9" * 100])
async def test_invalid_final_size_never_confirms_or_extends_a_saved_log(
    tmp_path: Path, size: str
) -> None:
    log = tmp_path / "log"
    log.write_bytes(b"saved\n")
    attempts: list[str] = []

    def platform(request: httpx2.Request) -> httpx2.Response:
        attempts.append(request.url.params["size"])
        return httpx2.Response(409, headers={"X-Final-Log-Size": size})

    async with httpx2.AsyncClient(
        base_url="https://platform.test", transport=httpx2.MockTransport(platform)
    ) as client:
        assert not await logs.upload_log(client, uuid4(), log, log.stat().st_size)
    assert attempts == ["6"]
