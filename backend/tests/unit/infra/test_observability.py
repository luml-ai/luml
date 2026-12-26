import asyncio
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
import traceback
from collections.abc import Generator
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import cast
from unittest.mock import AsyncMock, Mock, patch

import httpx2
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from luml.handlers.auth import AuthHandler
from luml.handlers.emails import EmailHandler
from luml.infra import observability
from luml.infra.auth_rate_limits import AuthRateLimiter
from luml.infra.observability import (
    MAX_STATEMENT_LENGTH,
    ExportProblemHandler,
    SanitizedSpanExporter,
    configure_observability,
    reduce_stacktrace,
    traced,
)
from luml.settings import Settings, config
from opentelemetry import propagate, trace
from opentelemetry.context import Context
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.httpx import (
    HTTPX2ClientInstrumentor,
    HTTPXClientInstrumentor,
)
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import Event, ReadableSpan
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExportResult
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (
    InMemorySpanExporter,
)
from opentelemetry.sdk.util.instrumentation import InstrumentationScope
from opentelemetry.trace import SpanKind, Status, StatusCode
from pydantic import SecretStr, ValidationError
from redis.exceptions import RedisError
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

RECORD_LIMIT = 1000


@pytest.fixture
def captured_telemetry(
    monkeypatch: pytest.MonkeyPatch,
) -> Generator[InMemorySpanExporter]:
    for signal in ("TRACES", "LOGS", "METRICS"):
        monkeypatch.setenv(f"OTEL_{signal}_EXPORTER", "otlp")
    exporter = InMemorySpanExporter()
    root = logging.getLogger()
    original_handlers = root.handlers[:]
    platform_logger = logging.getLogger("luml.platform_admin")
    original_platform_handlers = platform_logger.handlers[:]
    original_platform_propagation = platform_logger.propagate
    app_logger = logging.getLogger("luml")
    original_app_level = app_logger.level
    original_propagator = propagate.get_global_textmap()
    monkeypatch.setattr(observability, "_tracer", observability._tracer)
    with (
        patch("luml.infra.observability.OTLPSpanExporter", return_value=exporter),
        patch("luml.infra.observability.BatchSpanProcessor", SimpleSpanProcessor),
    ):
        yield exporter
    root.handlers[:] = original_handlers
    platform_logger.handlers[:] = original_platform_handlers
    platform_logger.propagate = original_platform_propagation
    app_logger.setLevel(original_app_level)
    propagate.set_global_textmap(original_propagator)
    HTTPXClientInstrumentor().uninstrument()
    HTTPX2ClientInstrumentor().uninstrument()
    SQLAlchemyInstrumentor().uninstrument()


def enabled_settings(**updates: object) -> Settings:
    return config.model_copy(
        update={
            "LOGFIRE_TOKEN": SecretStr("test-token"),
            "LOGFIRE_SAMPLE_RATE": 1.0,
            **updates,
        }
    )


@pytest.mark.parametrize("token", [None, SecretStr(""), SecretStr("  ")])
def test_no_token_does_not_configure_or_export(token: SecretStr | None) -> None:
    app = FastAPI()
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    settings = config.model_copy(update={"LOGFIRE_TOKEN": token})
    with (
        patch("luml.infra.observability.logfire.configure") as configure,
        patch("luml.infra.observability.OTLPSpanExporter") as exporter,
    ):
        configure_observability(app, engine, settings)
    configure.assert_not_called()
    exporter.assert_not_called()
    assert TestClient(app).get("/openapi.json").status_code == 200
    engine.dispose()


@pytest.mark.parametrize(
    "tracestate",
    [
        pytest.param("a=b" + " " * 100_000 + "x", id="oversized-spaces"),
        pytest.param("a=b" + "\t" * 100_000 + "x", id="oversized-tabs"),
        pytest.param(
            ["a=b" + " " * 50_000, "c=d" + "\t" * 50_000 + "x"],
            id="multiple-oversized-headers",
        ),
        pytest.param("a=b" + " " * 8_000 + "x", id="malformed-within-limit"),
        pytest.param("malformed", id="malformed"),
        pytest.param("a=b", id="valid"),
    ],
)
def test_configured_propagator_handles_tracestate_promptly(
    captured_telemetry: InMemorySpanExporter, tracestate: str | list[str]
) -> None:
    engine = create_engine("sqlite://")
    try:
        configure_observability(
            FastAPI(),
            engine,
            enabled_settings(),
        )
        assert not propagate.get_global_textmap().fields
        carrier = {
            "traceparent": "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01",
            "tracestate": tracestate,
        }
        started = time.perf_counter()
        context = propagate.extract(carrier, context=Context())
        elapsed = time.perf_counter() - started

        assert elapsed < 0.05
        assert not trace.get_current_span(context).get_span_context().is_valid
    finally:
        engine.dispose()


@pytest.mark.parametrize("environment", ["dev", "staging", "prod"])
def test_exported_telemetry_is_useful_and_contains_no_request_or_sql_data(
    captured_telemetry: InMemorySpanExporter, environment: str, http_server: str
) -> None:
    app = FastAPI()
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    settings = config.model_copy(
        update={
            "LOGFIRE_TOKEN": SecretStr("test-token"),
            "LOGFIRE_ENVIRONMENT": environment,
            "LOGFIRE_SERVICE_VERSION": "test-version",
            "LOGFIRE_SAMPLE_RATE": 1.0,
        }
    )
    configure_observability(app, engine, settings)

    @app.get("/items/{item_id}")
    def items(item_id: str, email: str) -> dict[str, bool]:
        with engine.connect() as connection:
            connection.execute(text("SELECT 'sql-private-value'"))
        with httpx2.Client() as outgoing:
            assert (
                outgoing.get(
                    f"{http_server}/outgoing-private-value?api_key=http-private-value",
                    headers={"Authorization": "Bearer header-private-value"},
                ).status_code
                == 200
            )
        logging.getLogger("luml.test").info(
            "DSN %s",
            "postgresql://person:db-private-value@localhost/test",
            extra={
                "opaque": "log-extra-private-value",
                "http.route": "log-route-private-value",
                "db.system": "log-db-private-value",
            },
        )
        logging.getLogger("luml.test").info("handled %s", "item")
        return {"ok": True}

    @app.post("/items")
    def create_item(payload: dict[str, str]) -> dict[str, bool]:
        return {"ok": True}

    @app.get("/health")
    def health() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/failure")
    def failure() -> None:
        raise RuntimeError("password exception-private-value")

    @app.get("/plain-failure")
    def plain_failure() -> None:
        raise RuntimeError("plain failure")

    client = TestClient(app, raise_server_exceptions=False)
    assert (
        client.get("/items/path-private-value?email=person@example.com").status_code
        == 200
    )
    assert (
        client.post("/items", json={"opaque": "body-private-value"}).status_code == 200
    )
    assert client.get("/failure").status_code == 500
    assert client.get("/plain-failure").status_code == 500
    assert client.get("/health?token=health-private-value").status_code == 200
    spans = captured_telemetry.get_finished_spans()
    assert not any((s.attributes or {}).get("http.route") == "/health" for s in spans)

    serialized = json.dumps([json.loads(span.to_json()) for span in spans])
    for private_value in (
        "sql-private-value",
        "db-private-value",
        "log-extra-private-value",
        "log-route-private-value",
        "log-db-private-value",
        "exception-private-value",
        "path-private-value",
        "person@example.com",
        "health-private-value",
        "outgoing-private-value",
        "http-private-value",
        "header-private-value",
        "body-private-value",
    ):
        assert private_value not in serialized
    assert any(
        (s.attributes or {}).get("http.route") == "/items/{item_id}" for s in spans
    )
    assert any((s.attributes or {}).get("http.status_code") == 500 for s in spans)
    assert any((s.attributes or {}).get("db.system") == "sqlite" for s in spans)
    assert any(
        s.kind.name == "CLIENT"
        and s.name == "GET 127.0.0.1"
        and (s.attributes or {}).get("server.address") == "127.0.0.1"
        for s in spans
    )
    queries = [s for s in spans if (s.attributes or {}).get("db.system") == "sqlite"]
    assert [s.name for s in queries if s.name != "database connection"] == ["SELECT"]
    assert any((s.attributes or {}).get("db.statement") == "SELECT ?" for s in queries)
    assert any(
        (s.attributes or {}).get("logfire.logger_name") == "luml.test" for s in spans
    )
    assert any(
        (span.attributes or {}).get("logfire.msg") == "handled %s" for span in spans
    )
    exceptions = [
        event.attributes or {}
        for span in spans
        for event in span.events
        if (event.attributes or {}).get("exception.type") == "RuntimeError"
    ]
    assert all("exception.message" not in e for e in exceptions)
    assert any(
        'File "' in str(e.get("exception.stacktrace"))
        and str(e.get("exception.stacktrace")).endswith("\nRuntimeError")
        for e in exceptions
    )
    for span in spans:
        assert span.resource.attributes["service.name"] == "luml-backend"
        assert span.resource.attributes["service.version"] == "test-version"
        assert span.resource.attributes["deployment.environment.name"] == environment
    engine.dispose()


def test_unapproved_export_destination_is_rejected() -> None:
    with pytest.raises(ValidationError):
        config.model_validate(
            {**config.model_dump(), "LOGFIRE_BASE_URL": "https://untrusted.example"}
        )


def test_export_failure_does_not_fail_a_request(
    captured_telemetry: InMemorySpanExporter,
) -> None:
    app = FastAPI()
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    configure_observability(
        app,
        engine,
        enabled_settings(),
    )
    with patch.object(
        captured_telemetry, "export", side_effect=RuntimeError("offline")
    ):
        assert TestClient(app).get("/openapi.json").status_code == 200
    engine.dispose()


@pytest.fixture
def rejecting_collector(monkeypatch: pytest.MonkeyPatch) -> Generator[str]:
    for name in ("NO_PROXY", "no_proxy"):
        monkeypatch.setenv(name, "127.0.0.1")

    class RequestHandler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            self.rfile.read(int(self.headers.get("Content-Length", 0)))
            self.send_response(401)
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            pass

    server = HTTPServer(("127.0.0.1", 0), RequestHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()
    thread.join()


@pytest.mark.parametrize(
    ("token", "problem"),
    [
        ("pylf_v1_eu_privatetoken", "HTTP 401"),
        (" pylf_v1_eu_privatetoken", "HTTP 401"),
        ("pylf_v1_eu_privatetoken\n", "HTTP 401"),
        ("pylf_v1_eu_private\ntoken", "InvalidHeader"),
    ],
)
def test_rejected_export_is_reported_on_stderr_without_the_token(
    captured_telemetry: InMemorySpanExporter,
    rejecting_collector: str,
    capsys: pytest.CaptureFixture[str],
    token: str,
    problem: str,
) -> None:
    engine = create_engine("sqlite://")
    with patch("luml.infra.observability.OTLPSpanExporter", OTLPSpanExporter):
        configure_observability(
            FastAPI(),
            engine,
            enabled_settings(
                LOGFIRE_TOKEN=SecretStr(token),
                LOGFIRE_BASE_URL=rejecting_collector,
            ),
        )
    with traced("rejected export"):
        pass
    reported = capsys.readouterr().err
    assert re.fullmatch(
        rf"ERROR [\w.]+: telemetry export problem, {problem}\n", reported
    )
    assert "private" not in reported
    assert captured_telemetry.get_finished_spans() == ()
    engine.dispose()


def test_http_client_debug_logging_is_not_reported_as_an_export_problem(
    captured_telemetry: InMemorySpanExporter,
    rejecting_collector: str,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG, logger="urllib3")
    engine = create_engine("sqlite://")
    with patch("luml.infra.observability.OTLPSpanExporter", OTLPSpanExporter):
        configure_observability(
            FastAPI(), engine, enabled_settings(LOGFIRE_BASE_URL=rejecting_collector)
        )
    with traced("rejected export"):
        pass
    assert any(record.name.startswith("urllib3") for record in caplog.records)
    assert capsys.readouterr().err.count("telemetry export problem") == 1
    engine.dispose()


def test_failed_stderr_write_prints_nothing_from_the_export_record(
    capsys: pytest.CaptureFixture[str],
) -> None:
    class ClosedStream:
        def write(self, text: str) -> int:
            raise OSError

        def flush(self) -> None:
            pass

    ExportProblemHandler(ClosedStream()).handle(
        logging.LogRecord(
            "opentelemetry.exporter.otlp.proto.http.trace_exporter",
            logging.ERROR,
            __file__,
            1,
            "Failed to export %s batch code: %s, reason: %s",
            ("spans", 401, "collector-private-value"),
            None,
        )
    )
    assert capsys.readouterr().err == ""


@pytest.fixture
def http_server() -> Generator[str]:
    class RequestHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            self.send_response(200)
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            pass

    server = HTTPServer(("127.0.0.1", 0), RequestHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()
    thread.join()


def test_export_boundary_removes_untrusted_names_metadata_and_error_details() -> None:
    target = InMemorySpanExporter()
    exporter = SanitizedSpanExporter(
        target, Resource({"service.name": "luml-backend"}), RECORD_LIMIT
    )
    span = ReadableSpan(
        name="span-private-value",
        attributes={
            "unknown": "attribute-private-value",
            "logfire.logger_name": "luml.test",
            "logfire.msg": "message-private-value",
        },
        events=[
            Event(
                "exception",
                {
                    "exception.type": "ValueError",
                    "exception.message": "exception-private-value",
                    "exception.stacktrace": "stack-private-value",
                },
            )
        ],
        resource=Resource({"dsn": "resource-private-value"}),
        status=Status(StatusCode.ERROR, "status-private-value"),
        instrumentation_scope=InstrumentationScope("scope-private-value"),
        start_time=1,
        end_time=2,
    )
    exporter.export([span])
    exported = target.get_finished_spans()[0]
    assert "private-value" not in exported.to_json()
    assert exported.status.status_code == StatusCode.ERROR
    assert exported.start_time == 1
    assert exported.end_time == 2
    assert exported.events[0].attributes == {"exception.type": "ValueError"}


def test_exception_stacktrace_keeps_only_structure() -> None:
    stacktrace = "\n".join(
        [
            "Traceback (most recent call last):",
            '  File "/app/luml/handlers/auth.py", line 7, in login',
            "    session.execute(query, secret_value)",
            "    ~~~~~~~~~~~~~~~^^^^^^^",
            "asyncpg.exceptions.UniqueViolationError: duplicate secret",
            "DETAIL:  Key (email)=(secret@example.com) already exists.",
            "",
            "The above exception was the direct cause of the following exception:",
            "",
            "Traceback (most recent call last):",
            '  File "/app/luml/repositories/users.py", line 9, in create',
            "    await self.session.flush()",
            "sqlalchemy.exc.IntegrityError: (asyncpg...) secret",
            "[SQL: INSERT INTO users (email) VALUES ($1::VARCHAR)]",
            "[parameters: ('secret@example.com',)]",
            "",
            "During handling of the above exception, another exception occurred:",
            "",
            "Traceback (most recent call last):",
            '  File "/app/luml/handlers/auth.py", line 12, in login',
            "KeyError",
            "secret trailing text",
            '  File "secret", line 1, in secret',
        ]
    )
    target = InMemorySpanExporter()
    SanitizedSpanExporter(target, Resource({}), RECORD_LIMIT).export(
        [
            ReadableSpan(
                name="span",
                events=[
                    Event(
                        "exception",
                        {
                            "exception.type": "KeyError",
                            "exception.message": "secret",
                            "exception.stacktrace": stacktrace,
                        },
                    )
                ],
                start_time=1,
                end_time=2,
            )
        ]
    )
    event = target.get_finished_spans()[0].events[0].attributes or {}
    assert dict(event) == {
        "exception.type": "KeyError",
        "exception.stacktrace": "\n".join(
            [
                "Traceback (most recent call last):",
                '  File "/app/luml/handlers/auth.py", line 7, in login',
                "asyncpg.exceptions.UniqueViolationError",
                "The above exception was the direct cause of the following exception:",
                "Traceback (most recent call last):",
                '  File "/app/luml/repositories/users.py", line 9, in create',
                "sqlalchemy.exc.IntegrityError",
                "During handling of the above exception, another exception occurred:",
                "Traceback (most recent call last):",
                '  File "/app/luml/handlers/auth.py", line 12, in login',
                "KeyError",
            ]
        ),
    }


def test_backend_and_migration_import_without_observability_configuration() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from luml.server import app; from utils.db import migrate_db; "
            "assert app.openapi()['info']['title'] == 'LUML AI API'",
        ],
        env={**os.environ, "PYTEST_VERSION": "1", "LOGFIRE_TOKEN": ""},
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0


def test_legacy_otlp_settings_cannot_bypass_the_export_filter(
    captured_telemetry: InMemorySpanExporter, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://127.0.0.1:1")
    engine = create_engine("sqlite://")
    with (
        patch("logfire._internal.config.OTLPSpanExporter") as trace_exporter,
        patch("logfire._internal.config.OTLPLogExporter") as log_exporter,
        patch("logfire._internal.config.OTLPMetricExporter") as metric_exporter,
    ):
        configure_observability(
            FastAPI(),
            engine,
            enabled_settings(),
        )
    trace_exporter.assert_not_called()
    log_exporter.assert_not_called()
    metric_exporter.assert_not_called()
    engine.dispose()


@pytest.mark.parametrize("propagate", [True, False])
def test_platform_admin_logs_are_forwarded_once(
    captured_telemetry: InMemorySpanExporter, propagate: bool
) -> None:
    platform_logger = logging.getLogger("luml.platform_admin")
    platform_logger.propagate = propagate
    engine = create_engine("sqlite://")
    configure_observability(
        FastAPI(),
        engine,
        enabled_settings(),
    )
    logging.getLogger("luml.platform_admin.audit").info("audit entry")
    spans = captured_telemetry.get_finished_spans()
    audit_spans = [
        span
        for span in spans
        if (span.attributes or {}).get("logfire.logger_name")
        == "luml.platform_admin.audit"
    ]
    assert len(audit_spans) == 1
    assert (audit_spans[0].attributes or {})["logfire.msg"] == "audit entry"
    engine.dispose()


def test_backend_starts_and_exports_spans_with_tracing_enabled() -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            """
from unittest.mock import patch

from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

exporter = InMemorySpanExporter()
with (
    patch("luml.infra.observability.OTLPSpanExporter", return_value=exporter),
    patch("luml.infra.observability.BatchSpanProcessor", SimpleSpanProcessor),
):
    from luml.server import app

@app.get("/tracing-check")
def tracing_check():
    return {"ok": True}

with TestClient(app) as client:
    assert client.get("/tracing-check").json() == {"ok": True}
assert any(
    (span.attributes or {}).get("http.route") == "/tracing-check"
    for span in exporter.get_finished_spans()
)
""",
        ],
        env={
            **os.environ,
            "PYTEST_VERSION": "1",
            "LOGFIRE_TOKEN": "test-token",
            "LOGFIRE_SAMPLE_RATE": "1.0",
        },
        capture_output=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr.decode()


def export_span(
    name: str, attributes: dict[str, str], kind: SpanKind = SpanKind.INTERNAL
) -> ReadableSpan:
    target = InMemorySpanExporter()
    exporter = SanitizedSpanExporter(target, Resource({}), RECORD_LIMIT)
    exporter.export(
        [
            ReadableSpan(
                name=name, attributes=attributes, kind=kind, start_time=1, end_time=2
            )
        ]
    )
    return target.get_finished_spans()[0]


def export_query(statement: str, key: str = "db.statement") -> ReadableSpan:
    return export_span("SELECT luml", {"db.system": "postgresql", key: statement})


@pytest.mark.parametrize(
    ("statement", "expected"),
    [
        pytest.param(
            "SELECT * FROM users WHERE name = 'it''s secret' AND id = 42",
            "SELECT * FROM users WHERE name = ? AND id = ?",
            id="string-and-integer",
        ),
        pytest.param(
            "SELECT 3.14, .5, 1e10, 2.5E-3 FROM t",
            "SELECT ?, ?, ?, ? FROM t",
            id="numbers",
        ),
        pytest.param(
            "SELECT $$secret 1$$, $tag$secret $$ 2$tag$ FROM t",
            "SELECT ?, ? FROM t",
            id="dollar-quoted",
        ),
        pytest.param(
            "SELECT E'secret\\' 3' FROM t",
            "SELECT ? FROM t",
            id="escape-string",
        ),
        pytest.param(
            "SELECT 'unterminated secret 5",
            "SELECT ?",
            id="unterminated-string",
        ),
        pytest.param(
            "SELECT users_1.col2, anon_1.id FROM users AS users_1 "
            "WHERE users_1.id = $1::VARCHAR AND a = %(name)s AND b = :name",
            "SELECT users_1.col2, anon_1.id FROM users AS users_1 "
            "WHERE users_1.id = $1::VARCHAR AND a = %(name)s AND b = :name",
            id="placeholders-and-identifiers",
        ),
        pytest.param(
            'SELECT "col 9", "a""b" FROM "user"',
            'SELECT "col 9", "a""b" FROM "user"',
            id="quoted-identifiers",
        ),
        pytest.param(
            "/* secret 1 */ SELECT a -- secret 'x'\nFROM t /* secret */",
            "SELECT a FROM t",
            id="comments",
        ),
    ],
)
def test_database_statement_is_exported_with_literals_obfuscated(
    statement: str, expected: str
) -> None:
    attributes = export_query(statement).attributes or {}
    assert attributes["db.statement"] == expected
    assert "secret" not in json.dumps(dict(attributes))


def test_database_statement_keeps_its_attribute_name() -> None:
    attributes = export_query("SELECT 1", key="db.query.text").attributes or {}
    assert attributes["db.query.text"] == "SELECT ?"
    assert "db.statement" not in attributes


def test_long_database_statement_is_truncated() -> None:
    statement = "SELECT " + ", ".join(f"col_{i}" for i in range(1000)) + " FROM t"
    exported = str((export_query(statement).attributes or {})["db.statement"])
    assert len(exported) == MAX_STATEMENT_LENGTH
    assert exported.endswith("…")
    assert exported.startswith("SELECT col_0, col_1")


def test_sensitive_column_names_are_not_scrubbed_from_statements() -> None:
    statement = (
        "SELECT users.password, sessions.token FROM users WHERE users.auth_token = $1"
    )
    exported = export_query(statement)
    assert (exported.attributes or {})["db.statement"] == statement
    assert exported.name == "SELECT users"


@pytest.mark.parametrize(
    ("statement", "name"),
    [
        ("SELECT users.id FROM users WHERE users.id = $1", "SELECT users"),
        ("select id from public.orbits", "SELECT public.orbits"),
        ('SELECT "user".id FROM "user"', "SELECT user"),
        ("INSERT INTO users (id) VALUES ($1) RETURNING users.id", "INSERT users"),
        ("UPDATE users SET name=$1 WHERE users.id = $2", "UPDATE users"),
        ("DELETE FROM sessions WHERE sessions.id = $1", "DELETE sessions"),
        ("BEGIN", "BEGIN"),
        ("COMMIT", "COMMIT"),
        ("SELECT 1", "SELECT"),
        ("/* only a comment */", "database query"),
    ],
)
def test_database_span_is_named_by_operation_and_table(
    statement: str, name: str
) -> None:
    exported = export_query(statement)
    assert exported.name == name
    assert (exported.attributes or {})["logfire.msg"] == name
    assert (exported.attributes or {})["logfire.msg_template"] == name


def test_database_span_without_statement_keeps_generic_name() -> None:
    exported = export_span("SELECT luml", {"db.system": "postgresql"})
    assert exported.name == "database query"
    assert "db.statement" not in (exported.attributes or {})


def test_database_connection_span_is_unchanged() -> None:
    exported = export_span(
        "connect", {"db.system": "postgresql", "db.statement": "SELECT 'secret'"}
    )
    assert exported.name == "database connection"
    assert (exported.attributes or {}) == {
        "db.system": "postgresql",
        "logfire.msg": "database connection",
        "logfire.msg_template": "database connection",
    }


@pytest.mark.parametrize(
    "attributes",
    [
        pytest.param({"server.address": "oauth2.googleapis.com"}, id="server-address"),
        pytest.param({"net.peer.name": "oauth2.googleapis.com"}, id="net-peer-name"),
        pytest.param(
            {
                "http.url": "https://user:secret@oauth2.googleapis.com:443"
                "/token-secret?code=secret#secret"
            },
            id="http-url",
        ),
        pytest.param(
            {"url.full": "https://user:secret@OAuth2.googleapis.com/secret?q=secret"},
            id="url-full",
        ),
    ],
)
def test_outgoing_http_span_exports_only_the_host(attributes: dict[str, str]) -> None:
    exported = export_span("GET", {"http.method": "GET", **attributes}, SpanKind.CLIENT)
    assert exported.name == "GET oauth2.googleapis.com"
    assert (exported.attributes or {}) == {
        "http.method": "GET",
        "server.address": "oauth2.googleapis.com",
        "logfire.msg": "GET oauth2.googleapis.com",
        "logfire.msg_template": "GET oauth2.googleapis.com",
    }
    assert "secret" not in exported.to_json()


@pytest.mark.parametrize(
    "attributes",
    [
        pytest.param({}, id="no-host"),
        pytest.param({"http.url": "/relative/secret"}, id="relative-url"),
        pytest.param({"http.url": "http://[::1/secret"}, id="malformed-url"),
    ],
)
def test_outgoing_http_span_without_host_keeps_generic_name(
    attributes: dict[str, str],
) -> None:
    exported = export_span(
        "POST", {"http.method": "POST", **attributes}, SpanKind.CLIENT
    )
    assert exported.name == "HTTP POST"
    assert "server.address" not in (exported.attributes or {})
    assert "secret" not in exported.to_json()


def test_new_semantic_convention_keys_select_the_span_kind() -> None:
    client = export_span(
        "GET",
        {"http.request.method": "GET", "server.address": "login.example"},
        SpanKind.CLIENT,
    )
    assert client.name == "GET login.example"
    query = export_span(
        "SELECT luml",
        {"db.system.name": "postgresql", "db.query.text": "SELECT 1 FROM users"},
    )
    assert query.name == "SELECT users"
    assert (query.attributes or {})["db.query.text"] == "SELECT ? FROM users"


@pytest.mark.parametrize(
    ("raw_name", "name"),
    [
        ("BackgroundTask send_email", "BackgroundTask send_email"),
        ("BackgroundTask send secret", "application operation"),
        ("secret operation", "application operation"),
    ],
)
def test_background_task_spans_keep_their_function_name(
    raw_name: str, name: str
) -> None:
    assert export_span(raw_name, {}).name == name


def test_server_span_keeps_only_fastapi_timing_attributes() -> None:
    timings = {
        f"fastapi.{stage}.{edge}_timestamp": "2026-01-01T00:00:00.000000Z"
        for stage in ("arguments", "endpoint_function")
        for edge in ("start", "end")
    }
    exported = export_span(
        "GET /items",
        {
            "http.method": "GET",
            "http.route": "/items",
            "fastapi.arguments.values": "secret",
            "fastapi.arguments.errors": "secret",
            **timings,
        },
    )
    attributes = exported.attributes or {}
    assert {k: v for k, v in attributes.items() if k.startswith("fastapi.")} == timings
    assert "secret" not in exported.to_json()


@pytest.mark.parametrize(
    ("statement", "expected"),
    [
        ("SELECT 0x1F, 0b101, 0o17, 1_000 FROM t", "SELECT ?, ?, ?, ? FROM t"),
        ("SELECT x0x1F FROM t", "SELECT x0x1F FROM t"),
    ],
)
def test_prefixed_and_grouped_numbers_are_obfuscated(
    statement: str, expected: str
) -> None:
    assert (export_query(statement).attributes or {})["db.statement"] == expected


@pytest.mark.parametrize(
    ("statement", "name"),
    [
        (
            "SELECT EXTRACT(year FROM users.created_at) FROM users",
            "SELECT users",
        ),
        (
            "SELECT substring(users.name FROM $1 FOR $2) FROM users",
            "SELECT users",
        ),
    ],
)
def test_from_inside_function_arguments_is_not_a_table(
    statement: str, name: str
) -> None:
    assert export_query(statement).name == name


def finished_spans_by_trace(
    exporter: InMemorySpanExporter,
) -> dict[int, list[ReadableSpan]]:
    traces: dict[int, list[ReadableSpan]] = {}
    for span in exporter.get_finished_spans():
        assert span.context is not None
        traces.setdefault(span.context.trace_id, []).append(span)
    return traces


def test_log_messages_export_only_code_constants(
    captured_telemetry: InMemorySpanExporter,
) -> None:
    engine = create_engine("sqlite://")
    configure_observability(FastAPI(), engine, enabled_settings())
    logging.getLogger("luml.test").warning(
        "Organization %s renamed to %s", "secret-corp", "Bob Secret"
    )
    logging.getLogger("luml.test").warning("Authentication rate limiter is unavailable")
    logging.getLogger("thirdparty.pool").warning("Connection to secret-host dropped")
    messages = {
        str((span.attributes or {})["logfire.logger_name"]): (
            (span.attributes or {})["logfire.msg"],
            (span.attributes or {})["logfire.msg_template"],
        )
        for span in captured_telemetry.get_finished_spans()
    }
    assert messages == {
        "luml.test": (
            "Authentication rate limiter is unavailable",
            "Authentication rate limiter is unavailable",
        ),
        "thirdparty.pool": ("log from thirdparty.pool", "log from thirdparty.pool"),
    }
    luml_logs = [
        (span.attributes or {})["logfire.msg"]
        for span in captured_telemetry.get_finished_spans()
        if (span.attributes or {})["logfire.logger_name"] == "luml.test"
    ]
    assert luml_logs == [
        "Organization %s renamed to %s",
        "Authentication rate limiter is unavailable",
    ]
    assert "secret" not in json.dumps(
        [json.loads(span.to_json()) for span in captured_telemetry.get_finished_spans()]
    )
    engine.dispose()


def test_stack_locations_with_sensitive_words_are_exported_intact(
    captured_telemetry: InMemorySpanExporter,
) -> None:
    engine = create_engine("sqlite://")
    configure_observability(FastAPI(), engine, enabled_settings())
    namespace: dict[str, object] = {}
    exec(  # noqa: S102
        compile(
            "def refresh_token():\n    raise ValueError('secret')\n",
            "/app/luml/handlers/session_token.py",
            "exec",
        ),
        namespace,
    )
    refresh_token = namespace["refresh_token"]
    assert callable(refresh_token)
    try:
        refresh_token()
    except ValueError:
        logging.getLogger("luml.auth").exception(
            "Authentication rate limiter is unavailable"
        )
    (span,) = captured_telemetry.get_finished_spans()
    assert (span.attributes or {})["logfire.msg_template"] == (
        "Authentication rate limiter is unavailable"
    )
    stacktrace = str((span.events[0].attributes or {})["exception.stacktrace"])
    assert (
        '  File "/app/luml/handlers/session_token.py", line 2, in refresh_token'
        in stacktrace.splitlines()
    )
    assert stacktrace.endswith("\nValueError")
    assert "secret'" not in stacktrace
    engine.dispose()


def test_chained_integrity_error_exports_only_types_and_locations(
    captured_telemetry: InMemorySpanExporter,
) -> None:
    app = FastAPI()
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE people (name TEXT UNIQUE)"))
    configure_observability(app, engine, enabled_settings())

    @app.post("/people")
    def create_person() -> None:
        with engine.begin() as connection:
            for _ in range(2):
                connection.execute(
                    text("INSERT INTO people (name) VALUES (:name)"),
                    {"name": "Bob Secret"},
                )

    client = TestClient(app, raise_server_exceptions=False)
    assert client.post("/people").status_code == 500
    spans = captured_telemetry.get_finished_spans()
    assert "Secret" not in json.dumps([json.loads(span.to_json()) for span in spans])
    (server,) = [s for s in spans if s.name == "POST /people"]
    assert server.status.status_code == StatusCode.ERROR
    stacktrace = str((server.events[0].attributes or {})["exception.stacktrace"])
    lines = stacktrace.splitlines()
    assert "sqlite3.IntegrityError" in lines
    assert "sqlalchemy.exc.IntegrityError" in lines
    assert (
        "The above exception was the direct cause of the following exception:" in lines
    )
    assert all(
        line.startswith(("  File ", "Traceback", "The above", "During"))
        or line in ("sqlite3.IntegrityError", "sqlalchemy.exc.IntegrityError")
        for line in lines
    )
    engine.dispose()


def test_traced_is_a_noop_before_configuration() -> None:
    with traced("email send") as span:
        assert not span.is_recording()


def test_traced_spans_keep_their_name_and_record_sanitized_errors(
    captured_telemetry: InMemorySpanExporter,
) -> None:
    engine = create_engine("sqlite://")
    configure_observability(FastAPI(), engine, enabled_settings())
    with traced("email send") as span:
        span.set_attribute("recipient", "secret@example.com")
    with pytest.raises(RuntimeError), traced("email render"):
        raise RuntimeError("secret template")
    sent, rendered = captured_telemetry.get_finished_spans()
    assert sent.name == "email send"
    assert (sent.attributes or {}) == {
        "logfire.msg": "email send",
        "logfire.msg_template": "email send",
    }
    assert rendered.name == "email render"
    assert rendered.status.status_code == StatusCode.ERROR
    (event,) = rendered.events
    assert (event.attributes or {})["exception.type"] == "RuntimeError"
    assert str((event.attributes or {})["exception.stacktrace"]).endswith(
        "\nRuntimeError"
    )
    assert "secret" not in sent.to_json() + rendered.to_json()
    engine.dispose()


@pytest.fixture
def header_recording_server() -> Generator[tuple[str, list[dict[str, str]]]]:
    received: list[dict[str, str]] = []

    class RequestHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            received.append({k.lower(): v for k, v in self.headers.items()})
            self.send_response(200)
            self.end_headers()

        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            pass

    server = HTTPServer(("127.0.0.1", 0), RequestHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}", received
    server.shutdown()
    server.server_close()
    thread.join()


def test_outgoing_requests_carry_no_trace_headers(
    captured_telemetry: InMemorySpanExporter,
    header_recording_server: tuple[str, list[dict[str, str]]],
) -> None:
    url, received = header_recording_server
    engine = create_engine("sqlite://")
    configure_observability(FastAPI(), engine, enabled_settings())
    with traced("token exchange"), httpx2.Client() as client:
        assert client.get(url).status_code == 200
    assert len(received) == 1
    assert not {"traceparent", "tracestate", "baggage"} & received[0].keys()
    assert any(
        s.name == "GET 127.0.0.1" for s in captured_telemetry.get_finished_spans()
    )
    engine.dispose()


def test_tail_sampling_keeps_errors_slow_traces_and_warnings(
    captured_telemetry: InMemorySpanExporter,
) -> None:
    app = FastAPI()
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    configure_observability(
        app,
        engine,
        enabled_settings(LOGFIRE_SAMPLE_RATE=0.0, LOGFIRE_SLOW_TRACE_SECONDS=0.2),
    )

    def query() -> None:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))

    @app.get("/fast")
    def fast() -> None:
        query()

    @app.get("/missing")
    def missing() -> None:
        raise HTTPException(status_code=401)

    @app.get("/error")
    def error() -> None:
        query()
        raise RuntimeError("failure")

    @app.get("/slow")
    def slow() -> None:
        query()
        time.sleep(0.3)

    @app.get("/warning")
    def warning() -> None:
        query()
        logging.getLogger("luml.test").warning("Polling fell behind")

    client = TestClient(app, raise_server_exceptions=False)
    for _ in range(20):
        assert client.get("/fast").status_code == 200
        assert client.get("/missing").status_code == 401
    assert captured_telemetry.get_finished_spans() == ()

    paths = ("/error", "/slow", "/warning")
    for path in paths:
        client.get(path)
    traces = [
        {span.name for span in spans}
        for spans in finished_spans_by_trace(captured_telemetry).values()
    ]
    assert len(traces) == len(paths)
    for path, names in zip(paths, traces, strict=True):
        assert {f"GET {path}", "SELECT"} <= names
    assert "application log" in traces[2]
    engine.dispose()


def test_full_sample_rate_exports_every_trace(
    captured_telemetry: InMemorySpanExporter,
) -> None:
    app = FastAPI()
    engine = create_engine("sqlite://")
    configure_observability(app, engine, enabled_settings(LOGFIRE_SAMPLE_RATE=1.0))

    @app.get("/fast")
    def fast() -> None:
        pass

    client = TestClient(app)
    for _ in range(5):
        assert client.get("/fast").status_code == 200
    assert len(finished_spans_by_trace(captured_telemetry)) == 5
    engine.dispose()


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("LOGFIRE_SAMPLE_RATE", -0.1),
        ("LOGFIRE_SAMPLE_RATE", 1.5),
        ("LOGFIRE_SLOW_TRACE_SECONDS", 0.0),
        ("LOGFIRE_MAX_RECORDS_PER_MINUTE", 0),
    ],
)
def test_invalid_sampling_settings_are_rejected(name: str, value: float) -> None:
    with pytest.raises(ValidationError):
        config.model_validate({**config.model_dump(), name: value})


def only_name_attributes(span: ReadableSpan) -> bool:
    return dict(span.attributes or {}) == {
        "logfire.msg": span.name,
        "logfire.msg_template": span.name,
    }


def child_of(exporter: InMemorySpanExporter, parent_name: str) -> list[ReadableSpan]:
    spans = exporter.get_finished_spans()
    (parent,) = [span for span in spans if span.name == parent_name]
    assert parent.context is not None
    return [
        span
        for span in spans
        if span.parent is not None
        and span.parent.span_id == parent.context.span_id
        and span.context is not None
        and span.context.trace_id == parent.context.trace_id
    ]


@pytest.fixture
def configured_tracing(
    captured_telemetry: InMemorySpanExporter,
) -> Generator[InMemorySpanExporter]:
    engine = create_engine("sqlite://")
    configure_observability(FastAPI(), engine, enabled_settings())
    yield captured_telemetry
    engine.dispose()


def rate_limiter(consume: AsyncMock) -> AuthRateLimiter:
    return AuthRateLimiter(Mock(register_script=Mock(return_value=consume)))


async def test_rate_limit_is_one_child_span_per_consume(
    configured_tracing: InMemorySpanExporter,
) -> None:
    consume = AsyncMock(return_value=[1, 60])
    with traced("parent"):
        assert await rate_limiter(consume).consume({"a": 5, "b": 5}) == 0
    assert consume.await_count == 2
    (span,) = child_of(configured_tracing, "parent")
    assert span.name == "auth rate limit"
    assert only_name_attributes(span)


async def test_rate_limit_errors_propagate_and_mark_the_span(
    configured_tracing: InMemorySpanExporter,
) -> None:
    failure = RedisError("secret redis detail")
    limiter = rate_limiter(AsyncMock(side_effect=failure))
    with pytest.raises(RedisError) as raised:
        await limiter.consume({"a": 5})
    assert raised.value is failure
    (span,) = configured_tracing.get_finished_spans()
    assert span.name == "auth rate limit"
    assert span.status.status_code == StatusCode.ERROR
    (event,) = span.events
    attributes = event.attributes or {}
    assert attributes["exception.type"] == "redis.exceptions.RedisError"
    assert "exception.message" not in attributes
    assert str(attributes["exception.stacktrace"]).endswith(
        "\nredis.exceptions.RedisError"
    )
    assert "secret" not in span.to_json()


async def test_email_send_span_covers_the_threaded_send(
    configured_tracing: InMemorySpanExporter, monkeypatch: pytest.MonkeyPatch
) -> None:
    handler = EmailHandler(sender_email="sender@example.com")
    send = Mock(side_effect=lambda _: time.sleep(0.05))
    monkeypatch.setattr(handler, "_email_client", Mock(send=send))
    with traced("parent"):
        await handler.send_organization_invite_email(
            "person@example.com", "Sender", "Secret Org", "https://app.example"
        )
    send.assert_called_once()
    (span,) = child_of(configured_tracing, "parent")
    assert span.name == "email send"
    assert only_name_attributes(span)
    assert span.start_time is not None
    assert span.end_time is not None
    assert span.end_time - span.start_time >= 40_000_000


def test_password_hashing_spans(configured_tracing: InMemorySpanExporter) -> None:
    with traced("parent"):
        hashed = AuthHandler._get_password_hash("secret-password")
        assert AuthHandler._verify_password("secret-password", hashed)
        assert not AuthHandler._verify_password("wrong", hashed)
    children = child_of(configured_tracing, "parent")
    assert [span.name for span in children] == [
        "password hash",
        "password verify",
        "password verify",
    ]
    assert all(only_name_attributes(span) for span in children)
    assert all(span.status.status_code == StatusCode.UNSET for span in children)
    assert all(not span.events for span in children)


async def test_to_thread_work_stays_in_the_parent_trace(
    configured_tracing: InMemorySpanExporter,
) -> None:
    def work() -> None:
        with traced("thread work"):
            pass

    with traced("parent"):
        await asyncio.to_thread(work)
    assert [span.name for span in child_of(configured_tracing, "parent")] == [
        "thread work"
    ]


def test_unrouted_server_request_exports_no_host(
    captured_telemetry: InMemorySpanExporter,
) -> None:
    app = FastAPI()
    engine = create_engine("sqlite://")
    configure_observability(app, engine, enabled_settings())

    @app.get("/items")
    def items() -> None:
        pass

    client = TestClient(app, base_url="http://10.0.0.7:8000")
    assert client.get("/nope/x").status_code == 404
    (span,) = captured_telemetry.get_finished_spans()
    assert span.kind == SpanKind.SERVER
    assert span.name == "HTTP GET"
    attributes = dict(span.attributes or {})
    assert attributes["http.status_code"] == 404
    assert "server.address" not in attributes
    serialized = span.to_json()
    for address in ("10.0.0.7", "testserver", "testclient", "127.0.0.1"):
        assert address not in serialized
    engine.dispose()


def test_server_span_with_host_attributes_is_not_treated_as_outgoing() -> None:
    exported = export_span(
        "GET",
        {"http.method": "GET", "http.host": "10.0.0.7", "net.peer.name": "10.0.0.7"},
        SpanKind.SERVER,
    )
    assert exported.name == "HTTP GET"
    assert "10.0.0.7" not in exported.to_json()


def test_exception_group_keeps_frames_and_types_only() -> None:
    def fail(user: str) -> None:
        error = ValueError(f"cannot invite {user}")
        error.add_note(f"note about {user}")
        raise error

    errors: list[Exception] = []
    for user in ("Bob Secret", "Ann Secret"):
        try:
            fail(user)
        except ValueError as error:
            errors.append(error)
    errors.append(ExceptionGroup("nested Secret", [KeyError("Secret key")]))
    try:
        try:
            raise KeyError("Secret cause")
        except KeyError as cause:
            raise RuntimeError("Secret chained") from cause
    except RuntimeError as chained:
        errors.append(chained)
    errors.extend(TypeError(f"Secret {number}") for number in range(20))
    try:
        try:
            raise ExceptionGroup("group Secret", errors)
        except ExceptionGroup as group:
            raise LookupError("Secret outer") from group
    except LookupError as outer:
        stacktrace = "".join(traceback.format_exception(outer))
    assert "and 9 more exceptions" in stacktrace

    target = InMemorySpanExporter()
    SanitizedSpanExporter(target, Resource({}), RECORD_LIMIT).export(
        [
            ReadableSpan(
                name="span",
                events=[
                    Event(
                        "exception",
                        {
                            "exception.type": "ExceptionGroup",
                            "exception.stacktrace": stacktrace,
                        },
                    )
                ],
                start_time=1,
                end_time=2,
            )
        ]
    )
    event = target.get_finished_spans()[0].events[0].attributes or {}
    reduced = str(event["exception.stacktrace"])
    assert "Secret" not in reduced
    assert "note" not in reduced
    lines = reduced.splitlines()
    assert lines[0] == "  + Exception Group Traceback (most recent call last):"
    assert "  | ExceptionGroup" in lines
    assert lines.count("    | ValueError") == 2
    assert "    | ExceptionGroup" in lines
    assert "      | KeyError" in lines
    assert (
        "    | The above exception was the direct cause of the following exception:"
        in lines
    )
    assert "    | RuntimeError" in lines
    assert "    +---------------- ... ----------------" in lines
    assert lines.count("    | TypeError") == 11
    assert "The above exception was the direct cause of the following exception:" in (
        lines
    )
    assert lines[-1] == "LookupError"
    assert lines[-3] == "Traceback (most recent call last):"
    assert (
        sum("in fail" in line and line.startswith("    |   File ") for line in lines)
        == 2
    )
    assert all(
        line.lstrip(" |+").startswith(("File ", "Traceback", "Exception Group", "-"))
        or line.lstrip(" |")
        in (
            "ExceptionGroup",
            "ValueError",
            "KeyError",
            "RuntimeError",
            "TypeError",
            "LookupError",
            "The above exception was the direct cause of the following exception:",
        )
        for line in lines
    )


@pytest.mark.parametrize(
    "message",
    [
        "x\n+----\nsecretname: y",
        "x\n+---------------- 1 ----------------\nsecretname: y",
        "x\n| secretname: y",
        "x\n  | secretname: y",
    ],
)
def test_plain_exception_message_cannot_fake_group_structure(message: str) -> None:
    try:
        raise ValueError(message)
    except ValueError as error:
        stacktrace = "".join(traceback.format_exception(error))
    reduced = reduce_stacktrace(stacktrace)
    assert "secretname" not in reduced
    assert reduced.splitlines()[-1] == "ValueError"


def multiline_source(a: int, b: int) -> int:
    return (a
            + b)  # fmt: skip


def test_plain_source_continuation_keeps_type_and_later_frames() -> None:
    try:
        multiline_source(1, cast(int, "x"))
    except TypeError as error:
        stacktrace = "".join(traceback.format_exception(error))
    assert "\n            + b)" in stacktrace
    lines = reduce_stacktrace(stacktrace).splitlines()
    assert lines[-1] == "TypeError"
    assert lines[-2].endswith(", in multiline_source")
    assert lines[-3].endswith(
        ", in test_plain_source_continuation_keeps_type_and_later_frames"
    )


def budget_exporter(
    limit: int, now: list[float]
) -> tuple[SanitizedSpanExporter, InMemorySpanExporter]:
    target = InMemorySpanExporter()
    return SanitizedSpanExporter(target, Resource({}), limit, lambda: now[0]), target


def plain_spans(count: int) -> list[ReadableSpan]:
    return [ReadableSpan(name="span", start_time=1, end_time=2) for _ in range(count)]


def test_record_budget_caps_each_minute_across_exports() -> None:
    now = [100.0]
    exporter, target = budget_exporter(5, now)
    assert exporter.export(plain_spans(3)) == SpanExportResult.SUCCESS
    assert exporter.export(plain_spans(3)) == SpanExportResult.SUCCESS
    now[0] = 159.0
    assert exporter.export(plain_spans(2)) == SpanExportResult.SUCCESS
    assert len(target.get_finished_spans()) == 5
    now[0] = 160.0
    assert exporter.export(plain_spans(7)) == SpanExportResult.SUCCESS
    assert len(target.get_finished_spans()) == 10


def test_fully_dropped_batch_does_not_reach_the_exporter() -> None:
    now = [0.0]
    exporter, _ = budget_exporter(1, now)
    with patch.object(exporter.exporter, "export") as export:
        export.return_value = SpanExportResult.SUCCESS
        exporter.export(plain_spans(1))
        assert exporter.export(plain_spans(4)) == SpanExportResult.SUCCESS
    export.assert_called_once()
