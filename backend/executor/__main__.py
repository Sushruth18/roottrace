"""Manual tests by an operator (there is no endpoint here). From backend/:

    uv run python -m executor dry-run --deployment payment [--out action.json]
    uv run python -m executor execute --action-file action.json --token <token>
    uv run python -m executor verify --deployment payment [--since <ISO>]

The action file is an `actions` row (dry-run --out writes one). Exit status: 0 done,
3 refused, 4 the rollback was applied but did not succeed. verify only reads (it writes
two audit records): 0 verified, 4 not verified, 5 unknown.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from app.config import get_settings
from app.db.session import make_engine, make_session_factory
from app.telemetry.errors import TelemetryUnavailable
from app.telemetry.k8s import KubeConfigError
from executor.audit import DbAuditSink
from executor.k8s import ExecutorK8s, UnavailableKube
from executor.models import ACTION_TYPE, KIND, NAMESPACE
from executor.rollback import shop_services
from executor.service import Executor
from executor.settings import ExecutorSettings, VerifySettings
from executor.verify import (
    TOPOLOGY_SOURCE,
    Verification,
    Verifier,
    VerifyRequest,
    services_to_check,
)
from executor.verify_job import build_verifier

REFUSED, NOT_SUCCEEDED = 3, 4
VERIFY_EXIT = {"verified": 0, "not_verified": NOT_SUCCEEDED, "unknown": 5}
CLI_INCIDENT = "cli"  # a manual run belongs to no incident


def build_executor() -> Executor:
    settings = ExecutorSettings()
    try:
        kube = ExecutorK8s.from_kubeconfig(settings.executor_kubeconfig)
    except KubeConfigError as exc:
        kube = UnavailableKube(str(exc))
    sink = DbAuditSink(make_session_factory(make_engine(get_settings(), pool_size=1)))
    return Executor(kube, sink, settings.approval_hmac_key)


def _time(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise argparse.ArgumentTypeError("not an ISO 8601 time") from None
    if parsed.tzinfo is None:
        raise argparse.ArgumentTypeError("needs a time zone, for example ...Z")
    return parsed.astimezone(UTC)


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
    check = commands.add_parser("verify", help="check for recovery; changes nothing")
    check.add_argument("--deployment", required=True, choices=sorted(shop_services()))
    check.add_argument("--since", type=_time, help="when it was executed; default now")
    check.add_argument("--first-alert", type=_time, help="baseline ends here")
    check.add_argument("--services", help="a,b; default: the target and its callers")
    check.add_argument("--image", help="expected image; default: the Deployment's")
    check.add_argument("--interval", type=float, help="RT_VERIFY_INTERVAL_S")
    check.add_argument("--stable", type=float, help="RT_VERIFY_STABLE_S")
    check.add_argument("--timeout", type=float, help="RT_VERIFY_TIMEOUT_S")
    check.add_argument("--out", type=Path, help="write the whole record here")
    return parser


def _deployed(reader, name: str) -> tuple[dict[str, str], str]:
    """The Deployment's images, and whether its rollout is complete."""
    try:
        items, _ = reader.list_raw("deployments", NAMESPACE)
    except TelemetryUnavailable as exc:
        print(f"cannot read the cluster: {exc}", file=sys.stderr)
        return {}, "succeeded"  # unreadable is "unknown", which the checks report
    for item in items:
        if item["metadata"]["name"] == name:
            containers = item["spec"]["template"]["spec"]["containers"]
            state = Executor._rollout_state(item, item["metadata"]["generation"])
            images = {c["name"]: c["image"] for c in containers}
            return images, state or "in_progress"
    return {}, "succeeded"


def _ratio(value: float | None) -> str:
    return "-" if value is None else f"{value:.2%}"


def _seconds(value: float | None) -> str:
    return "-" if value is None else f"{value:.3f}s"


def _print_check(state: Verification) -> None:
    check = state.checks[-1]
    for s in state.samples[-len(state.request.services) :]:
        alerts = "?" if s.alerts is None else ",".join(s.alerts) or "none"
        print(
            f"{s.at:%H:%M:%SZ} {s.service:<9} 5xx={_ratio(s.err_ratio):<7} "
            f"p95={_seconds(s.p95_s):<7} alerts={alerts}"
        )
    verdict = "healthy" if check.healthy else "NOT healthy"
    pods = f"pods {check.pods_ready}/{check.pods_wanted}"
    print(f"{check.at:%H:%M:%SZ} -> {verdict}, {pods}", flush=True)
    for problem in check.problems:
        print(f"           {problem.text}")


def _verify(args: argparse.Namespace, verifier: Verifier | None) -> int:
    given = {
        "verify_interval_s": args.interval,
        "verify_stable_s": args.stable,
        "verify_timeout_s": args.timeout,
    }
    try:
        settings = VerifySettings(**{k: v for k, v in given.items() if v is not None})
    except ValidationError as exc:
        print(f"bad settings: {exc.errors()[0]['msg']}", file=sys.stderr)
        return 2
    if verifier is None:
        sessions = make_session_factory(make_engine(get_settings(), pool_size=1))
        verifier = build_verifier(sessions, get_settings(), settings)

    images, rollout = _deployed(verifier.reader, args.deployment)
    if args.image:
        images = {args.deployment: args.image}
    since = args.since or datetime.now(UTC)
    services = services_to_check(args.deployment)
    source = TOPOLOGY_SOURCE
    if args.services:
        named = [s.strip() for s in args.services.split(",") if s.strip()]
        unknown = sorted(set(named) - shop_services())
        if unknown:
            print(f"not a ShopLite service: {', '.join(unknown)}", file=sys.stderr)
            return 2
        services = list(dict.fromkeys([args.deployment, *named]))
        source = "given on the command line"
    request = VerifyRequest(
        action_id=str(uuid.uuid4()),
        incident_id=CLI_INCIDENT,
        deployment=args.deployment,
        executed_at=since,
        execute_outcome=rollout,
        to_images=images,
        services=services,
        services_source=source,
        first_alert_at=args.first_alert or since,
    )
    print(f"verify {NAMESPACE}/{KIND}/{args.deployment} ({source}): {services}")
    print(
        f"expect {images}; every {settings.verify_interval_s:g}s, stable "
        f"{settings.verify_stable_s:g}s, timeout {settings.verify_timeout_s:g}s"
    )
    state = verifier.run(request, on_check=lambda s: s.checks and _print_check(s))

    for service, queries in state.promql.items():
        for metric, promql in queries.items():
            stat = state.baseline.get(service, {}).get(metric)
            show = _ratio if metric == "error_ratio" else _seconds
            before = (
                f"baseline median {show(stat.median)} max {show(stat.max)}"
                if stat
                else "no baseline"
            )
            print(
                f"promql {service} {metric} ({before}):\n  {' '.join(promql.split())}"
            )
    print(f"outcome: {state.outcome} - {state.reason}")
    print(
        f"proposed: action {state.action_status}, hypothesis {state.hypothesis_status}"
    )
    if state.next_step:
        print(f"next: {state.next_step}")
    if not state.audited:
        print("warning: not all audit records were written")
    if args.out:
        args.out.write_text(state.model_dump_json(indent=2))
    return VERIFY_EXIT[state.outcome]


def main(
    argv: list[str] | None = None,
    executor: Executor | None = None,
    verifier: Verifier | None = None,
) -> int:
    args = _parser().parse_args(argv)
    logging.basicConfig(
        level=logging.INFO, stream=sys.stderr, format="%(name)s %(message)s"
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if args.command == "verify":  # never loads the executor's kubeconfig
        return _verify(args, verifier)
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
