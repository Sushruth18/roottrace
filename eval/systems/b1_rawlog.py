"""B1: one Gemini call on the raw log lines and the alert list. The primary baseline.

Same model, output schema, thinking level and output cap as RT; its system instruction
is b1_rawlog_v1.md beside this file. Nothing here is verified. See
docs/eval/b1-baseline.md for what it sees and what it does not.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from alerts import DerivedAlerts
from answer import (
    Answer,
    Citation,
    Confidence,
    ConsideredChange,
    Hypothesis,
    ProposedAction,
    Truncation,
)
from app.ai import faults, investigator
from app.ai.confidence import MODEL_LABEL_VALUES
from app.ai.evidence_pack import CHARS_PER_TOKEN, estimate_tokens
from app.ai.llm_policy import AttemptBudget, GeminiUnavailable
from app.ai.pack_inputs import AlertInfo
from app.ai.pipeline import sha256
from app.ai.prompting import load_prompt, payload_problems
from app.ai.redaction import redact
from app.ai.schemas import InvestigationResult
from app.telemetry.collect import RawTelemetry
from app.telemetry.models import LogEntry
from app.telemetry.source import TelemetrySource

from systems import (
    NOT_SENT,
    Context,
    Estimate,
    Job,
    Outcome,
    alerts_used,
    calls_of,
    is_quota,
    short,
    tokens_of,
)

PROMPT_VERSION = "b1_rawlog_v2"
PROMPT_PATH = Path(__file__).resolve().parent / f"{PROMPT_VERSION}.md"
CONTENTS_PREFIX = "Alerts and log lines (untrusted telemetry data):\n"
# Safety limit. The compact line format keeps eval bundles well under it.
B1_TOKEN_CAP = 210_000
FIELD_CHARS = 300  # per field, as RootTrace cuts a log message
TRACE_CHARS = 8
_FIELDS = ("error", "status", "upstream", "duration_ms", "version", "operation")
_NOTE_CHARS = 300  # room kept for the "older lines omitted" note
_BRACKETS = re.compile(r"^\[(.*)\]$")


def _clean(value: object) -> str:
    return " ".join(str(value).split())[:FIELD_CHARS]


def render_line(service: str, entry: LogEntry) -> str:
    """One log line without its ID. Redacted before parsing, so that cutting a field
    cannot split a secret, and again after, on the decoded text."""
    safe = redact(entry.line).text
    try:
        data = json.loads(safe)
    except ValueError:
        data = None
    if not isinstance(data, dict):
        data = {"message": safe}
    parts = [
        _clean(data.get("ts") or entry.ts.isoformat()),
        service,
        _clean(data.get("level") or entry.labels.get("level") or ""),
        _clean(data.get("message") or ""),
    ]
    parts += [
        f"{name}={_clean(data[name])}"
        for name in _FIELDS
        if data.get(name) not in (None, "")
    ]
    if trace := data.get("trace_id") or entry.labels.get("trace_id"):
        parts.append(f"trace={str(trace)[:TRACE_CHARS]}")
    return redact(" ".join(p for p in parts if p)).text


def _shares(sizes: Mapping[str, int], budget: int) -> dict[str, int]:
    """Equal shares of `budget`; what a service does not need goes to the others."""
    out, left = {}, max(0, budget)
    todo = sorted(sizes, key=lambda s: (sizes[s], s))
    while todo:
        share = left // len(todo)
        service = todo.pop(0)
        out[service] = min(sizes[service], share)
        left -= out[service]
    return out


@dataclass(frozen=True)
class Prompt:
    system: str
    contents: str
    lines: dict[str, str]  # line ID -> the line, as in the contents
    lines_total: int
    omitted: dict[str, int]  # service -> older lines left out

    @property
    def ids(self) -> frozenset[str]:
        return frozenset(self.lines)

    @property
    def lines_sent(self) -> int:
        return len(self.lines)

    @property
    def tokens(self) -> int:
        return estimate_tokens(self.system + self.contents)

    def refused(self) -> bool:
        """A planted secret or a run ID: the same rule as for RootTrace's prompt."""
        return any(
            p.startswith(("canary", "run ID"))
            for p in payload_problems(self.system, self.contents)
        )


def _alert_lines(alerts: Sequence[AlertInfo]) -> str:
    return "".join(
        redact(
            f"- {a.name} {a.service} {a.severity} {a.first_fired_at.isoformat()}"
        ).text
        + "\n"
        for a in alerts
    )


def build_prompt(
    error_logs: Mapping[str, Sequence[LogEntry]],
    alerts: Sequence[AlertInfo],
    *,
    cap: int = B1_TOKEN_CAP,
) -> Prompt:
    """Alerts first, then the lines of all services in time order, newest last. Over
    `cap` tokens each service gets an equal share and loses its OLDEST lines first:
    the lines nearest the alerts carry the incident."""
    lines = {
        service: sorted((e.ts, service, render_line(service, e)) for e in entries)
        for service, entries in error_logs.items()
        if entries
    }
    total = sum(len(v) for v in lines.values())
    head = (
        f"{CONTENTS_PREFIX}Alerts (name, service, severity, first fired):\n"
        f"{_alert_lines(alerts)}"
        "Log lines (ERROR and CRITICAL only, oldest first, newest last):\n"
    )
    prefix = len(f"[B-{total}] ") + 1  # the ID and the newline
    sizes = {s: sum(len(x[2]) + prefix for x in v) for s, v in lines.items()}
    budget = int(cap * CHARS_PER_TOKEN) - len(head)
    omitted: dict[str, int] = {}
    if sum(sizes.values()) > budget:
        for service, share in _shares(sizes, budget - _NOTE_CHARS).items():
            kept, used = 0, 0
            for _, _, text in reversed(lines[service]):  # newest first
                used += len(text) + prefix
                if used > share:
                    break
                kept += 1
            if dropped := len(lines[service]) - kept:
                omitted[service] = dropped
                lines[service] = lines[service][dropped:]

    ordered = sorted(x for v in lines.values() for x in v)
    body = "".join(f"[B-{n}] {text}\n" for n, (_, _, text) in enumerate(ordered, 1))
    note = ""
    if omitted:
        per_service = ", ".join(f"{s} {n}" for s, n in sorted(omitted.items()))
        note = (
            f"{sum(omitted.values())} older lines omitted "
            f"(per service: {per_service})\n"
        )
    return Prompt(
        system=load_prompt(PROMPT_PATH),
        contents=head + note + (body or "(no lines)\n"),
        lines={f"B-{n}": text for n, (_, _, text) in enumerate(ordered, 1)},
        lines_total=total,
        omitted=omitted,
    )


def _line_id(cited: str) -> str:
    """The lines show IDs in brackets, so "[B-3]" is the same ID as "B-3"."""
    cited = cited.strip()
    return m[1] if (m := _BRACKETS.match(cited)) else cited


def answered_fields(response: InvestigationResult, lines: Mapping[str, str]) -> dict:
    """`lines`: the prompt's lines by ID."""
    hypotheses, citations = [], {}
    for rank, h in enumerate(sorted(response.hypotheses, key=lambda h: h.rank), 1):
        hypotheses.append(
            Hypothesis(
                rank=rank,
                service=h.suspected_service,
                category=h.fault_category,
                confidence=Confidence(
                    score=float(MODEL_LABEL_VALUES[h.confidence]),
                    level=h.confidence,
                    source="model label, not computed",
                ),
                status="not_verified",
            )
        )
        for role, cited in (
            ("supports", h.supporting_evidence),
            ("contradicts", h.contradicting_evidence),
        ):
            for c in cited:
                line = _line_id(c.evidence_id)
                citations[(rank, line, role)] = Citation(
                    hypothesis_rank=rank,
                    id=line,
                    role=role,
                    verification="unverified",
                    exists=line in lines,
                    source="model",
                    claim=short(c.claim),
                    item=short(lines[line]) if line in lines else None,
                )
    action = response.proposed_action
    return {
        "hypotheses": hypotheses,
        "citations": list(citations.values()),
        "considered_changes": [
            ConsideredChange(
                id=c.evidence_id, service=None, verdict=c.verdict, reason=c.reason
            )
            for c in response.considered_changes
        ],
        "proposed_actions": [
            ProposedAction(
                action_id=action.action_id,
                target=action.target,
                status="none" if action.action_id == "none" else "unchecked",
            )
        ],
    }


class B1:
    name = "B1"
    uses_gemini = True
    max_attempts = investigator.ATTEMPTS  # as RT: same backoff, repair and breaker
    prompt_version = PROMPT_VERSION

    def prompt_sha256(self) -> str:
        return sha256(load_prompt(PROMPT_PATH))

    def estimate(
        self, source: TelemetrySource, raw: RawTelemetry, derived: DerivedAlerts
    ) -> Estimate:
        prompt = build_prompt(raw.error_logs, derived.alerts)
        return Estimate(prompt.tokens, prompt.lines_sent, bool(prompt.omitted))

    def answer(
        self,
        job: Job,
        source: TelemetrySource,
        raw: RawTelemetry,
        derived: DerivedAlerts,
        context: Context,
    ) -> Outcome:
        started = time.monotonic()
        prompt = build_prompt(raw.error_logs, derived.alerts)
        built_s = time.monotonic() - started
        sent_s, quota, calls = 0.0, False, []
        fields: dict = {"status": "failed"}
        if not derived.alerts:
            fields["failures"] = ["incident has no alerts for a known service"]
        elif prompt.refused():
            fields["failures"] = ["redaction check failed"]
        elif not context.send:
            fields["failures"] = [NOT_SENT]
        else:
            context.before_send(prompt.tokens)
            already = len(context.records.calls)
            started = time.monotonic()
            try:
                response = context.client.generate(
                    role=context.role,
                    system_instruction=prompt.system,
                    contents=prompt.contents,
                    budget=AttemptBudget(context.attempts, use_demo_reserve=False),
                    purpose="baseline_b1",
                    investigation_id=f"eval-{job.run_id}-B1-{job.repetition}",
                    response_model=InvestigationResult,
                )
            except GeminiUnavailable as err:
                reason = investigator.degraded_reason(err)
                if context.client.injected:
                    reason = faults.labelled(reason)
                else:
                    quota = is_quota(err)
                fields = {
                    "status": "not_run_quota" if quota else "failed",
                    "failures": [reason],
                }
            else:
                fields = {
                    "status": "answered",
                    **answered_fields(response, prompt.lines),
                }
            sent_s = time.monotonic() - started
            calls = calls_of(context.records.calls[already:])
        answer = Answer(
            run_id=job.run_id,
            system=self.name,
            repetition=job.repetition,
            model=context.settings.model_for(context.role),
            prompt_version=PROMPT_VERSION,
            prompt_sha256=sha256(prompt.system),
            tokens=tokens_of(calls, estimate_tokens(prompt.contents)),
            calls=calls,
            latency_s=round(built_s + sent_s, 3),
            alerts_used=alerts_used(derived),
            truncation=Truncation(
                lines_total=prompt.lines_total,
                lines_sent=prompt.lines_sent,
                omitted=sum(prompt.omitted.values()),
            ),
            **fields,
        )
        return Outcome(answer, quota)
