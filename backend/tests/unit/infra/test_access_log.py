import logging
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx2
import pytest
from luml.infra.access_log import (
    AccessLogRedactionFilter,
    install_access_log_redaction,
)
from uvicorn.config import LOGGING_CONFIG
from uvicorn.logging import AccessFormatter
from uvicorn.protocols.utils import get_client_addr, get_path_with_query_string


def _record(logger: str, message: object, *arguments: object) -> logging.LogRecord:
    return logging.LogRecord(
        logger, logging.INFO, __file__, 0, message, arguments, None
    )


def _uvicorn_arguments(path: str, query: bytes) -> tuple[str, str]:
    scope: Any = {
        "client": ("203.0.113.7", 51234),
        "path": path,
        "query_string": query,
    }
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


class TestAccessLog:
    backend_dir = Path(__file__).resolve().parents[3]

    @pytest.mark.parametrize(
        ("path", "query", "expected"),
        [
            (
                "/v1/auth/confirm-email",
                b"confirmation_token=abc.def-ghi",
                "/v1/auth/confirm-email",
            ),
            (
                "/v1/auth/google/callback",
                b"state=abc&code=4%2F0AbCdEf",
                "/v1/auth/google/callback",
            ),
            (
                "/v1/platform-admin/users",
                b"search=jane%40example.com",
                "/v1/platform-admin/users",
            ),
            ("/v1/tracks", b"search=sku?code=blue", "/v1/tracks"),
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
            (
                '%s - "WebSocket %s" [accepted]',
                (),
                '- - "WebSocket /connect" [accepted]',
            ),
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
        record = _http_record("/v1/auth/confirm-email", b"confirmation_token=abc", 400)
        formatter = AccessFormatter(
            LOGGING_CONFIG["formatters"]["access"]["fmt"], use_colors=False
        )

        AccessLogRedactionFilter().filter(record)

        assert formatter.format(record) == (
            'INFO:     - - "GET /v1/auth/confirm-email HTTP/1.1" 400 Bad Request'
        )

    @pytest.mark.parametrize(
        ("message", "arguments"),
        [
            ("%s requested %s", ("203.0.113.7:51234", "/v1/users/me?token=abc")),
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
        loggers = [
            logging.getLogger(name) for name in ("uvicorn.access", "uvicorn.error")
        ]
        for logger in loggers:
            monkeypatch.setattr(logger, "filters", [])

        install_access_log_redaction()
        install_access_log_redaction()

        for logger in loggers:
            assert [type(item) for item in logger.filters] == [AccessLogRedactionFilter]

    @pytest.mark.parametrize(
        "application",
        [["luml.server:app"], ["luml.service:AppService", "--factory"]],
        ids=["server-module", "app-factory"],
    )
    def test_the_served_app_logs_no_client_address_and_no_query(
        self, application: list[str]
    ) -> None:
        environment = {
            name: value
            for name, value in os.environ.items()
            if not name.startswith("UVICORN_")
        }
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
            server = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    *application,
                    "--fd",
                    str(listener.fileno()),
                ],
                cwd=self.backend_dir,
                env={**environment, "PYTEST_VERSION": "1", "LOGFIRE_TOKEN": ""},
                pass_fds=[listener.fileno()],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
            )
        try:
            deadline = time.monotonic() + 60
            while True:
                try:
                    response = httpx2.get(
                        f"http://127.0.0.1:{port}/v1/auth/confirm-email",
                        params={"confirmation_token": "secret-value"},
                        headers={"X-Forwarded-For": "203.0.113.7"},
                        trust_env=False,
                    )
                    break
                except httpx2.TransportError:
                    assert server.poll() is None
                    assert time.monotonic() < deadline
                    time.sleep(0.2)
            assert response.status_code == 400
            with socket.create_connection(("127.0.0.1", port), timeout=10) as upgrade:
                upgrade.sendall(
                    b"GET /v1/auth/confirm-email?confirmation_token=secret-value"
                    b" HTTP/1.1\r\n"
                    b"Host: 127.0.0.1\r\n"
                    b"Upgrade: websocket\r\n"
                    b"Connection: Upgrade\r\n"
                    b"Sec-WebSocket-Key: dGhlIHNhbXBsZSBub25jZQ==\r\n"
                    b"Sec-WebSocket-Version: 13\r\n"
                    b"X-Forwarded-For: 203.0.113.7\r\n\r\n"
                )
                assert upgrade.recv(1024).startswith(b"HTTP/1.1 403")
        finally:
            server.terminate()
            output, _ = server.communicate(timeout=30)
        lines = output.splitlines()
        assert (
            'INFO:     - - "GET /v1/auth/confirm-email HTTP/1.1" 400 Bad Request'
            in lines
        )
        assert 'INFO:     - - "WebSocket /v1/auth/confirm-email" 403' in lines
        assert "secret-value" not in output
        assert "203.0.113.7" not in output
