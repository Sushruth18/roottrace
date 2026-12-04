"""Logging setup shared by the API and worker processes.

Never log secrets, database URLs, request bodies or job payloads.
"""

from __future__ import annotations

import logging

LOG_FORMAT = "%(asctime)s %(levelname)s [%(threadName)s] %(name)s: %(message)s"


def configure_logging(level: int = logging.INFO) -> None:
    logging.basicConfig(level=level, format=LOG_FORMAT)
    # httpx logs every request URL at INFO: noise from the 10 s poll, and queries.
    logging.getLogger("httpx").setLevel(logging.WARNING)
