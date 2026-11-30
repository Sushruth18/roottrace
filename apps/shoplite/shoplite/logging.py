"""Structured logging: one JSON object per line on stdout."""

import json
import logging
import sys
import time
from datetime import UTC, datetime

from opentelemetry import trace

# Attributes every LogRecord has; anything else on a record came in through `extra`.
_RECORD_ATTRS = frozenset(vars(logging.makeLogRecord({}))) | {
    "message",
    "asctime",
    "taskName",
    "color_message",  # uvicorn's ANSI duplicate of the message
}

access_logger = logging.getLogger("shoplite.access")


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str, version: str, pod: str) -> None:
        super().__init__()
        self._service = service
        self._version = version
        self._pod = pod

    def format(self, record: logging.LogRecord) -> str:
        context = trace.get_current_span().get_span_context()
        created = datetime.fromtimestamp(record.created, UTC)
        entry = {
            "ts": created.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
            "level": record.levelname,
            "service": self._service,
            "version": self._version,
            "pod": self._pod,
            "logger": record.name,
            "message": record.getMessage(),
            "trace_id": format(context.trace_id, "032x") if context.is_valid else "",
            "span_id": format(context.span_id, "016x") if context.is_valid else "",
        }
        for key, value in vars(record).items():
            if key not in _RECORD_ATTRS and key not in entry:
                entry[key] = value
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        if record.stack_info:
            entry["stack"] = self.formatStack(record.stack_info)
        return json.dumps(entry, default=str)


def configure_logging(service: str, version: str, pod: str, level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter(service, version, pod))

    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level.upper())
    logging.captureWarnings(True)

    for name in ("uvicorn", "uvicorn.error"):
        logger = logging.getLogger(name)
        logger.handlers = []
        logger.propagate = True

    # Replaced by AccessLogMiddleware.
    uvicorn_access = logging.getLogger("uvicorn.access")
    uvicorn_access.handlers = []
    uvicorn_access.propagate = False

    # httpx logs every outbound request at INFO.
    logging.getLogger("httpx").setLevel(logging.WARNING)


class AccessLogMiddleware:
    """Logs one line per HTTP request.

    Plain ASGI rather than BaseHTTPMiddleware, so the request stays in the caller's
    context and the log line carries the active trace and span IDs.
    """

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        started = time.perf_counter()
        status = 500  # stands if the application raises before responding

        async def send_wrapper(message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            access_logger.info(
                "request completed",
                extra={
                    "method": scope["method"],
                    "path": scope["path"],
                    "status": status,
                    "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                },
            )
