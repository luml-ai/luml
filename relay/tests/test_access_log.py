import logging
from collections.abc import AsyncGenerator, Iterator
from typing import Any

import pytest
from starlette.types import Receive, Scope, Send
from uvicorn.config import LOGGING_CONFIG
from uvicorn.logging import AccessFormatter
from uvicorn.protocols.utils import get_client_addr, get_path_with_query_string
from websockets.exceptions import InvalidStatus

from luml_relay.access_log import AccessLogRedactionFilter, install_access_log_redaction
from luml_relay.frames import RelayLimits
from luml_relay.relay import LAUNCH_PATH, Relay
from luml_relay.tokens import TokenKind
from tests.harness import (
    FakeRelayApi,
    create_relay,
    running_agent,
    serve,
    viewer,
    viewer_websocket,
)


def _record(logger: str, message: object, *arguments: object) -> logging.LogRecord:
    return logging.LogRecord(logger, logging.INFO, __file__, 0, message, arguments, None)


def _uvicorn_arguments(path: str, query: bytes) -> tuple[str, str]:
    scope: Any = {"client": ("203.0.113.7", 51234), "path": path, "query_string": query}
    return get_client_addr(scope), get_path_with_query_string(scope)


def _http_record(path: str, query: bytes, status: int) -> logging.LogRecord:
    client, target = _uvicorn_arguments(path, query)
    return _record(
        AccessLogRedactionFilter.access_logger,
        '%s - "%s %s HTTP/%s" %d',
        client,
        "GET",
        target,
        "1.1",
        status,
    )


class _RequestLog(logging.Handler):
    def __init__(self) -> None:
        super().__init__(logging.INFO)
        self.messages: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.messages.append(record.getMessage())


@pytest.fixture()
def relay(luml: FakeRelayApi, relay_limits: RelayLimits, monkeypatch: pytest.MonkeyPatch) -> Relay:
    for name in (AccessLogRedactionFilter.access_logger, AccessLogRedactionFilter.server_logger):
        monkeypatch.setattr(logging.getLogger(name), "filters", [])
    return create_relay(luml, relay_limits)


@pytest.fixture(params=["relay-server", "plain-server"])
async def relay_port(request: pytest.FixtureRequest, relay: Relay) -> AsyncGenerator[int]:
    async def relay_without_its_server(scope: Scope, receive: Receive, send: Send) -> None:
        await relay(scope, receive, send)

    app = relay if request.param == "relay-server" else relay_without_its_server
    async with serve(app) as port:
        yield port


@pytest.fixture()
def request_log(relay_port: int, service_port: int) -> Iterator[list[str]]:
    handler = _RequestLog()
    loggers = [
        logging.getLogger(name)
        for name in (AccessLogRedactionFilter.access_logger, AccessLogRedactionFilter.server_logger)
    ]
    levels = [logger.level for logger in loggers]
    for logger in loggers:
        logger.setLevel(logging.INFO)
        logger.addHandler(handler)
    yield handler.messages
    for logger, level in zip(loggers, levels, strict=True):
        logger.removeHandler(handler)
        logger.setLevel(level)


class TestAccessLog:
    @pytest.mark.parametrize(
        ("path", "query", "expected"),
        [
            ("/.luml-relay/launch", b"token=abc.def-ghi", "/.luml-relay/launch"),
            ("/api/runs", b"token=abc&owner=jane%40example.com", "/api/runs"),
            ("/search", b"q=sku?code=blue", "/search"),
            ("/files/what?.txt", b"token=abc", "/files/what%3F.txt"),
            ("/health", b"", "/health"),
        ],
    )
    def test_http_request_line_loses_the_client_address_and_the_query(
        self, path: str, query: bytes, expected: str
    ) -> None:
        record = _http_record(path, query, 200)

        assert AccessLogRedactionFilter().filter(record)

        assert record.getMessage() == f'- - "GET {expected} HTTP/1.1" 200'

    @pytest.mark.parametrize(
        ("message", "status", "expected"),
        [
            ('%s - "WebSocket %s" [accepted]', (), '- - "WebSocket /connect" [accepted]'),
            ('%s - "WebSocket %s" 403', (), '- - "WebSocket /connect" 403'),
            ('%s - "WebSocket %s" %d', (503,), '- - "WebSocket /connect" 503'),
        ],
    )
    def test_websocket_line_loses_the_client_address_and_the_query(
        self, message: str, status: tuple[int, ...], expected: str
    ) -> None:
        record = _record(
            AccessLogRedactionFilter.server_logger,
            message,
            *_uvicorn_arguments("/connect", b"token=abc"),
            *status,
        )

        assert AccessLogRedactionFilter().filter(record)

        assert record.getMessage() == expected

    def test_uvicorn_formats_the_redacted_request_line(self) -> None:
        record = _http_record("/.luml-relay/launch", b"token=abc", 303)
        formatter = AccessFormatter(LOGGING_CONFIG["formatters"]["access"]["fmt"], use_colors=False)

        AccessLogRedactionFilter().filter(record)

        assert formatter.format(record) == (
            'INFO:     - - "GET /.luml-relay/launch HTTP/1.1" 303 See Other'
        )

    @pytest.mark.parametrize(
        ("message", "arguments"),
        [
            ("%s requested %s", ("203.0.113.7:51234", "/api/runs?token=abc")),
            ('%s - "%s %s HTTP/%s" %d', ("203.0.113.7:51234", "GET")),
            (ValueError("203.0.113.7:51234"), ()),
        ],
    )
    def test_access_logger_drops_a_record_of_another_shape(
        self, message: object, arguments: tuple[object, ...]
    ) -> None:
        record = _record(AccessLogRedactionFilter.access_logger, message, *arguments)

        assert not AccessLogRedactionFilter().filter(record)

    def test_server_logger_keeps_its_other_records(self) -> None:
        record = _record(
            AccessLogRedactionFilter.server_logger, "Started server process [%d]", 4242
        )

        assert AccessLogRedactionFilter().filter(record)

        assert record.getMessage() == "Started server process [4242]"

    def test_install_adds_one_filter_to_each_uvicorn_logger(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        loggers = [logging.getLogger(name) for name in ("uvicorn.access", "uvicorn.error")]
        for logger in loggers:
            monkeypatch.setattr(logger, "filters", [])

        install_access_log_redaction()
        install_access_log_redaction()

        for logger in loggers:
            assert [type(item) for item in logger.filters] == [AccessLogRedactionFilter]

    async def test_the_served_relay_logs_no_client_address_and_no_query(
        self,
        relay: Relay,
        relay_port: int,
        service_port: int,
        luml: FakeRelayApi,
        expose_token: str,
        view_token: str,
        request_log: list[str],
    ) -> None:
        launch_token = luml.issue(TokenKind.VIEW)

        async with running_agent(relay, relay_port, expose_token, service_port):
            async with viewer(relay_port, None) as client:
                launched = await client.get(LAUNCH_PATH, params={"token": launch_token})
            async with viewer(relay_port, view_token) as client:
                answered = await client.get("/api/runs", params={"token": "flow-session-token"})
            async with viewer_websocket(
                relay_port, view_token, "/ws/echo?token=flow-session-token"
            ) as websocket:
                greeting = await websocket.recv()
            with pytest.raises(InvalidStatus):
                await viewer_websocket(relay_port, None, "/ws/echo?token=flow-session-token")

        assert (launched.status_code, answered.status_code, greeting) == (303, 200, "hello")
        assert '- - "WebSocket /connect" [accepted]' in request_log
        assert '- - "GET /.luml-relay/launch HTTP/1.1" 303' in request_log
        assert '- - "GET /api/runs HTTP/1.1" 200' in request_log
        assert '- - "WebSocket /ws/echo" [accepted]' in request_log
        assert '- - "WebSocket /ws/echo" 401' in request_log
        logged = "\n".join(request_log)
        for leaked in ("127.0.0.1", "?", launch_token, "flow-session-token"):
            assert leaked not in logged
