import logging
from urllib.parse import unquote_plus

ACCESS_LOGGER = "uvicorn.access"
REDACTED = "[redacted]"
SENSITIVE_FIELDS = frozenset({"token", "confirmation_token", "code"})


def _redact_field(field: str) -> str:
    name, separator, _ = field.partition("=")
    if separator and unquote_plus(name) in SENSITIVE_FIELDS:
        return f"{name}={REDACTED}"
    return field


def redact_query(target: str) -> str:
    path, separator, query = target.partition("?")
    if not separator:
        return target
    return f"{path}?{'&'.join(_redact_field(field) for field in query.split('&'))}"


class AccessLogRedactionFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(
                redact_query(arg) if isinstance(arg, str) else arg
                for arg in record.args
            )
        return True


def install_access_log_redaction() -> None:
    logger = logging.getLogger(ACCESS_LOGGER)
    if not any(isinstance(item, AccessLogRedactionFilter) for item in logger.filters):
        logger.addFilter(AccessLogRedactionFilter())
