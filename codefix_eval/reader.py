"""Runs the real code reader and trigger finder on one release."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from sqlalchemy.orm import Session

from app.codefix.schemas import CodeResponse
from app.codefix.service import code_of_investigation
from app.codefix.sources import CodeSources, load_sources
from app.db.models import ChangeEvent, Hypothesis, Incident, Investigation
from app.db.seed import seed_services
from app.telemetry.k8s import COMMIT_ANNOTATION
from codefix_eval.logs import RealLines


def sources_for(service: str, path: str, test_path: str, folder: Path) -> CodeSources:
    """A settings file like app/codefix/code_sources.toml, for the clone in `folder`."""
    file = folder / "code_sources.toml"
    file.write_text(
        f'[services.{service}]\nclone = "{folder / "clone"}"\n'
        f'test_file = "{test_path}"\n\n'
        f'[[services.{service}.files]]\npath = "{path}"\n'
    )
    return load_sources(file)


def read_code(
    session: Session,
    *,
    service: str,
    versions: tuple[str, str],
    commits: tuple[str, str],
    message: str,
    log_lines: list[str],
    sources: CodeSources,
) -> CodeResponse:
    """Adds the rows the reader needs and leaves the rollback to the caller. The
    service is given here; in the product the diagnosis names it."""
    source = RealLines(log_lines)
    first, last = source.span()
    seed_services(session)
    incident = Incident(id="INC-0001", title="t", severity="critical")
    session.add(incident)
    session.flush()
    investigation = Investigation(
        incident_id=incident.id,
        status="done",
        window_start=first - timedelta(minutes=10),
        window_end=last + timedelta(minutes=1),
    )
    session.add(investigation)
    session.flush()
    session.add(
        Hypothesis(
            investigation_id=investigation.id,
            rank=1,
            service=service,
            category="deployment_regression",
            mechanism="given",
        )
    )
    notes = (f"{commits[0]} earlier", f"{commits[1]} {message}")
    old, new = (
        {
            "images": {service: f"shoplite:{service}-{version}"},
            "annotations": {COMMIT_ANNOTATION: note},
        }
        for version, note in zip(versions, notes, strict=True)
    )
    session.add(
        ChangeEvent(
            service=service,
            kind="rollout",
            at=first - timedelta(minutes=5),
            old=old,
            new=new,
            commit=notes[1],
            object_kind="Deployment",
            object_name=service,
        )
    )
    session.flush()
    return code_of_investigation(session, investigation.id, source, sources)
