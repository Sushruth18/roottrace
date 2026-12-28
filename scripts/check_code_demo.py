#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.11"
# dependencies = ["pyyaml"]
# ///
"""Is the machine ready for the code demo? One PASS or FAIL line each, exit 1 on any FAIL.

    scripts/check_code_demo.sh

Read only: kubectl get, read-only transactions in the shop's and RootTrace's Postgres, HTTP
GETs, pgrep, git status / rev-parse / ls-remote on ../shoplite, docker image inspect and the
call log. .env is not read: export RT_CODE_TEST_IMAGE (and RT_MODEL_INVESTIGATE).
Run make check-demo as well for load, alert profile and tokens.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
import tomllib

import check  # scripts/: the health table's reads
import inject  # chaos/ (check puts it on the path)

RELEASE_TAG, NEXT_TAG = "inventory-1.7.0", "inventory-1.8.0"
IMAGE = f"shoplite:{RELEASE_TAG}"
EMPTY_DISCOUNTS = 20  # scripts/setup_discounts.sh: skus 001-004 of five categories
QUIET_CHANGES_S = 30 * 60
ROOTTRACE_PG = "roottrace-pg"  # backend/app/db/devdb.py
DISCOUNT_SQL = ("BEGIN READ ONLY;\n"
                "SELECT count(*) FROM products WHERE discount_percent IS NULL;\n"
                "COMMIT;\n")
CHANGE_SQL = ("BEGIN READ ONLY;\n"
              "SELECT extract(epoch from at), service, kind FROM change_events"
              " ORDER BY at DESC LIMIT 1;\n"
              "COMMIT;\n")
MIN_INVESTIGATE, MIN_OTHER = check.DEMO_MIN_FLASH_CALLS, 1

Row = check.Row
verdict = check.verdict


def _run(*command: str, stdin: str | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(command, input=stdin, capture_output=True, text=True, check=False,
                          timeout=60, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})


def _git(*args: str) -> subprocess.CompletedProcess:
    return _run("git", "-C", str(inject.SHOP_REPO), *args)


def shop_pods(source: check.Source) -> list[Row]:
    return [r for r in check.pods(source) if r.name == "pods shop"]


def inventory_release(source: check.Source) -> Row:
    name = "inventory image and SHA"
    logged = _git("log", "-1", "--format=%h %s", f"refs/tags/{RELEASE_TAG}", "--")
    if logged.returncode != 0 or not logged.stdout.split():
        return Row(check.FAIL, name, f"no tag {RELEASE_TAG} in ../shoplite")
    want = logged.stdout.split()[0]
    [deployment] = [d for d in source.deployments() if d["metadata"]["name"] == "inventory"]
    template = deployment["spec"]["template"]
    images = {template["spec"]["containers"][0]["image"]}
    images |= {c["image"] for p in check.batch._live(source.pods("shop"))
               if check.batch._app(p) == "inventory" for c in p["spec"]["containers"]}
    annotation = (template["metadata"].get("annotations") or {}).get("roottrace.io/commit", "")
    sha = annotation.partition(" ")[0]
    ok = (all(i == IMAGE or i.endswith("/" + IMAGE) for i in images)
          and bool(sha) and (sha.startswith(want) or want.startswith(sha)))
    return verdict(ok, name, f"{', '.join(sorted(images))} at {sha or 'no commit'} "
                             f"(want {IMAGE} at {want})")


def discounts(source: check.Source) -> Row:
    out = source.kubectl("exec", "-i", "-n", "shop", "deploy/postgres", "--", "psql", "-U",
                         "postgres", "-d", "shoplite", "-v", "ON_ERROR_STOP=1", "-q", "-A", "-t",
                         stdin=DISCOUNT_SQL).strip()
    return verdict(out == str(EMPTY_DISCOUNTS), "products with an empty discount",
                   f"{out} (want {EMPTY_DISCOUNTS}; scripts/setup_discounts.sh)")


def recent_change(now: float) -> Row:
    name = "change in the last 30 min"
    result = _run("docker", "exec", "-i", ROOTTRACE_PG, "psql", "-U", "roottrace", "-d",
                  "roottrace", "-v", "ON_ERROR_STOP=1", "-q", "-A", "-t", stdin=CHANGE_SQL)
    if result.returncode != 0:
        return Row(check.FAIL, name, f"cannot read change_events from {ROOTTRACE_PG}")
    if not result.stdout.strip():
        return Row(check.OK, name, "none recorded")
    at, service, kind = result.stdout.strip().split("|")
    age = now - float(at)
    detail = f"last: {kind} of {service or 'unknown'}, {age / 60:.0f} min ago"
    if age < QUIET_CHANGES_S:
        detail += f"; wait {(QUIET_CHANGES_S - age) / 60:.0f} min"
    return verdict(age >= QUIET_CHANGES_S, name, detail)


def shop_repository() -> Row:
    status = _git("status", "--porcelain")
    problems = []
    if status.returncode != 0:
        problems.append("not a git repository")
    elif status.stdout.strip():
        problems.append("uncommitted or untracked files")
    missing = [t for t in (RELEASE_TAG, NEXT_TAG)
               if _git("rev-parse", "-q", "--verify", f"refs/tags/{t}").returncode != 0]
    if missing:
        problems.append(f"missing tag {', '.join(missing)}")
    return verdict(not problems, "shoplite repository",
                   "; ".join(problems) or f"clean, has {RELEASE_TAG} and {NEXT_TAG}")


def test_image() -> Row:
    name, image = "code test image", os.environ.get("RT_CODE_TEST_IMAGE", "").strip()
    if not image:
        return Row(check.FAIL, name, "not set (export RT_CODE_TEST_IMAGE)")
    found = _run("docker", "image", "inspect", "--format", "{{.Id}}", image).returncode == 0
    return verdict(found, name, image if found else f"no local image {image}")


def github() -> Row:
    # git's output is never shown: the remote URL may carry a token.
    ok = _git("ls-remote", "--exit-code", "origin", "HEAD").returncode == 0
    return verdict(ok, "GitHub", "reachable (../shoplite origin)" if ok
                   else "not reachable (git -C ../shoplite ls-remote origin)")


def gemini(source: check.Source, now: float) -> list[Row]:
    limits = tomllib.loads(check.LIMITS_PATH.read_text())
    ledgers, _ = check.call_records(source)
    if not ledgers:
        return [Row(check.FAIL, f"gemini {m}", "not counted (no API, no call log)")
                for m in limits]
    _, left = check.attempts_left(ledgers, limits, now)
    investigate, _ = check.investigate_model(source, ledgers)
    rows = []
    for model, count in left.items():
        need = MIN_INVESTIGATE if model == investigate else MIN_OTHER
        rows.append(verdict(count >= need, f"gemini {model}",
                            f"{count} attempts left today (need >= {need})"))
    if investigate not in limits:
        rows.append(Row(check.FAIL, "gemini investigate model",
                        f"{investigate or 'unknown'}; export RT_MODEL_INVESTIGATE"))
    return rows


def collect(source: check.Source, now: float) -> list[Row]:
    steps = [
        ("pods shop", lambda: shop_pods(source)),
        ("inventory image and SHA", lambda: inventory_release(source)),
        ("products with an empty discount", lambda: discounts(source)),
        ("alerts firing now", lambda: check.firing(source)),
        ("change in the last 30 min", lambda: recent_change(now)),
        ("roottrace api", lambda: check.api_health(source)),
        ("worker and watcher", lambda: check.processes(source)),
        ("shoplite repository", shop_repository),
        ("code test image", test_image),
        ("GitHub", github),
        ("gemini", lambda: gemini(source, now)),
    ]
    rows: list[Row] = []
    for name, step in steps:
        try:
            result = step()
        except Exception as exc:  # noqa: BLE001 -- a failed read is a FAIL line, not a crash
            rows.append(Row(check.FAIL, name, f"not checked: {check._short(exc)}"))
            continue
        rows.extend(result if isinstance(result, list) else [result])
    return rows


def main(source: check.Source | None = None) -> int:
    source = source or check.Source()
    try:
        context = source.context()
    except (OSError, subprocess.SubprocessError):
        context = ""
    if context != inject.CONTEXT:
        print(f"check_code_demo: current kubectl context is {context or 'unset'!r}, expected "
              f"{inject.CONTEXT!r}", file=sys.stderr)
        return 1
    rows = collect(source, time.time())
    width = max(len(r.name) for r in rows)
    for row in rows:
        word = "PASS" if row.status == check.OK else "FAIL"
        print(f"{word}  {row.name:{width}}  {row.detail}")
    return 1 if any(r.status != check.OK for r in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
