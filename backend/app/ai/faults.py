"""Forced Gemini failures, for robustness tests. Replay, evaluation and tests only.

FaultTransport stands where the real transport stands, so the retries, the backoff,
the repair attempt and the circuit breaker all run for real. It sends nothing, needs
no key, and the calls it fails are marked `injected`.

In the worker the switch is RT_GEMINI_FAULT=<mode> in the process environment (never
read from .env, so it cannot linger there), and only while the telemetry source is a
bundle: with live telemetry it is ignored with a warning.
"""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from datetime import datetime

import httpx

from app.ai.gemini_client import APIError, GenerateRequest, TransportResult
from app.ai.llm_calls import LlmCall, LlmCallSink

logger = logging.getLogger("roottrace.ai.faults")

ENV_VAR = "RT_GEMINI_FAULT"
MODES = ("429", "503", "invalid_json", "timeout")
LABEL = "(injected fault for robustness test)"
_STATUS = {429: "RESOURCE_EXHAUSTED", 503: "UNAVAILABLE"}


class FaultTransport:
    injected = True

    def __init__(self, mode: str) -> None:
        if mode not in MODES:
            raise ValueError(f"unknown fault mode {mode!r}; use {', '.join(MODES)}")
        self.mode = mode

    def send(self, request: GenerateRequest) -> TransportResult:
        if self.mode == "timeout":
            raise httpx.TimeoutException("injected")
        if self.mode == "invalid_json":  # an answer that is not an InvestigationResult
            return TransportResult('{"injected": true}', "STOP", 0, 0, 0)
        code = int(self.mode)
        raise APIError(
            code,
            {"error": {"code": code, "status": _STATUS[code], "message": "injected"}},
        )


class UncountedSink:
    """Records the forced calls and reports no usage, so that an exhausted daily cap
    cannot hide the failure under test."""

    def __init__(self, sink: LlmCallSink) -> None:
        self._sink = sink

    def record(self, call: LlmCall) -> None:
        self._sink.record(call)

    def count_attempts(self, model: str, since: datetime) -> int:
        return 0


def requested_fault(
    *, replay: bool, env: Mapping[str, str] | None = None
) -> str | None:
    """The mode RT_GEMINI_FAULT asks for, or None. `replay`: the telemetry source is
    a bundle."""
    mode = (os.environ if env is None else env).get(ENV_VAR, "").strip().lower()
    if not mode:
        return None
    if mode not in MODES:
        logger.warning("%s ignored: unknown mode (use %s)", ENV_VAR, ", ".join(MODES))
        return None
    if not replay:
        logger.warning("%s ignored: the telemetry source is live", ENV_VAR)
        return None
    logger.warning(
        "%s=%s: Gemini calls fail on purpose, nothing is sent", ENV_VAR, mode
    )
    return mode


def labelled(reason: str) -> str:
    return f"{reason} {LABEL}"
