import logging
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx2
import pytest
from luml.infra.access_log import (
    ACCESS_LOGGER,
    AccessLogRedactionFilter,
    install_access_log_redaction,
    redact_query,
)

BACKEND_DIR = Path(__file__).resolve().parents[3]


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class TestAccessLogRedaction:
    @pytest.mark.parametrize(
        ("path", "expected"),
        [
            (
                "/v1/auth/change-email/confirm?token=abc.def-ghi",
                "/v1/auth/change-email/confirm?token=[redacted]",
            ),
            (
                "/v1/auth/confirm-email?confirmation_token=abc&next=1",
                "/v1/auth/confirm-email?confirmation_token=[redacted]&next=1",
            ),
            (
                "/v1/auth/google/callback?state=keep&code=abc",
                "/v1/auth/google/callback?state=keep&code=[redacted]",
            ),
            (
                "/v1/auth/change-email/confirm?%74oken=abc&c%6Fde=def",
                "/v1/auth/change-email/confirm?%74oken=[redacted]&c%6Fde=[redacted]",
            ),
            (
                "/v1/auth/change-email/confirm?token=abc#def&next=1",
                "/v1/auth/change-email/confirm?token=[redacted]&next=1",
            ),
            (
                "/v1/auth/google/callback?code=a%26b=c&code=d",
                "/v1/auth/google/callback?code=[redacted]&code=[redacted]",
            ),
            ("/v1/tracks?search=sku?code=blue", None),
            ("/v1/tracks?search=a%26code%3Dblue&token", None),
            ("/v1/orbits?page_token=keep&code_challenge=keep", None),
            ("/health", None),
        ],
    )
    def test_redacts_only_credential_query_values(
        self, path: str, expected: str | None
    ) -> None:
        assert redact_query(path) == (expected or path)

    def test_access_records_are_logged_without_credentials(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        logger = logging.getLogger(ACCESS_LOGGER)
        install_access_log_redaction()
        install_access_log_redaction()
        try:
            filters = [
                item
                for item in logger.filters
                if isinstance(item, AccessLogRedactionFilter)
            ]
            assert len(filters) == 1
            with caplog.at_level(logging.INFO, logger=ACCESS_LOGGER):
                logger.info(
                    '%s - "%s %s HTTP/%s" %d',
                    "127.0.0.1:5000",
                    "GET",
                    "/v1/auth/confirm-email-change?token=secret-value",
                    "1.1",
                    307,
                )
            assert "secret-value" not in caplog.text
            assert "token=[redacted]" in caplog.text
        finally:
            for item in filters:
                logger.removeFilter(item)

    def test_the_served_app_keeps_credentials_out_of_the_access_log(self) -> None:
        port = _free_port()
        server = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "luml.server:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
            ],
            cwd=BACKEND_DIR,
            env={**os.environ, "PYTEST_VERSION": "1", "LOGFIRE_TOKEN": ""},
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        try:
            deadline = time.monotonic() + 30
            while True:
                try:
                    response = httpx2.get(
                        f"http://127.0.0.1:{port}/v1/auth/confirm-email",
                        params={"confirmation_token": "secret-value"},
                    )
                    break
                except httpx2.TransportError:
                    assert server.poll() is None
                    assert time.monotonic() < deadline
                    time.sleep(0.2)
            assert response.status_code == 400
        finally:
            server.terminate()
            output, _ = server.communicate(timeout=30)
        assert "/v1/auth/confirm-email?confirmation_token=[redacted]" in output
        assert "secret-value" not in output
