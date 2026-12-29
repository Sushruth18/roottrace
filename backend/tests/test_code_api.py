"""GET /api/investigations/{id}/code on the throwaway database: stored change rows and
log lines, a temporary git repo, no cluster."""

from __future__ import annotations

import re
import uuid
from datetime import timedelta

import pytest
from codefix_support import (
    ERROR,
    FILE,
    SERVICE,
    T0,
    T1,
    FakeLoki,
    Repo,
    failing_entries,
    log_entry,
    source_text,
    three_commit_repo,
    traceback_text,
    working_entries,
    write_sources,
)
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.api import code as code_api
from app.challenge.service import InvestigationNotFoundError
from app.codefix.gitread import Git, GitError
from app.codefix.schemas import CodeResponse
from app.codefix.service import code_of_investigation
from app.codefix.sources import load_sources
from app.db.models import (
    Base,
    ChangeEvent,
    EvidenceItem,
    Hypothesis,
    Incident,
    Investigation,
)
from app.db.seed import seed_services
from app.main import create_app
from app.telemetry.k8s import COMMIT_ANNOTATION

MESSAGE = "quote: apply rates"


def rollout_row(minute, old, new, *, version="2.0.0", note=MESSAGE, at=None):
    return ChangeEvent(
        service=SERVICE,
        kind="rollout",
        at=at or T0 + timedelta(minutes=minute),
        old={
            "images": {SERVICE: f"shoplite:{SERVICE}-1.0.0"},
            "annotations": {COMMIT_ANNOTATION: f"{old} earlier"},
        },
        new={
            "images": {SERVICE: f"shoplite:{SERVICE}-{version}"},
            "annotations": {COMMIT_ANNOTATION: f"{new} {note}"},
        },
        commit=f"{new} {note}",
        object_kind="Deployment",
        object_name=SERVICE,
    )


def store(sessions, rows=(), *, answer=SERVICE, evidence=(), window=(T0, T1)) -> str:
    with sessions.begin() as session:
        seed_services(session)
        incident = Incident(id="INC-0001", title="t", severity="critical")
        session.add(incident)
        session.flush()
        inv = Investigation(
            incident_id=incident.id,
            status="done",
            window_start=window[0],
            window_end=window[1],
        )
        session.add(inv)
        session.flush()
        if answer:
            session.add(
                Hypothesis(
                    investigation_id=inv.id,
                    rank=1,
                    service=answer,
                    category="deployment_regression",
                    mechanism="m",
                )
            )
        for row in rows:
            session.add(row)
        for eid, summary in evidence:
            session.add(
                EvidenceItem(
                    investigation_id=inv.id,
                    id=eid,
                    type="log_cluster",
                    service=SERVICE,
                    summary=summary,
                )
            )
        return str(inv.id)


@pytest.fixture
def world(tmp_path):
    repo, c1, c2, c3 = three_commit_repo(tmp_path / "clone")
    settings = write_sources(tmp_path, repo.path)
    return {
        "repo": repo,
        "c1": c1,
        "c2": c2,
        "c3": c3,
        "settings": settings,
        "dir": tmp_path,
    }


def ask(sessions, inv, loki, settings) -> CodeResponse:
    with sessions() as session:
        return code_of_investigation(
            session, uuid.UUID(inv), loki, load_sources(settings)
        )


def good(world, sessions, loki=None, rows=None, **kw):
    rows = rows or [rollout_row(5, world["c1"], world["c3"])]
    inv = store(sessions, rows, **kw)
    loki = loki or FakeLoki(failing_entries(), working_entries())
    return ask(sessions, inv, loki, world["settings"]), loki


# --- the whole answer --------------------------------------------------------


def test_a_failing_line_an_empty_value_and_the_release_behind_it(world, sessions):
    evidence = [
        (
            "E-L-001",
            {
                "text": "Template 'quote failed'",
                "data": {
                    "examples": [{"line": "quote failed", "trace_id": f"{0:032x}"}]
                },
            },
        )
    ]
    got, _ = good(world, sessions, evidence=evidence)
    assert got.status == "found" and got.reason is None
    assert got.service == SERVICE
    assert got.change.model_dump() == {
        "old_commit": world["c1"],
        "new_commit": world["c3"],
        "message": MESSAGE,
        "author": "Grace Dev",
        "removed_by_rollback": ["quote: apply rates", "quote: add a note"],
    }
    loc = got.location
    assert (loc.path, loc.function, loc.line) == (FILE, "quote", 6)
    assert loc.error == ERROR and loc.evidence_id == "E-L-001"
    assert loc.line_confirmed is True and loc.added_by_release is True
    assert [(s.n, s.failing) for s in loc.snippet if s.failing] == [(6, True)]
    assert [s.n for s in loc.snippet] == [3, 4, 5, 6, 7]
    failing_line = next(s for s in loc.snippet if s.failing)
    assert failing_line.text == "    return base - base * rate // scale"
    trig = got.trigger
    assert (trig.field, trig.value, trig.shown_as) == ("rate", None, "empty")
    assert (trig.failing_with_value, trig.failing_total) == (8, 8)
    assert (trig.working_with_value, trig.working_total) == (0, 10)
    assert trig.example_field == "item" and trig.examples_total == 8
    assert trig.examples == [f"A-{i}" for i in range(8)]


def test_a_wrong_number(world, sessions):
    loki = FakeLoki(failing_entries(rate=250), working_entries())
    got, _ = good(world, sessions, loki)
    assert (got.trigger.value, got.trigger.shown_as) == (250, "250")


def test_the_two_queries_are_separate_bounded_and_for_this_service_version_and_window(
    world, sessions
):
    _, loki = good(world, sessions)
    assert len(loki.calls) == 2
    failing, working = sorted(
        loki.calls, key=lambda c: "exception !=" not in c["logql"]
    )
    for call in loki.calls:
        assert SERVICE in call["logql"] and "2.0.0" in call["logql"]
        assert 1 <= call["limit"] <= 5000
        assert (call["start"], call["end"]) == (T0, T1)
    assert "exception !=" in failing["logql"] and "exception !=" not in working["logql"]


def test_other_versions_other_services_and_other_failures_are_left_out(world, sessions):
    failing = (
        failing_entries()
        + [
            log_entry(
                "ERROR",
                "x",
                exception=traceback_text(),
                version="1.0.0",
                rate=7,
                item="old",
            )
        ]
        * 3
        + [
            log_entry(
                "ERROR",
                "x",
                exception=traceback_text(),
                service="gateway",
                rate=7,
                item="other",
            )
        ]
        * 3
        + [
            log_entry(
                "ERROR",
                "x",
                exception=traceback_text(line=5, code="scale = 100"),
                rate=5,
                item="E",
            )
        ]
        * 3
    )
    got, _ = good(world, sessions, FakeLoki(failing, working_entries()))
    assert got.trigger.failing_total == 8  # only those that end at the reported line


def test_working_lines_have_no_exception_and_are_below_warning(world, sessions):
    working = working_entries() + [
        log_entry("WARNING", "w", rate=None, item="W"),
        log_entry("ERROR", "e", rate=None, item="E"),
        log_entry(
            "INFO",
            "i",
            exception=traceback_text(line=5, code="scale = 100"),
            rate=None,
            item="X",
        ),
    ]
    got, _ = good(world, sessions, FakeLoki(failing_entries(), working))
    assert got.trigger is not None and got.trigger.working_total == 10


def test_working_lines_without_the_field_are_not_null(world, sessions):
    working = working_entries(5) + [
        log_entry("INFO", "i", item=f"N-{i}") for i in range(20)
    ]
    got, _ = good(world, sessions, FakeLoki(failing_entries(), working))
    assert got.trigger.working_total == 5


# --- what can be missing -----------------------------------------------------


def test_no_common_value_keeps_the_line_and_says_so(world, sessions):
    failing = [
        log_entry("ERROR", "x", exception=traceback_text(), rate=i, item=f"A-{i}")
        for i in range(8)
    ]
    got, _ = good(world, sessions, FakeLoki(failing, working_entries()))
    assert got.status == "partial" and got.trigger is None
    assert got.location.line == 6 and "no field" in got.reason


def test_no_traceback(world, sessions):
    failing = [log_entry("ERROR", "x", rate=None, item=f"A-{i}") for i in range(8)]
    got, _ = good(world, sessions, FakeLoki(failing, working_entries()))
    assert got.status == "partial" and got.location is None and got.trigger is None
    assert got.change.new_commit == world["c3"] and got.reason


def test_a_traceback_outside_every_mapped_file(world, sessions):
    failing = [
        log_entry(
            "ERROR", "x", exception=traceback_text(path="/lib/else.py"), rate=None
        )
        for _ in range(8)
    ]
    got, _ = good(world, sessions, FakeLoki(failing, working_entries()))
    assert got.status == "partial" and got.location is None and got.reason


def test_a_line_that_does_not_match_is_returned_unconfirmed(world, sessions):
    failing = [
        log_entry(
            "ERROR",
            "x",
            exception=traceback_text(code="return something_else"),
            rate=None,
            item=f"A-{i}",
        )
        for i in range(8)
    ]
    got, _ = good(world, sessions, FakeLoki(failing, working_entries()))
    assert got.status == "partial"
    assert got.location.line == 6 and got.location.line_confirmed is False
    assert "does not" in got.reason and "6" in got.reason


def test_logs_that_have_expired(world, sessions):
    got, _ = good(world, sessions, FakeLoki([], []))
    assert got.status == "partial" and got.location is None and got.trigger is None
    assert "expired" in got.reason
    assert got.change is not None and got.change.new_commit == world["c3"]


def test_logs_that_the_source_cannot_give(world, sessions):
    got, _ = good(world, sessions, FakeLoki(missing="not recorded in bundle r-1"))
    assert got.status == "partial" and "not recorded in bundle r-1" in got.reason


def test_no_working_lines(world, sessions):
    got, _ = good(world, sessions, FakeLoki(failing_entries(), []))
    assert got.status == "partial" and got.location is not None and got.trigger is None


def test_an_unmapped_service(world, sessions):
    settings = write_sources(world["dir"], world["repo"].path, service="gateway")
    inv = store(sessions, [rollout_row(5, world["c1"], world["c3"])])
    loki = FakeLoki(failing_entries(), working_entries())
    got = ask(sessions, inv, loki, settings)
    assert got.status == "partial" and got.service == SERVICE
    assert got.location is None and got.trigger is None
    assert "no code access" in got.reason
    assert got.change.new_commit == world["c3"] and got.change.author is None
    assert got.change.removed_by_rollback == []
    assert loki.calls == []


def test_a_bad_sha_in_the_annotation(world, sessions):
    row = rollout_row(5, world["c1"], "zzzzzzz")
    inv = store(sessions, [row])
    got = ask(sessions, inv, FakeLoki(), world["settings"])
    assert got.status == "unavailable" and got.service == SERVICE
    assert got.change is None and got.reason


def test_a_missing_clone(world, sessions):
    settings = write_sources(world["dir"], world["dir"] / "nowhere")
    inv = store(sessions, [rollout_row(5, world["c1"], world["c3"])])
    loki = FakeLoki(failing_entries(), working_entries())
    got = ask(sessions, inv, loki, settings)
    assert got.status == "partial" and "nowhere" in got.reason and "clone" in got.reason
    assert got.change.new_commit == world["c3"] and got.change.message == MESSAGE
    assert got.change.author is None and got.change.removed_by_rollback == []
    assert got.location is None and loki.calls == []


def test_a_commit_that_is_not_in_the_clone_suggests_a_fetch(world, sessions):
    inv = store(sessions, [rollout_row(5, world["c1"], "abcdef1234567")])
    got = ask(
        sessions, inv, FakeLoki(failing_entries(), working_entries()), world["settings"]
    )
    assert got.status == "partial" and "abcdef1234567" in got.reason
    assert "git fetch" in got.reason and got.location is None
    assert got.change.new_commit == "abcdef1234567"


def test_a_line_not_added_by_the_release(world, sessions):
    failing = [
        log_entry(
            "ERROR",
            "x",
            exception=traceback_text(line=5, code="scale = 100"),
            rate=None,
            item=f"A-{i}",
        )
        for i in range(8)
    ]
    got, _ = good(world, sessions, FakeLoki(failing, working_entries()))
    assert got.location.line == 5 and got.location.line_confirmed is True
    assert got.location.added_by_release is False


# --- the log that points to the line -----------------------------------------


def _failed(minute, *, text=None, trace="a", message="quote failed", item="A"):
    return log_entry(
        "ERROR",
        message,
        exception=text or traceback_text(),
        trace_id=trace * 32,
        minute=minute,
        rate=None,
        item=item,
    )


def test_the_log_is_the_newest_failing_line_that_ends_at_the_reported_line(
    world, sessions
):
    elsewhere = _failed(
        50, text=traceback_text(line=5, code="scale = 100"), trace="e", item="E"
    )
    failing = [elsewhere] + [
        _failed(m, trace=t, message=f"failed at {m}", item=t)
        for m, t in ((11, "a"), (30, "b"), (12, "c"))
    ]
    got, loki = good(world, sessions, FakeLoki(failing, working_entries()))
    assert got.location.log.model_dump() == {
        "at": "2026-12-01T10:30:00+00:00",
        "message": "failed at 30",
        "trace_id": "b" * 32,
        "traceback": traceback_text(),
        "ending_here": 3,
        "tracebacks_total": 4,
    }
    assert len(loki.calls) == 2  # no query of its own


def test_a_long_traceback_keeps_its_end_and_is_redacted(world, sessions):
    text = "password=hunter2\n" + "x" * 5000 + "\n" + traceback_text()
    got, _ = good(world, sessions, FakeLoki([_failed(1, text=text)], working_entries()))
    traceback = got.location.log.traceback
    assert len(traceback) == 4000 and traceback.endswith(traceback_text())
    assert "hunter2" not in got.model_dump_json()


def test_a_secret_cut_by_the_cap_is_redacted_first(world, sessions):
    # The cap would fall between the key and its value: redacting after it would miss.
    tail = "\n" + traceback_text()
    text = "password=hunter2secret" + "x" * (4000 - len(tail) - 10) + tail
    got, _ = good(world, sessions, FakeLoki([_failed(1, text=text)], working_entries()))
    assert "ter2secret" not in got.location.log.traceback


def test_the_log_message_and_traceback_are_redacted(world, sessions):
    text = traceback_text(error="ValueError: token=hunter2")
    failing = [_failed(1, text=text, message="refused password=hunter2")]
    got, _ = good(world, sessions, FakeLoki(failing, working_entries()))
    assert "REDACTED" in got.location.log.message
    assert "REDACTED" in got.location.log.traceback
    assert "hunter2" not in got.model_dump_json()


# --- which release -----------------------------------------------------------


def test_a_b_a_b_picks_the_last_release(world, sessions):
    c1, c3 = world["c1"], world["c3"]
    rows = [
        rollout_row(1, c1, c3),
        rollout_row(2, c3, c1, note="back"),
        rollout_row(3, c1, c3, note="again"),
    ]
    got, _ = good(world, sessions, rows=rows)
    assert got.change.message == "again" and got.change.old_commit == c1


def test_after_a_rollback_the_bad_release_is_still_chosen(world, sessions):
    c1, c3 = world["c1"], world["c3"]
    rows = [
        rollout_row(1, c1, c3, note="the bad one"),
        rollout_row(2, c3, c1, note="rollback"),
    ]
    got, _ = good(world, sessions, rows=rows)
    assert got.change.message == "the bad one" and got.change.new_commit == c3


def test_without_a_clone_the_window_rule_still_skips_the_rollback(world, sessions):
    settings = write_sources(world["dir"], world["dir"] / "nowhere")
    a, b = "a" * 7, "b" * 7
    inv = store(
        sessions, [rollout_row(1, a, b, note="bad"), rollout_row(2, b, a, note="back")]
    )
    got = ask(sessions, inv, FakeLoki(), settings)
    assert got.change.message == "bad"


def test_a_rollout_outside_the_window_is_ignored(world, sessions):
    late = rollout_row(0, world["c1"], world["c3"], at=T1 + timedelta(minutes=1))
    inv = store(sessions, [late])
    got = ask(sessions, inv, FakeLoki(), world["settings"])
    assert got.status == "unavailable" and got.change is None and got.service == SERVICE


def test_only_rollouts_of_the_ranked_service_count(world, sessions):
    other = rollout_row(5, world["c1"], world["c3"])
    other.service = "gateway"
    inv = store(sessions, [other])
    assert ask(sessions, inv, FakeLoki(), world["settings"]).status == "unavailable"


def test_no_ranked_hypothesis(world, sessions):
    inv = store(sessions, [rollout_row(5, world["c1"], world["c3"])], answer=None)
    got = ask(sessions, inv, FakeLoki(), world["settings"])
    assert got.status == "unavailable" and got.service is None and got.reason


def test_an_unknown_investigation(world, sessions):
    with pytest.raises(InvestigationNotFoundError):
        ask(sessions, str(uuid.uuid4()), FakeLoki(), world["settings"])


# --- redaction ---------------------------------------------------------------


def test_the_code_is_compared_before_redaction_and_the_answer_is_redacted(
    tmp_path, sessions
):
    secret = "  # ops@example.test"
    repo = Repo(tmp_path / "clone")
    c1 = repo.commit({FILE: source_text("    return base\n")}, "first")
    c2 = repo.commit(
        {FILE: source_text("    return base - base * rate // scale" + secret + "\n")},
        "mail ops@example.test about rates",
        author="Grace Dev",
    )
    code = "return base - base * rate // scale" + secret
    failing = [
        log_entry(
            "ERROR", "x", exception=traceback_text(code=code), rate=None, item=f"A-{i}"
        )
        for i in range(8)
    ]
    inv = store(sessions, [rollout_row(5, c1, c2)])
    got = ask(
        sessions,
        inv,
        FakeLoki(failing, working_entries()),
        write_sources(tmp_path, repo.path),
    )
    assert got.location.line_confirmed is True  # equal as written, before redaction
    text = got.model_dump_json()
    assert "ops@example.test" not in text and "REDACTED" in text
    assert got.change.new_commit == c2  # identifiers are intact


def test_a_secret_field_never_reaches_the_answer(world, sessions):
    failing = failing_entries(rate=10, password="hunter2")
    working = working_entries(password="other")
    got, _ = good(world, sessions, FakeLoki(failing, working))
    assert got.status == "partial" and got.trigger is None
    assert "hunter2" not in got.model_dump_json()


def test_a_secret_value_under_a_harmless_field_is_redacted(tmp_path, sessions):
    secret = "hunter2"
    code = f"return base * rate  # password={secret}"
    repo = Repo(tmp_path / "clone")
    c1 = repo.commit({FILE: source_text("    return base\n")}, "first")
    c2 = repo.commit({FILE: source_text(f"    {code}\n")}, "second")
    failing = [
        log_entry(
            "ERROR",
            "x",
            exception=traceback_text(code=code, error=f"ValueError: token={secret}"),
            rate=f"password={secret}",
            item=f"api_key={secret}{i}",
        )
        for i in range(8)
    ]
    inv = store(sessions, [rollout_row(5, c1, c2)])
    settings = write_sources(tmp_path, repo.path)
    got = ask(sessions, inv, FakeLoki(failing, working_entries()), settings)
    assert got.trigger.field == "rate" and got.trigger.example_field == "item"
    failing_line = next(s.text for s in got.location.snippet if s.failing)
    for text in (
        got.trigger.value,
        got.trigger.shown_as,
        *got.trigger.examples,
        got.location.error,
        failing_line,
    ):
        assert "REDACTED" in text
    assert secret not in got.model_dump_json()


def test_a_secret_in_the_reason_is_redacted(world, sessions):
    got, _ = good(world, sessions, FakeLoki(missing="refused password=hunter2"))
    assert "REDACTED" in got.reason and "hunter2" not in got.reason


def test_the_reason_never_shows_an_absolute_path(world, sessions, monkeypatch):
    clone, settings = world["repo"].path, world["settings"]
    inv = store(sessions, [rollout_row(5, world["c1"], world["c3"])])
    reasons = []

    # The settings name a clone that is not there, by its absolute path.
    gone = write_sources(world["dir"], world["dir"] / "nowhere")
    reasons.append(ask(sessions, inv, FakeLoki(), gone).reason)
    # A relative name is shown as it is written.
    relative = write_sources(world["dir"], "../no-such-clone-here")
    reasons.append(ask(sessions, inv, FakeLoki(), relative).reason)
    settings = write_sources(world["dir"], clone)
    # The telemetry source could not open its file.
    for missing in (
        "[Errno 2] No such file or directory: '/Users/ada/My Files/b/r-1.json.gz'",
        "/Users/ada/bundles/r-1.json.gz is not a complete bundle",
        "cannot read:/Users/ada/bundles/r-1.json.gz",
    ):
        reasons.append(ask(sessions, inv, FakeLoki(missing=missing), settings).reason)

    # Git names folders in what it prints.
    def broken(self, sha):
        raise GitError(f"fatal: bad object in '{self.clone}/.git/objects'")

    monkeypatch.setattr(Git, "resolve", broken)
    reasons.append(ask(sessions, inv, FakeLoki(), settings).reason)

    for reason in reasons:
        assert str(clone.parent) not in reason and "/Users/" not in reason
        assert not re.search(r"(?<![\w.~/-])/[^\s/]", reason), reason
    assert "the clone nowhere was not found" in reasons[0]
    assert "../no-such-clone-here" in reasons[1]
    assert all("r-1.json.gz" in reason for reason in reasons[2:5])
    assert "fatal: bad object" in reasons[5]


# --- line numbers that cannot be right ---------------------------------------

BAD_LINES = ["9" * 5000, "0", "8", "9999999"]  # the file has 7 lines


@pytest.mark.parametrize("line", BAD_LINES)
def test_a_line_number_that_cannot_be_right_gives_partial_not_a_500(
    client, world, sessions, line
):
    failing = [
        log_entry("ERROR", "x", exception=traceback_text(line=line), rate=None)
        for _ in range(8)
    ]
    client.app.dependency_overrides[code_api.get_code_telemetry] = lambda: FakeLoki(
        failing, working_entries()
    )
    inv = store(sessions, [rollout_row(5, world["c1"], world["c3"])])
    got = client.get(f"/api/investigations/{inv}/code")
    assert got.status_code == 200
    body = CodeResponse.model_validate(got.json())
    assert body.status == "partial" and body.reason
    assert body.location is None and body.trigger is None


@pytest.mark.parametrize("line", BAD_LINES)
def test_a_bad_line_number_falls_back_to_the_usable_frame(world, sessions, line):
    text = traceback_text() + "\n" + traceback_text(line=line)
    failing = [
        log_entry("ERROR", "x", exception=text, rate=None, item=f"A-{i}")
        for i in range(8)
    ]
    got, _ = good(world, sessions, FakeLoki(failing, working_entries()))
    assert got.status == "found" and got.location.line == 6


# --- the wrong repository ----------------------------------------------------


def test_a_plain_folder_inside_another_repo_is_a_missing_clone(world, sessions):
    inside = world["repo"].path / "plain"
    inside.mkdir()
    settings = write_sources(world["dir"], inside)
    inv = store(sessions, [rollout_row(5, world["c1"], world["c3"])])
    loki = FakeLoki(failing_entries(), working_entries())
    got = ask(sessions, inv, loki, settings)
    assert got.status == "partial" and "was not found" in got.reason
    assert got.location is None and got.change.author is None and loki.calls == []


# --- the route ---------------------------------------------------------------


@pytest.fixture
def client(sessions, make_settings, world):
    app = create_app(make_settings(auto_investigate=False))
    app.dependency_overrides[code_api.get_code_sources] = lambda: load_sources(
        world["settings"]
    )
    app.dependency_overrides[code_api.get_code_telemetry] = lambda: FakeLoki(
        failing_entries(), working_entries()
    )
    with TestClient(app) as test_client:
        yield test_client


def test_the_route_returns_the_response_and_reads_only(client, sessions, world):
    inv = store(sessions, [rollout_row(5, world["c1"], world["c3"])])

    def counts():
        with sessions() as session:
            return {
                t.name: session.scalar(select(func.count()).select_from(t))
                for t in Base.metadata.sorted_tables
            }

    before = counts()
    got = client.get(f"/api/investigations/{inv}/code")
    assert got.status_code == 200
    body = CodeResponse.model_validate(got.json())
    assert body.status == "found" and body.location.line == 6
    assert counts() == before


@pytest.mark.parametrize("bad", ["nope", str(uuid.uuid4())])
def test_the_route_404s_for_an_unknown_investigation(client, bad):
    assert client.get(f"/api/investigations/{bad}/code").status_code == 404
