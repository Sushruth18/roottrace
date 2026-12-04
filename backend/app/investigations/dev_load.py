"""Dev-only fixture loader for UI work while TG's investigator is not merged.

Usage (from backend/, requires RT_DEV_FIXTURES=true):
    RT_DEV_FIXTURES=true uv run python -m app.investigations.dev_load \
        --incident INC-0001 --from app/ai/fixtures/s7_example_answer.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.ai.schemas import InvestigationResult, cited_evidence_ids
from app.config import BACKEND_DIR, REPO_ROOT
from app.core import events
from app.db.models import (
    ChangeEvent,
    ConsideredChange,
    EvidenceItem,
    Hypothesis,
    HypothesisEvidence,
    Incident,
    Investigation,
)
from app.db.session import make_engine, make_session_factory

_LETTER_TO_TYPE = {
    "M": "metric",
    "L": "log_cluster",
    "T": "trace",
    "K": "k8s_event",
    "C": "change",
    "V": "version_split",
}

FIXTURE_DATA_GAP = "loaded from a fixture, not a real investigation"


def _resolve_fixture_path(raw_path: str) -> Path:
    candidate = Path(raw_path)
    if candidate.is_file():
        return candidate.resolve()
    for base in (BACKEND_DIR, REPO_ROOT):
        rel = base / candidate
        if rel.is_file():
            return rel.resolve()
    raise FileNotFoundError(f"fixture file not found: {raw_path}")


def _infer_evidence_type(evidence_id: str) -> str:
    parts = evidence_id.split("-")
    if len(parts) >= 2 and parts[1] in _LETTER_TO_TYPE:
        return _LETTER_TO_TYPE[parts[1]]
    raise ValueError(f"cannot infer evidence type from ID {evidence_id!r}")


def load_fixture_investigation(
    session: Session,
    incident_id: str,
    fixture_path: Path,
    *,
    now: datetime | None = None,
) -> Investigation:
    """Insert a done fixture investigation and emit matching events. Does NOT commit."""
    if os.environ.get("RT_DEV_FIXTURES", "").strip().lower() != "true":
        raise PermissionError("RT_DEV_FIXTURES=true is required to run dev_load")

    incident = session.get(Incident, incident_id)
    if incident is None:
        raise LookupError(f"incident {incident_id!r} not found")

    raw: Any = json.loads(fixture_path.read_text(encoding="utf-8"))
    result = InvestigationResult.model_validate(raw)
    ts = now or datetime.now(UTC)

    data_gaps = list(result.data_gaps)
    if FIXTURE_DATA_GAP not in data_gaps:
        data_gaps.append(FIXTURE_DATA_GAP)

    inv = Investigation(
        incident_id=incident.id,
        status="done",
        mode="fixture",
        trigger="fixture",
        reason=f"dev_load:{fixture_path.name}",
        started_at=ts,
        finished_at=ts,
        summary=result.summary,
        uncertainty=result.uncertainty,
        recommended_next_step=result.recommended_next_step,
        symptom_services=list(result.symptom_services),
        data_gaps=data_gaps,
        result=result.model_dump(mode="json"),
    )
    session.add(inv)
    session.flush()

    default_service = (
        result.hypotheses[0].suspected_service
        if result.hypotheses
        else (incident.services[0] if incident.services else "gateway")
    )
    evidence_meta: dict[str, tuple[str, str]] = {}
    for hyp in result.hypotheses:
        for cit in hyp.supporting_evidence:
            evidence_meta.setdefault(
                cit.evidence_id, (hyp.suspected_service, cit.claim)
            )
        for cit in hyp.contradicting_evidence:
            evidence_meta.setdefault(
                cit.evidence_id, (hyp.suspected_service, cit.claim)
            )
        for cid in hyp.related_change_ids:
            evidence_meta.setdefault(
                cid,
                (hyp.suspected_service, f"Change linked to {hyp.suspected_service}"),
            )
    for cc in result.considered_changes:
        evidence_meta.setdefault(cc.evidence_id, (default_service, cc.reason))

    for eid in sorted(cited_evidence_ids(result)):
        service, text_summary = evidence_meta.get(
            eid, (default_service, f"Fixture evidence {eid}")
        )
        session.add(
            EvidenceItem(
                investigation_id=inv.id,
                id=eid,
                type=_infer_evidence_type(eid),
                service=service,
                ts_start=ts,
                ts_end=ts,
                summary={"text": text_summary},
                query="fixture",
            )
        )
    session.flush()

    inserted_hyps: list[Hypothesis] = []
    for hyp_in in result.hypotheses:
        hyp = Hypothesis(
            investigation_id=inv.id,
            rank=hyp_in.rank,
            service=hyp_in.suspected_service,
            category=hyp_in.fault_category,
            mechanism=hyp_in.mechanism,
            causality_note=hyp_in.causality_note,
            confirm_by=hyp_in.confirm_by,
            llm_confidence=hyp_in.confidence,
            final_level=hyp_in.confidence,
            status="evidence_verified" if hyp_in.supporting_evidence else "proposed",
            missing_evidence=list(hyp_in.missing_evidence),
        )
        session.add(hyp)
        session.flush()
        inserted_hyps.append(hyp)

        seen_citations: set[tuple[uuid.UUID, str, str]] = set()
        for cit in hyp_in.supporting_evidence:
            key = (hyp.id, cit.evidence_id, "supports")
            if key in seen_citations:
                continue
            seen_citations.add(key)
            session.add(
                HypothesisEvidence(
                    hypothesis_id=hyp.id,
                    investigation_id=inv.id,
                    evidence_id=cit.evidence_id,
                    relation="supports",
                    claim=cit.claim,
                    verification="verified",
                )
            )
        for cit in hyp_in.contradicting_evidence:
            key = (hyp.id, cit.evidence_id, "contradicts")
            if key in seen_citations:
                continue
            seen_citations.add(key)
            session.add(
                HypothesisEvidence(
                    hypothesis_id=hyp.id,
                    investigation_id=inv.id,
                    evidence_id=cit.evidence_id,
                    relation="contradicts",
                    claim=cit.claim,
                    verification="contradicted",
                )
            )

    for cc in result.considered_changes:
        service, _ = evidence_meta.get(cc.evidence_id, (default_service, cc.reason))
        change = ChangeEvent(
            service=service,
            kind="rollout",
            at=ts,
            summary=cc.reason,
        )
        session.add(change)
        session.flush()
        session.add(
            ConsideredChange(
                investigation_id=inv.id,
                change_event_id=change.id,
                verdict=cc.verdict,
                reason=cc.reason,
                evidence_id=cc.evidence_id,
            )
        )

    if incident.status not in ("mitigating", "resolved"):
        incident.status = "diagnosed"

    session.flush()
    events.publish(
        session,
        incident.id,
        events.INVESTIGATION_STEP,
        {
            "investigation_id": str(inv.id),
            "step": "done",
            "status": "done",
            "detail": {"mode": "fixture"},
        },
        at=ts,
    )
    for hyp in inserted_hyps:
        events.publish(
            session,
            incident.id,
            events.HYPOTHESIS_UPDATED,
            {
                "investigation_id": str(inv.id),
                "hypothesis_id": str(hyp.id),
                "rank": hyp.rank,
                "status": hyp.status,
            },
            at=ts,
        )
    return inv


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Load a fixture InvestigationResult.")
    parser.add_argument(
        "--incident", required=True, help="Target incident ID (INC-0001)"
    )
    parser.add_argument(
        "--from", dest="source", required=True, help="Fixture JSON path"
    )
    args = parser.parse_args(argv)

    if os.environ.get("RT_DEV_FIXTURES", "").strip().lower() != "true":
        print(
            "refusing to load dev fixture: set RT_DEV_FIXTURES=true",
            file=sys.stderr,
        )
        return 2

    try:
        fixture_path = _resolve_fixture_path(args.source)
    except FileNotFoundError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    engine = make_engine()
    try:
        with make_session_factory(engine).begin() as session:
            inv = load_fixture_investigation(session, args.incident, fixture_path)
            inv_id = str(inv.id)
    except (LookupError, ValueError, PermissionError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    finally:
        engine.dispose()

    print(f"loaded fixture investigation {inv_id} for {args.incident}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
