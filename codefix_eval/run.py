"""Runs the evaluation and writes results.json and report.md. See README.md.

Reads the shop, Postgres and, only with --gemini, the Gemini API.
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent / "backend"
# backend/tests: its conftest makes and drops the throwaway database.
# This folder itself comes off the path, so that `logs` or `history` hides nothing.
sys.path[:] = [
    str(BACKEND), str(BACKEND / "tests"), str(HERE.parent),
    *(p for p in sys.path if p != str(HERE)),
]  # fmt: skip

from sqlalchemy.orm import Session

from codefix_eval import drafts, history, launcher, report, score, shop
from codefix_eval.bugs import BUGS, Bug
from codefix_eval.cell import Cell
from codefix_eval.reader import read_code, sources_for

RUNS = ("before", "after", "old_tests", "kept")
NOT_RUN = {"failures_stop": "not run", "feature_lost": "not run"}


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def rollback_only(release: shop.Release, bug: Bug, folder: Path) -> dict[str, str]:
    """The same requests at the commit before the release."""
    root = shop.files_at(release, release.old, folder / "old")
    calls = (*bug.failing, *bug.working)
    statuses = shop.serve(root, bug, bug.old_version, calls).statuses
    stop = all(s < 500 for s in statuses[: len(bug.failing)])
    lost = all(s == 404 for s in statuses[len(bug.failing) :])
    return {
        "failures_stop": "yes" if stop else "no",
        "feature_lost": "yes" if lost else "no",
    }


def evaluate(
    bug: Bug,
    truth: dict,
    session: Session,
    cannot_test: str | None,
    gemini: dict,
) -> dict:
    """One bug, from the shop copy to the last column. The copy is gone afterwards."""
    with tempfile.TemporaryDirectory(prefix="codefix-eval-") as name:
        folder = Path(name)
        release = shop.build(bug, folder / "clone")
        root = shop.files_at(release, release.new, folder / "new")
        served = shop.serve(root, bug, bug.new_version, (*bug.failing, *bug.working))
        if served.statuses != [500] * len(bug.failing) + [200] * len(bug.working):
            raise RuntimeError(f"{bug.id} is broken: {served.statuses}")
        rollback = rollback_only(release, bug, folder)

        sources = sources_for(bug.service, bug.path, bug.test_path, folder)
        code = read_code(
            session,
            service=bug.service,
            versions=(bug.old_version, bug.new_version),
            commits=(release.old, release.new),
            message=bug.message,
            log_lines=served.log_lines,
            sources=sources,
        )
        cells = score.reader(truth, code)

        if truth["line"] is None:
            drafted = drafts.Drafted(Cell("n/a", "there is no line to draft from"))
        else:
            drafted = drafts.draft(bug.id, code, sources, **gemini)
        cells["draft"] = drafted.cell

        tests = None
        if drafted.cell.value == "n/a":
            cells |= dict.fromkeys(RUNS, drafted.cell)
        elif drafted.cell.value != "yes":
            cells |= dict.fromkeys(RUNS, Cell("not run", "there is no accepted draft"))
        elif cannot_test:
            cells |= dict.fromkeys(RUNS, Cell("not run", cannot_test))
        else:
            assert drafted.fix is not None
            try:
                proof = launcher.prove(release, drafted.fix, bug.test_path)
            except launcher.Broken as exc:
                cells |= dict.fromkeys(RUNS, Cell("not run", str(exc)))
            else:
                cells |= launcher.cells(proof, truth)
                tests = launcher.saved(proof, truth)
    return {
        "cells": cells,
        "rollback": rollback,
        "requests": {"failing": len(bug.failing), "working": len(bug.working)},
        "reader": code.model_dump(mode="json"),
        "draft": drafted.fix.model_dump(mode="json") if drafted.fix else None,
        "saved": drafted.saved,
        "tests": tests,  # goes to test_runs.json, not to results.json
    }


def with_database(work: Callable[[Session], None]) -> None:
    """A new rt_test_... database for this run, dropped at its end."""
    from alembic import command
    from conftest import _temporary_database, alembic_config
    from sqlalchemy import create_engine
    from sqlalchemy.engine import make_url

    from app.config import get_settings
    from app.db.session import make_session_factory

    server = make_url(get_settings().database_url.get_secret_value())
    with _temporary_database(server) as url:
        command.upgrade(alembic_config(url), "head")
        engine = create_engine(url)
        try:
            with make_session_factory(engine)() as session:
                work(session)
        finally:
            engine.dispose()


def note(text: str) -> None:
    history.append({"event": "note", "at": now(), "text": text})


def record_truth(why: str | None) -> None:
    """Before the first reader run, and again, with a reason, if the truth changes."""
    if history.load() and not why:
        sys.exit("the history has started: say why the truth is recorded again (--why)")
    history.append(
        {
            "event": "truth finished",
            "at": now(),
            "truth_sha256": history.truth_hash(),
            "bugs": list(score.load_truth()),
            "why": why,
        }
    )


def check_truth_is_recorded() -> None:
    recorded = [e for e in history.load() if e["event"] == "truth finished"]
    if not recorded or recorded[-1]["truth_sha256"] != history.truth_hash():
        sys.exit("truth.json is not the recorded one: run with --record-truth first")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--no-gemini", action="store_true", help="replay saved drafts; send nothing"
    )
    mode.add_argument(
        "--gemini", action="store_true",
        help="ask for each draft that is not saved: at most 5 drafts, 10 requests",
    )  # fmt: skip
    mode.add_argument("--record-truth", action="store_true")
    mode.add_argument("--note", help="add a line to the history and the next report")
    parser.add_argument("--why", help="with --record-truth: why it changed")
    parser.add_argument("--bugs", nargs="+", choices=[b.id for b in BUGS])
    args = parser.parse_args()

    if args.note:
        note(args.note)
        return
    if args.record_truth:
        record_truth(args.why)
        return
    if reason := shop.missing():
        sys.exit(reason)
    check_truth_is_recorded()
    launcher.check_disk()

    gemini: dict = {}
    if args.gemini:
        from app.ai.gemini_client import GeminiClient, RealTransport
        from app.ai.llm_config import GeminiSettings

        settings = GeminiSettings.from_env()
        model = settings.model_for(drafts.ROLE)
        if model == settings.model_investigate:
            sys.exit(f"the light model is the investigate model ({model}): not asked")
        wire = drafts.Counted(RealTransport(settings))
        client = GeminiClient(settings, transport=wire)
        gemini = {"make_real": lambda: client, "model": model, "wire": wire}

    truth = score.load_truth()
    chosen = args.bugs or [b.id for b in BUGS]
    hashes = history.hashes()  # of the code that is loaded, not of a later edit
    cannot_test = launcher.missing()
    rows: list[dict] = []
    tested: dict[str, dict] = {}
    seen = False

    def work(session: Session) -> None:
        nonlocal seen
        for bug in BUGS:
            row = {
                "id": bug.id,
                "service": bug.service,
                "title": truth[bug.id]["title"],
            }
            waiting = "this bug was not part of the run"
            result = None
            if bug.id in chosen:
                try:
                    result = evaluate(bug, truth[bug.id], session, cannot_test, gemini)
                    seen = True
                except Exception as exc:  # noqa: BLE001 -- one bug must not hide the others
                    waiting = f"stopped: {type(exc).__name__}: {str(exc)[:300]}"
                finally:
                    session.rollback()
            if result is None:
                cell = Cell("not run", waiting)
                result = {"cells": dict.fromkeys(score.COLUMNS, cell)}
                result["rollback"] = NOT_RUN
            if tests := result.pop("tests", None):
                tested[bug.id] = tests
            result["cells"] = {
                name: {"value": cell.value, "reason": cell.reason}
                for name, cell in result["cells"].items()
            }
            rows.append(row | result)
            values = " ".join(c["value"] for c in result["cells"].values())
            print(f"{bug.id}: {values}", flush=True)

    with_database(work)
    results = {
        "at": now(),
        "mode": "--gemini" if args.gemini else "--no-gemini",
        "base": shop.BASE,
        "base_commit": shop.BASE_COMMIT,
        "truth_sha256": history.truth_hash(),
        "runner": cannot_test or "used",
        "bugs": rows,
    }
    history.append(
        {
            "event": "run",
            "at": results["at"],
            "mode": results["mode"],
            "bugs": chosen,
            "saw_results": seen,
            "hashes": hashes,
        }
    )
    (HERE / "results.json").write_text(
        json.dumps(results, indent=2, ensure_ascii=False) + "\n"
    )
    test_runs = {"at": results["at"], "image": launcher.IMAGE, "bugs": tested}
    (HERE / "test_runs.json").write_text(
        json.dumps(test_runs, indent=2, ensure_ascii=False) + "\n"
    )
    text = report.render(
        results, history.load(), report.load_review(), tested, report.load_outcome()
    )
    (HERE / "report.md").write_text(text)
    print(f"wrote results.json, test_runs.json and report.md in {HERE.name}")


if __name__ == "__main__":
    main()
