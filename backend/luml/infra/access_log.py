import logging


class AccessLogRedactionFilter(logging.Filter):
    access_logger = "uvicorn.access"
    server_logger = "uvicorn.error"
    client_address = "-"
    target_positions = {
        '%s - "%s %s HTTP/%s" %d': 2,
        '%s - "WebSocket %s" [accepted]': 1,
        '%s - "WebSocket %s" 403': 1,
        '%s - "WebSocket %s" %d': 1,
    }

    def filter(self, record: logging.LogRecord) -> bool:
        position = (
            self.target_positions.get(record.msg)
            if isinstance(record.msg, str)
            else None
        )
        if position is None:
            return record.name != self.access_logger
        args = record.args
        if not isinstance(args, tuple) or len(args) <= position:
            return False
        path = str(args[position]).partition("?")[0]
        record.args = (
            self.client_address,
            *args[1:position],
            path,
            *args[position + 1 :],
        )
        return True


def install_access_log_redaction() -> None:
    for name in (
        AccessLogRedactionFilter.access_logger,
        AccessLogRedactionFilter.server_logger,
    ):
        logger = logging.getLogger(name)
        if not any(
            isinstance(item, AccessLogRedactionFilter) for item in logger.filters
        ):
            logger.addFilter(AccessLogRedactionFilter())
