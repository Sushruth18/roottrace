import json
import logging
import sys

from opentelemetry import trace
from opentelemetry.trace import NonRecordingSpan, SpanContext, TraceFlags

from shoplite.logging import JsonFormatter

BASE_FIELDS = {
    "ts", "level", "service", "version", "pod", "logger", "message", "trace_id", "span_id",
}  # fmt: skip


def render(**record) -> dict:
    formatter = JsonFormatter("catalog", "2.3.0", "catalog-1")
    line = formatter.format(
        logging.makeLogRecord({"name": "t", "levelname": "INFO", "msg": "hello %s", **record})
    )
    assert "\n" not in line
    return json.loads(line)


def test_base_fields_without_a_span():
    entry = render(args=("world",))
    assert set(entry) == BASE_FIELDS
    assert entry["message"] == "hello world"
    assert (entry["service"], entry["version"], entry["pod"]) == ("catalog", "2.3.0", "catalog-1")
    assert entry["ts"].endswith("Z")
    assert entry["trace_id"] == entry["span_id"] == ""


def test_ids_come_from_the_current_span():
    context = SpanContext(0xABC, 0xDEF, is_remote=False, trace_flags=TraceFlags(1))
    with trace.use_span(NonRecordingSpan(context)):
        entry = render(args=("x",))
    assert entry["trace_id"] == f"{0xABC:032x}"
    assert entry["span_id"] == f"{0xDEF:016x}"


def test_extras_are_added_but_cannot_replace_base_fields():
    entry = render(args=("x",), order_id=7, service="spoofed", color_message="ansi")
    assert entry["order_id"] == 7
    assert entry["service"] == "catalog"
    assert "color_message" not in entry


def test_exceptions_stay_on_one_line():
    try:
        raise ValueError("boom")
    except ValueError:
        entry = render(args=("x",), exc_info=sys.exc_info())
    assert "ValueError: boom" in entry["exception"]
