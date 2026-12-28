import logging
import os
import re
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from urllib.parse import urlsplit

import logfire
from fastapi import FastAPI
from logfire.sampling import SamplingOptions, TailSamplingSpanInfo
from opentelemetry import propagate
from opentelemetry.context import Context
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.propagators.textmap import (
    CarrierT,
    Getter,
    Setter,
    TextMapPropagator,
    default_getter,
    default_setter,
)
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import Event, ReadableSpan
from opentelemetry.sdk.trace.export import (
    BatchSpanProcessor,
    SpanExporter,
    SpanExportResult,
)
from opentelemetry.sdk.util.instrumentation import InstrumentationScope
from opentelemetry.trace import NoOpTracer, Span, SpanKind, Status, Tracer
from opentelemetry.util.types import AttributeValue
from sqlalchemy import Engine
from sqlalchemy.ext.asyncio import AsyncEngine

from luml.handlers.platform_admin import PLATFORM_ADMIN_LOGGER
from luml.settings import Settings

TRACER_SCOPE = "luml"

STACK_LOCATION_LINE = re.compile(r'^\s*File ".*", line \d+, in .+$')
TRACEBACK_HEADER = "Traceback (most recent call last):"
GROUP_TRACEBACK_HEADER = "Exception Group Traceback (most recent call last):"
GROUP_TRACEBACK_START = re.compile(
    r" *\+ Exception Group Traceback \(most recent call last\):"
)
# Exception groups prefix every line with an indented "| " or "+ " gutter and
# separate their members with rails such as "+-+---------------- 1 ----".
# Both are honoured only inside a group, so message text cannot fake them.
TRACEBACK_GUTTER = re.compile(r" *[|+](?: |$)")
EXCEPTION_GROUP_RAIL = re.compile(r" *\+[-+]*-+(?P<label> (?:\d+|\.\.\.) -+)?")
CHAINED_EXCEPTION_SEPARATORS = frozenset(
    {
        "The above exception was the direct cause of the following exception:",
        "During handling of the above exception, another exception occurred:",
    }
)
EXCEPTION_TYPE_NAME = re.compile(r"[^\W\d][\w.]*")
BACKGROUND_TASK_SPAN_NAME = re.compile(r"BackgroundTask [^\W\d]\w*")

MAX_STATEMENT_LENGTH = 2000
STATEMENT_ATTRIBUTE_NAMES = ("db.statement", "db.query.text")
HOST_ATTRIBUTE_NAMES = ("server.address", "net.peer.name", "http.host")
URL_ATTRIBUTE_NAMES = ("url.full", "http.url")

# Tokens are matched left to right, so digits inside identifiers, quoted text,
# placeholders and comments are consumed whole and never seen as numbers.
# Unterminated strings run to the end so a truncated literal is still hidden.
SQL_TOKEN = re.compile(
    r"(?P<comment>/\*.*?(?:\*/|\Z)|--[^\n]*)"
    r'|(?P<identifier>"(?:[^"]|"")*")'
    r"|(?P<literal>[eE]'(?:[^'\\]|''|\\.)*(?:'|\Z)"
    r"|'(?:[^']|'')*(?:'|\Z)"
    r"|\$(?P<tag>(?:[^\W\d]\w*)?)\$.*?(?:\$(?P=tag)\$|\Z))"
    r"|(?P<placeholder>\$\d+)"
    r"|(?P<word>[^\W\d][\w$]*)"
    r"|(?P<number>0[xXoObB][\da-fA-F_]+"
    r"|(?:\d[\d_]*(?:\.[\d_]*)?|\.\d[\d_]*)(?:[eE][+-]?\d+)?)",
    re.DOTALL,
)
SQL_OPERATION = re.compile(r"\s*([^\W\d]\w*)")
# These functions take a FROM inside their parentheses, which is not a table.
SQL_FROM_FUNCTION = re.compile(
    r"\b(?:EXTRACT|SUBSTRING|TRIM|OVERLAY)\s*\([^()]*\)", re.IGNORECASE
)
SQL_TABLE = re.compile(
    r'\b(?:FROM|INTO|UPDATE)\s+("?[^\W\d][\w$]*"?(?:\."?[^\W\d][\w$]*"?)?)',
    re.IGNORECASE,
)

_tracer: Tracer = NoOpTracer()


def traced(name: str) -> AbstractContextManager[Span]:
    return _tracer.start_as_current_span(name)


def _obfuscate_sql_token(match: re.Match[str]) -> str:
    if match.lastgroup == "comment":
        return " "
    if match.lastgroup in ("literal", "number"):
        return "?"
    return match.group()


def obfuscate_sql(statement: str) -> str:
    obfuscated = " ".join(SQL_TOKEN.sub(_obfuscate_sql_token, statement).split())
    if len(obfuscated) > MAX_STATEMENT_LENGTH:
        return f"{obfuscated[: MAX_STATEMENT_LENGTH - 1]}…"
    return obfuscated


def database_span(
    span_name: str, source: Mapping[str, AttributeValue]
) -> tuple[str, dict[str, str]]:
    if span_name == "connect":
        return "database connection", {}
    statements = {
        key: obfuscate_sql(str(source[key]))
        for key in STATEMENT_ATTRIBUTE_NAMES
        if source.get(key)
    }
    statement = next(iter(statements.values()), "")
    operation = SQL_OPERATION.match(statement)
    if operation is None:
        return "database query", statements
    name = operation.group(1).upper()
    table = SQL_TABLE.search(SQL_FROM_FUNCTION.sub("", statement))
    if table is not None:
        name = f"{name} {table.group(1).replace('"', '')}"
    return name, statements


def outgoing_host(source: Mapping[str, AttributeValue]) -> str | None:
    try:
        for key in HOST_ATTRIBUTE_NAMES:
            if host := source.get(key):
                return urlsplit(f"//{host}").hostname
        for key in URL_ATTRIBUTE_NAMES:
            if url := source.get(key):
                return urlsplit(str(url)).hostname
    except ValueError:
        return None
    return None


def log_message(logger_name: str, source: Mapping[str, AttributeValue]) -> str:
    # Library loggers often pre-format values into the template; ours never do.
    if logger_name != "luml" and not logger_name.startswith("luml."):
        return f"log from {logger_name}"
    return str(source.get("logfire.msg_template") or "application log")


def _reduce_traceback_line(
    content: str, in_frames: bool, in_group: bool
) -> tuple[str | None, bool]:
    if content == TRACEBACK_HEADER or (in_group and content == GROUP_TRACEBACK_HEADER):
        return content, True
    if not in_frames:
        return (content if content in CHAINED_EXCEPTION_SEPARATORS else None), False
    if STACK_LOCATION_LINE.match(content):
        return content, True
    if content and not content[0].isspace():
        type_name = content.split(":", 1)[0]
        return (type_name if EXCEPTION_TYPE_NAME.fullmatch(type_name) else None), False
    return None, True


def reduce_stacktrace(stacktrace: str) -> str:
    kept: list[str] = []
    in_frames = in_group = False
    for line in stacktrace.splitlines():
        if GROUP_TRACEBACK_START.fullmatch(line):
            in_group = True
        elif line == TRACEBACK_HEADER:
            in_group = False
        rail = EXCEPTION_GROUP_RAIL.fullmatch(line) if in_group else None
        if rail is not None:
            kept.append(line)
            # A labelled rail opens a member; the bare closing rail ends one.
            in_frames = rail.group("label") is not None
            continue
        gutter_match = TRACEBACK_GUTTER.match(line) if in_group else None
        gutter = gutter_match.group() if gutter_match else ""
        reduced, in_frames = _reduce_traceback_line(
            line[len(gutter) :], in_frames, in_group
        )
        if reduced is not None:
            kept.append(f"{gutter}{reduced}")
    return "\n".join(kept)


def sanitized_exception_event(event: Event) -> Event:
    source = event.attributes or {}
    attributes: dict[str, AttributeValue] = {"exception.type": source["exception.type"]}
    stacktrace = source.get("exception.stacktrace")
    if isinstance(stacktrace, str) and (reduced := reduce_stacktrace(stacktrace)):
        attributes["exception.stacktrace"] = reduced
    return Event(name="exception", attributes=attributes, timestamp=event.timestamp)


def tail_sampler(
    sample_rate: float, slow_trace_seconds: float
) -> Callable[[TailSamplingSpanInfo], float]:
    def tail_sample_rate(info: TailSamplingSpanInfo) -> float:
        attributes = info.span.attributes or {}
        is_log = (
            "logfire.logger_name" in attributes
            or attributes.get("logfire.span_type") == "log"
        )
        if (
            info.level >= "error"
            or info.duration > slow_trace_seconds
            or (is_log and info.level >= "warn")
        ):
            return 1.0
        return sample_rate

    return tail_sample_rate


class ExtractOnlyPropagator(TextMapPropagator):
    def __init__(self, wrapped: TextMapPropagator) -> None:
        self.wrapped = wrapped

    def extract(
        self,
        carrier: CarrierT,
        context: Context | None = None,
        getter: Getter[CarrierT] = default_getter,
    ) -> Context:
        return self.wrapped.extract(carrier, context, getter)

    def inject(
        self,
        carrier: CarrierT,
        context: Context | None = None,
        setter: Setter[CarrierT] = default_setter,
    ) -> None:
        return None

    @property
    def fields(self) -> set[str]:
        return set()


class SanitizedSpanExporter(SpanExporter):
    ATTRIBUTE_NAMES = frozenset(
        {
            "http.method",
            "http.request.method",
            "http.status_code",
            "http.response.status_code",
            "http.route",
            "db.system",
            "db.system.name",
            "code.filepath",
            "code.lineno",
            "code.function",
            "logfire.logger_name",
            "logfire.level_num",
            "logfire.span_type",
            "fastapi.arguments.start_timestamp",
            "fastapi.arguments.end_timestamp",
            "fastapi.endpoint_function.start_timestamp",
            "fastapi.endpoint_function.end_timestamp",
        }
    )

    def __init__(
        self,
        exporter: SpanExporter,
        resource: Resource,
        max_records_per_minute: int,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.exporter = exporter
        self.resource = resource
        self.max_records_per_minute = max_records_per_minute
        self.clock = clock
        self._window_start = clock()
        self._window_count = 0
        self._window_lock = threading.Lock()

    def _within_budget(self, spans: Sequence[ReadableSpan]) -> Sequence[ReadableSpan]:
        with self._window_lock:
            now = self.clock()
            if now - self._window_start >= 60:
                self._window_start = now
                self._window_count = 0
            allowed = max(self.max_records_per_minute - self._window_count, 0)
            self._window_count += min(len(spans), allowed)
            return spans[:allowed]

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        # Dropped silently: a log about dropping would itself become a record.
        spans = self._within_budget(spans)
        if not spans:
            return SpanExportResult.SUCCESS
        sanitized = []
        for span in spans:
            name, message, attributes = self._describe(span)
            attributes["logfire.msg"] = message
            attributes["logfire.msg_template"] = message
            events = [
                sanitized_exception_event(event)
                for event in span.events
                if event.attributes and "exception.type" in event.attributes
            ]
            sanitized.append(
                ReadableSpan(
                    name=name,
                    context=span.context,
                    parent=span.parent,
                    resource=self.resource,
                    attributes=attributes,
                    events=events,
                    kind=span.kind,
                    status=Status(span.status.status_code),
                    start_time=span.start_time,
                    end_time=span.end_time,
                    instrumentation_scope=InstrumentationScope("luml.observability"),
                )
            )
        return self.exporter.export(sanitized)

    def _describe(
        self, span: ReadableSpan
    ) -> tuple[str, str, dict[str, AttributeValue]]:
        source = span.attributes or {}
        attributes = {
            key: value for key, value in source.items() if key in self.ATTRIBUTE_NAMES
        }
        scope = span.instrumentation_scope
        if scope is not None and scope.name == TRACER_SCOPE:
            return span.name, span.name, {}
        if "logfire.logger_name" in attributes:
            attributes = {
                key: value
                for key, value in attributes.items()
                if not key.startswith(("http.", "db."))
            }
            message = log_message(str(attributes["logfire.logger_name"]), source)
            return "application log", message, attributes
        method = attributes.get("http.method", attributes.get("http.request.method"))
        if "http.route" in attributes:
            name = f"{method or 'HTTP'} {attributes['http.route']}"
        elif method is not None:
            # On server spans the host attributes describe our own socket.
            host = outgoing_host(source) if span.kind == SpanKind.CLIENT else None
            if host is None:
                name = f"HTTP {method}"
            else:
                name = f"{method} {host}"
                attributes["server.address"] = host
        elif "db.system" in attributes or "db.system.name" in attributes:
            name, statements = database_span(span.name, source)
            attributes.update(statements)
        elif BACKGROUND_TASK_SPAN_NAME.fullmatch(span.name):
            name = span.name
        else:
            name = "application operation"
        return name, name, attributes

    def shutdown(self) -> None:
        self.exporter.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return self.exporter.force_flush(timeout_millis)


class ExportProblemHandler(logging.StreamHandler):
    def emit(self, record: logging.LogRecord) -> None:
        if record.levelno >= logging.WARNING:
            super().emit(record)

    def handleError(self, record: logging.LogRecord) -> None:  # noqa: N802
        pass

    def format(self, record: logging.LogRecord) -> str:
        args = record.args if isinstance(record.args, tuple) else ()
        status = next(
            (arg for arg in args if type(arg) is int and 100 <= arg <= 599), None
        )
        error = (record.exc_info[1] if record.exc_info else None) or next(
            (arg for arg in args if isinstance(arg, BaseException)), None
        )
        line = f"{record.levelname} {record.name}: telemetry export problem"
        if status is not None:
            return f"{line}, HTTP {status}"
        if error is not None:
            return f"{line}, {type(error).__name__}"
        return line


def configure_observability(
    app: FastAPI, engine: AsyncEngine | Engine, settings: Settings
) -> None:
    global _tracer
    token = (
        settings.LOGFIRE_TOKEN.get_secret_value().strip()
        if settings.LOGFIRE_TOKEN
        else ""
    )
    if not token:
        return

    resource = Resource(
        {
            "service.name": "luml-backend",
            "service.version": settings.LOGFIRE_SERVICE_VERSION,
            "deployment.environment.name": settings.LOGFIRE_ENVIRONMENT,
        }
    )
    exporter = OTLPSpanExporter(
        endpoint=f"{settings.LOGFIRE_BASE_URL}/v1/traces",
        headers={"Authorization": token},
    )
    os.environ.update(
        OTEL_TRACES_EXPORTER="none",
        OTEL_LOGS_EXPORTER="none",
        OTEL_METRICS_EXPORTER="none",
    )
    # Our exporter is the only path out and allowlists everything, so logfire's
    # pattern scrubber would only blank harmless text before it gets there.
    instance = logfire.configure(
        local=True,
        send_to_logfire=False,
        console=False,
        metrics=False,
        inspect_arguments=False,
        add_baggage_to_attributes=False,
        distributed_tracing=False,
        scrubbing=False,
        sampling=SamplingOptions(
            tail=tail_sampler(
                settings.LOGFIRE_SAMPLE_RATE, settings.LOGFIRE_SLOW_TRACE_SECONDS
            )
        ),
        service_name="luml-backend",
        service_version=settings.LOGFIRE_SERVICE_VERSION,
        environment=settings.LOGFIRE_ENVIRONMENT,
        additional_span_processors=[
            BatchSpanProcessor(
                SanitizedSpanExporter(
                    exporter, resource, settings.LOGFIRE_MAX_RECORDS_PER_MINUTE
                )
            )
        ],
    )
    # Outgoing calls only reach third parties, which must not get our trace ids.
    propagate.set_global_textmap(ExtractOnlyPropagator(propagate.get_global_textmap()))
    _tracer = instance.config.get_tracer_provider().get_tracer(TRACER_SCOPE)
    instance.instrument_fastapi(
        app,
        capture_headers=False,
        excluded_urls=r"/health(?:/|\?|$)",
        request_attributes_mapper=lambda _request, _attributes: None,
    )
    instance.instrument_sqlalchemy(engine=engine)
    instance.instrument_httpx()
    handler = logfire.LogfireLoggingHandler(
        logfire_instance=instance, fallback=ExportProblemHandler()
    )
    logging.getLogger("luml").setLevel(logging.INFO)
    logging.getLogger().addHandler(handler)
    platform_logger = logging.getLogger(PLATFORM_ADMIN_LOGGER)
    if not platform_logger.propagate:
        platform_logger.addHandler(handler)
