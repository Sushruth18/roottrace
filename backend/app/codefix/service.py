"""Where in the code an investigation points, and the value that set it off.

Computed when asked and never stored; read only. `code_of_investigation` reads the
database, the telemetry seam (Loki, for the full log lines) and a local git clone
(`git show`, never a fetch). Nothing here names a service, a field or a file: the
settings file does (app/codefix/code_sources.toml).

Every sentence in `reason` is something a person needs to know; a response with any
is "partial". A response is "found" only when nothing is left to say.
"""

from __future__ import annotations

import re
import uuid
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.redaction import redact, redact_obj
from app.challenge.service import InvestigationNotFoundError
from app.codefix.frames import Frame, error_line, last_mapped_frame
from app.codefix.gitread import (
    CloneMissing,
    CommitMissing,
    Git,
    GitError,
    PathNotReadable,
)
from app.codefix.release import Rollout, pick_release, rollout_from_row
from app.codefix.schemas import (
    CodeChange,
    CodeLocation,
    CodeLog,
    CodeResponse,
    CodeTrigger,
    SnippetLine,
)
from app.codefix.sources import CodeSources, ServiceSource
from app.codefix.trigger import find_trigger
from app.db.models import ChangeEvent, EvidenceItem, Hypothesis, Investigation
from app.telemetry.errors import TelemetryMissing
from app.telemetry.loki import parse_shoplite_line
from app.telemetry.models import LogEntry, ShopLiteLine
from app.telemetry.source import TelemetrySource

FAILING_LIMIT = 500  # newest failing lines kept
# Newest working lines kept. A separate query, so busy traffic cannot push the
# failures out of the answer.
WORKING_LIMIT = 2000
TRACEBACK_CHARS = 4000  # of the shown traceback, its end
BELOW_WARNING = ("DEBUG", "INFO", "NOTSET", "TRACE")
SNIPPET_BEFORE, SNIPPET_AFTER = 3, 2

# Absolute paths in a message: in quotes (may hold spaces), then bare. Relative paths,
# web addresses and API paths ("GET /loki/...") are left alone.
_QUOTED_PATH = re.compile(r"(?P<q>['\"])/(?!/)(?P<path>[^'\"\n]*)(?P=q)")
_BARE_PATH = re.compile(
    r"(?:file://|(?<![\w.~/-])(?<!GET ))/(?!/)(?P<path>[^\s'\":;,()]+)"
)

_SERVICE_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,62}")
_VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,63}")


def code_of_investigation(
    session: Session,
    investigation_id: uuid.UUID,
    source: TelemetrySource,
    sources: CodeSources,
) -> CodeResponse:
    """Read only. Raises InvestigationNotFoundError."""
    investigation = session.get(Investigation, investigation_id)
    if investigation is None:
        raise InvestigationNotFoundError(str(investigation_id))
    top = session.scalars(
        select(Hypothesis).where(
            Hypothesis.investigation_id == investigation_id, Hypothesis.rank == 1
        )
    ).one_or_none()
    response = _build(session, investigation, top, source, sources)
    if response.reason:
        entry = sources.get(response.service) if response.service else None
        response.reason = _without_paths(response.reason, entry)
    # Everything above compared raw text; only now is the answer redacted.
    return CodeResponse.model_validate(redact_obj(response.model_dump()))


def _without_paths(text: str, entry: ServiceSource | None) -> str:
    """The text with no absolute path of this machine: the clone by its label, any
    other path by its last part."""

    def last_part(match: re.Match[str]) -> str:
        quote = match.groupdict().get("q") or ""
        name = match["path"].rstrip("/").rpartition("/")[2] or "a local path"
        return f"{quote}{name}{quote}"

    if entry is not None:
        text = text.replace(str(entry.clone), entry.clone_label)
    return _BARE_PATH.sub(last_part, _QUOTED_PATH.sub(last_part, text))


def _unavailable(reason: str, service: str | None = None) -> CodeResponse:
    return CodeResponse(
        status="unavailable",
        reason=reason,
        service=service,
        change=None,
        location=None,
        trigger=None,
    )


def _build(
    session: Session,
    investigation: Investigation,
    top: Hypothesis | None,
    source: TelemetrySource,
    sources: CodeSources,
) -> CodeResponse:
    if top is None:
        return _unavailable("this investigation has no ranked hypothesis")
    service = top.service
    start, end = investigation.window_start, investigation.window_end
    if start is None or end is None:
        return _unavailable("the investigation has no time window", service)

    rows = rollout_rows(session, service, start, end)
    if not rows:
        return _unavailable(
            f"no rollout of {service} in the investigation window", service
        )
    rollouts = [r for r in map(rollout_from_row, rows) if r is not None]
    if not rollouts:
        return _unavailable(
            f"the rollouts of {service} in the window carry no usable commit", service
        )

    entry = sources.get(service)
    git = Git(entry.clone, entry.readable) if entry else None
    release = pick_release(rollouts, git.is_rollback if git else _cannot_tell)
    if release is None:
        return _unavailable(
            f"every rollout of {service} in the window was a rollback or changed no code",
            service,
        )

    notes: list[str] = []
    if entry is None or git is None:
        notes.append(f"no code access is set up for {service}")
        return _answer(service, _change(release, None, None, notes), None, None, notes)

    commits = _check_commits(git, entry, release, notes)
    change = _change(release, git if commits.new_ok else None, commits.old, notes)
    if not commits.new_ok:
        return _answer(service, change, None, None, notes)
    location, trigger = _locate(
        session, investigation, service, release, commits.old, git, entry, source, notes
    )
    return _answer(service, change, location, trigger, notes)


def rollout_rows(
    session: Session, service: str, start: datetime, end: datetime
) -> list[ChangeEvent]:
    """The rollouts of a service in a window: what a release is picked from."""
    return list(
        session.scalars(
            select(ChangeEvent)
            .where(
                ChangeEvent.service == service,
                ChangeEvent.kind == "rollout",
                ChangeEvent.at >= start,
                ChangeEvent.at <= end,
            )
            .order_by(ChangeEvent.at, ChangeEvent.id)
        )
    )


def _cannot_tell(old: str, new: str) -> bool | None:
    return None


def _answer(
    service: str,
    change: CodeChange,
    location: CodeLocation | None,
    trigger: CodeTrigger | None,
    notes: list[str],
) -> CodeResponse:
    found = not notes and location is not None and trigger is not None
    return CodeResponse(
        status="found" if found else "partial",
        reason=None if found else "; ".join(notes) or "the code could not be located",
        service=service,
        change=change,
        location=location,
        trigger=trigger,
    )


# -- the release and its commits ---------------------------------------------


@dataclass(frozen=True)
class _Commits:
    new_ok: bool  # the clone and the release's commit can be read
    old: str | None  # the earlier commit, when it can be used


def _fetch_hint(sha: str, entry: ServiceSource) -> str:
    return (
        f"commit {sha} is not in the clone {entry.clone_label}; run `git fetch` "
        "there to get it (RootTrace never fetches)"
    )


def _check_commits(
    git: Git, entry: ServiceSource, release: Rollout, notes: list[str]
) -> _Commits:
    try:
        git.resolve(release.new)
    except CloneMissing:
        notes.append(
            f"the clone {entry.clone_label} was not found, so no code can be read"
        )
        return _Commits(False, None)
    except CommitMissing:
        notes.append(_fetch_hint(release.new, entry))
        return _Commits(False, None)
    except GitError as exc:
        notes.append(f"git could not read the clone {entry.clone_label}: {exc}")
        return _Commits(False, None)
    if release.old is None:
        notes.append("the release records no earlier commit to compare with")
        return _Commits(True, None)
    try:
        git.resolve(release.old)
    except CommitMissing:
        notes.append(_fetch_hint(release.old, entry))
        return _Commits(True, None)
    except GitError as exc:
        notes.append(f"git could not read commit {release.old}: {exc}")
        return _Commits(True, None)
    return _Commits(True, release.old)


def _change(
    release: Rollout, git: Git | None, old: str | None, notes: list[str]
) -> CodeChange:
    """`git` is None when nothing can be read: the author and the list stay empty."""
    author = None
    removed: list[str] = []
    message = release.message
    if git is not None:
        try:
            author = git.author(release.new)
            message = message or git.subject(release.new)
            if old is not None:
                removed = git.subjects(old, release.new)
        except GitError as exc:
            notes.append(f"git could not read the release: {exc}")
    return CodeChange(
        old_commit=release.old,
        new_commit=release.new,
        message=message,
        author=author,
        removed_by_rollback=removed,
    )


# -- the failing line and what sets it off ------------------------------------


def _logql(service: str, version: str, failing: bool) -> str:
    base = f'{{service_name="{service}"}} | json | version="{version}"'
    if failing:
        return base + ' | exception != ""'
    return base + ' | exception = "" | level=~"' + "|".join(BELOW_WARNING) + '"'


def _lines(entries: list[LogEntry], service: str, version: str) -> list[ShopLiteLine]:
    """Parsed lines of this service and version; anything else the store sent is dropped."""
    out = []
    for entry in entries:
        line = parse_shoplite_line(entry.line)
        if line is not None and line.service == service and line.version == version:
            out.append(line)
    return out


def _fetch(
    source: TelemetrySource,
    logql: str,
    window: tuple[datetime, datetime],
    limit: int,
    what: str,
    notes: list[str],
) -> list[LogEntry] | None:
    answer = source.loki_query_range(logql, window[0], window[1], limit, "backward")
    if isinstance(answer, TelemetryMissing):
        notes.append(f"the {what} are unavailable: {answer.reason}")
        return None
    return answer


def _locate(
    session: Session,
    investigation: Investigation,
    service: str,
    release: Rollout,
    old: str | None,
    git: Git,
    entry: ServiceSource,
    source: TelemetrySource,
    notes: list[str],
) -> tuple[CodeLocation | None, CodeTrigger | None]:
    version = release.version
    if (
        version is None
        or not _VERSION.fullmatch(version)
        or not _SERVICE_NAME.fullmatch(service)
    ):
        notes.append(
            "the release has no usable version in its image tag, so its log lines "
            "cannot be told apart from other versions"
        )
        return None, None
    window = (investigation.window_start, investigation.window_end)

    raw = _fetch(
        source,
        _logql(service, version, True),
        window,
        FAILING_LIMIT,
        "failing log lines",
        notes,
    )
    if raw is None:
        return None, None
    failing_all = [
        line
        for line in _lines(raw, service, version)
        if isinstance(line.extras.get("exception"), str) and line.extras["exception"]
    ]
    if not failing_all:
        notes.append(
            f"no log line with a traceback was found for {service} {version} in the "
            "window; the logs may have expired"
        )
        return None, None

    # Failing lines are those whose traceback ends at the reported line: the most
    # common last frame inside a mapped file.
    line_exists = _line_checker(git, release.new)
    groups: dict[tuple[str, int], list[tuple[ShopLiteLine, Frame]]] = {}
    for line in failing_all:
        found = last_mapped_frame(line.extras["exception"], entry.files, line_exists)
        if found is not None:
            frame, mapped = found
            groups.setdefault((mapped.path, frame.line), []).append((line, frame))
    if not groups:
        notes.append(
            f"none of the {len(failing_all)} tracebacks has a usable line in a "
            "file this service may be read from"
        )
        return None, None
    path, number = min(groups, key=lambda k: (-len(groups[k]), k))
    members = groups[(path, number)]
    frame = members[0][1]
    code_text = next((f.code for _, f in members if f.code), None)
    errors = Counter(error_line(line.extras["exception"]) for line, _ in members)
    error = min(errors.items(), key=lambda kv: (-kv[1], kv[0]))[0]

    lines, code_at = _read_line(git, release.new, path, number, notes)
    confirmed = (
        code_text is not None
        and code_at is not None
        and code_text.strip() == code_at.strip()
    )
    if not confirmed:
        if code_text is None:
            notes.append(
                f"the traceback does not show the code of line {number} of {path}"
            )
        elif code_at is None:
            notes.append(f"line {number} of {path} does not exist at {release.new}")
        else:
            notes.append(
                f"the code in the traceback does not match line {number} of {path} "
                f"at {release.new}"
            )

    added = False
    if old is not None:
        try:
            added = git.line_added(old, release.new, path, number)
        except GitError as exc:
            notes.append(
                f"git could not tell whether the release added line {number}: {exc}"
            )
    else:
        notes.append(f"it cannot be said whether the release added line {number}")

    location = CodeLocation(
        path=path,
        function=frame.function,
        line=number,
        error=error,
        evidence_id=_evidence_id(session, investigation, service, members),
        line_confirmed=confirmed,
        added_by_release=added,
        snippet=_snippet(lines, number, code_text),
        log=_log([line for line, _ in members], len(failing_all)),
    )

    working_raw = _fetch(
        source,
        _logql(service, version, False),
        window,
        WORKING_LIMIT,
        "working log lines",
        notes,
    )
    if working_raw is None:
        return location, None
    working = [
        line
        for line in _lines(working_raw, service, version)
        if not line.extras.get("exception")
        and (line.level or "").upper() in BELOW_WARNING
    ]
    if not working:
        notes.append(
            "no working log lines of this version were found to compare with; "
            "the logs may have expired"
        )
        return location, None
    trigger, why = find_trigger(
        [line.extras for line, _ in members],
        [line.extras for line in working],
        code_at or code_text or "",
    )
    if trigger is None and why:
        notes.append(why)
    return location, trigger


def _log(members: list[ShopLiteLine], tracebacks_total: int) -> CodeLog:
    """The newest of the lines that end at the reported line."""
    newest = max(members, key=lambda line: line.ts or datetime.min.replace(tzinfo=UTC))
    # Redacted before the cut, so that the cut cannot part a secret from its key.
    traceback = redact(newest.extras["exception"]).text[-TRACEBACK_CHARS:]
    return CodeLog(
        at=newest.ts.isoformat() if newest.ts else None,
        message=newest.message,
        trace_id=newest.trace_id,
        traceback=traceback,
        ending_here=len(members),
        tracebacks_total=tracebacks_total,
    )


def _line_checker(git: Git, sha: str) -> Callable[[str, int], bool]:
    """Whether a mapped file has a line at the commit; each file is read once. True when
    the file cannot be read: `_read_line` then says why."""
    lengths: dict[str, int | None] = {}

    def exists(path: str, number: int) -> bool:
        if path not in lengths:
            try:
                lengths[path] = len(git.show_file(sha, path).splitlines())
            except GitError:
                lengths[path] = None
        length = lengths[path]
        return length is None or 1 <= number <= length

    return exists


def _read_line(
    git: Git, sha: str, path: str, number: int, notes: list[str]
) -> tuple[list[str] | None, str | None]:
    """The file's lines at the commit, and line `number` of them."""
    try:
        lines = git.show_file(sha, path).splitlines()
    except PathNotReadable as exc:
        notes.append(str(exc))
        return None, None
    except GitError as exc:
        notes.append(f"git could not read {path} at {sha}: {exc}")
        return None, None
    return lines, (lines[number - 1] if 1 <= number <= len(lines) else None)


def _snippet(
    lines: list[str] | None, number: int, code_text: str | None
) -> list[SnippetLine]:
    if lines is None or not 1 <= number <= len(lines):
        return (
            [SnippetLine(n=number, text=code_text, failing=True)] if code_text else []
        )
    first = max(1, number - SNIPPET_BEFORE)
    last = min(len(lines), number + SNIPPET_AFTER)
    return [
        SnippetLine(n=i, text=lines[i - 1], failing=i == number)
        for i in range(first, last + 1)
    ]


def _evidence_id(
    session: Session,
    investigation: Investigation,
    service: str,
    members: list[tuple[ShopLiteLine, Frame]],
) -> str | None:
    """The stored log-cluster evidence whose example is one of these failing lines."""
    traces = {line.trace_id for line, _ in members if line.trace_id}
    messages = {line.message for line, _ in members}
    items = session.scalars(
        select(EvidenceItem)
        .where(
            EvidenceItem.investigation_id == investigation.id,
            EvidenceItem.type == "log_cluster",
            EvidenceItem.service == service,
        )
        .order_by(EvidenceItem.id)
    )
    for item in items:
        examples: Any = ((item.summary or {}).get("data") or {}).get("examples") or []
        for example in examples:
            if example.get("trace_id") in traces or example.get("line") in messages:
                return item.id
    return None
