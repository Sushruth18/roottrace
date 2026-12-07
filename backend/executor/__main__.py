"""Manual tests by an operator (there is no endpoint here). From backend/:

    uv run python -m executor dry-run --deployment payment [--out action.json]
    uv run python -m executor execute --action-file action.json --token <token>

The action file is an `actions` row (dry-run --out writes one). Exit status: 0 done,
3 refused, 4 the rollback was applied but did not succeed.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import uuid
from pathlib import Path

from app.config import get_settings
from app.db.session import make_engine, make_session_factory
from app.telemetry.k8s import KubeConfigError
from executor.audit import DbAuditSink
from executor.k8s import ExecutorK8s, UnavailableKube
from executor.models import ACTION_TYPE, KIND, NAMESPACE
from executor.service import Executor
from executor.settings import ExecutorSettings

REFUSED, NOT_SUCCEEDED = 3, 4
CLI_INCIDENT = "cli"  # a manual run belongs to no incident


def build_executor() -> Executor:
    settings = ExecutorSettings()
    try:
        kube = ExecutorK8s.from_kubeconfig(settings.executor_kubeconfig)
    except KubeConfigError as exc:
        kube = UnavailableKube(str(exc))
    sink = DbAuditSink(make_session_factory(make_engine(get_settings(), pool_size=1)))
    return Executor(kube, sink, settings.approval_hmac_key)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m executor", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    dry = commands.add_parser("dry-run", help="show what a rollback would change")
    dry.add_argument("--deployment", required=True)
    dry.add_argument("--id", help="the action's UUID; default: a new one")
    dry.add_argument("--out", type=Path, help="write the action to approve here")
    run = commands.add_parser("execute", help="roll back with an approval token")
    run.add_argument("--action-file", type=Path, required=True)
    run.add_argument("--token", help="from the approval; refused without one")
    return parser


def main(argv: list[str] | None = None, executor: Executor | None = None) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, stream=sys.stderr, format="%(name)s %(message)s"
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    executor = executor or build_executor()

    if args.command == "dry-run":
        result = executor.dry_run(
            {
                "id": args.id or str(uuid.uuid4()),
                "incident_id": CLI_INCIDENT,
                "action_id": ACTION_TYPE,
                "target": args.deployment,
                "params": {},
            }
        )
        if not result.ok:
            print(f"refused [{result.code}] {result.reason}")
            return REFUSED
        print(
            f"{NAMESPACE}/{KIND}/{args.deployment}: revision {result.from_revision} "
            f"-> template of revision {result.to_revision} "
            f"(server-side dry run, revisionHistoryLimit "
            f"{result.revision_history_limit})"
        )
        print("\n".join(result.changes))
        for warning in result.warnings:
            print(f"warning: {warning}")
        print(f"action_hash: {result.action_hash}")
        print(f"action: {json.dumps(result.action, sort_keys=True)}")
        if args.out:
            args.out.write_text(json.dumps(result.action, indent=2, sort_keys=True))
        return 0

    try:
        action = json.loads(args.action_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"cannot read the action file: {type(exc).__name__}", file=sys.stderr)
        action = {}  # still goes to the executor, which refuses and audits it
    done = executor.execute(action, args.token)
    print(json.dumps(done.to_dict(), indent=2, sort_keys=True))
    if done.outcome == "refused":
        return REFUSED
    return 0 if done.outcome == "succeeded" else NOT_SUCCEEDED


if __name__ == "__main__":
    sys.exit(main())
