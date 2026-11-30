import logging
import re

ACCESS_LOGGER = "uvicorn.access"
REDACTED = "[redacted]"
SENSITIVE_QUERY = re.compile(r"([?&](?:token|confirmation_token|code)=)[^&#\s]*")


def redact_query(path: str) -> str:
    return SENSITIVE_QUERY.sub(rf"\g<1>{REDACTED}", path)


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
