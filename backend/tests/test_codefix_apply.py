"""Use a disposable repository. Draft contents are never executed by these tests."""

import hashlib
import subprocess
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.codefix import runner, store
from app.codefix.draft import draft_hash
from app.codefix.schemas import CodeFixResponse, DiffLine
from app.codefix.schemas import TestRun as Run
from app.codefix.sources import CodeSources, ServiceSource, SourceFile
from app.config import Settings
from app.db.models import (
    AuditLog,
    ChangeEvent,
    ConsideredChange,
    Hypothesis,
    Incident,
    Investigation,
    Review,
    User,
)
from app.main import create_app

SOURCE = "shoplite/services/inventory.py"
OLD = "    return price_cents - price_cents * discount_percent // 100"
NEW = "    return price_cents - price_cents * (discount_percent or 0) // 100"
TEST = "tests/test_code_fix.py"
NAME = "test_an_empty_discount_means_full_price"


def fixture_digest(fix):
    data = fix.model_dump_json(exclude={"draft_hash"}).encode()
    return hashlib.sha256(data).hexdigest()


def draft(line=2):
    fix = CodeFixResponse.model_validate(
        {
            "status": "drafted",
            "reason": None,
            "explanation": "Use the full price.",
            "path": SOURCE,
            "before": [{"n": line, "text": OLD}],
            "after": [{"n": line, "text": NEW}],
            "test_name": NAME,
            "test_code": (
                f"def {NAME}():\n"
                "    from shoplite.services.inventory import quoted_price\n"
                "    assert quoted_price(2499, None) == 2499\n"
            ),
            "checks": [{"name": "One file", "ok": True}],
            "draft_hash": None,
            "approved_by": None,
            "branch": None,
            "pull_request": None,
            "runs": {
                "new_test_before": None,
                "new_test_after": None,
                "all_tests_after": None,
            },
        }
    )
    fix.draft_hash = fixture_digest(fix)
    return fix


BODY = {"draft_hash": draft().draft_hash, "typed_target": "inventory"}


def git(repo, *args):
    return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()


@pytest.fixture
def shop(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DEFAULT_ROOT", tmp_path / "store")
    repo = tmp_path / "shop"
    repo.mkdir()
    git(repo, "init", "-b", "main")
    git(repo, "config", "user.name", "Test")
    git(repo, "config", "user.email", "test@example.invalid")
    (repo / SOURCE).parent.mkdir(parents=True)
    (repo / SOURCE).write_text(
        "def quoted_price(price_cents, discount_percent):\n" + OLD + "\n"
    )
    (repo / "tests").mkdir()
    (repo / "tests/test_old.py").touch()
    git(repo, "add", ".")
    git(repo, "commit", "-m", "release")
    release = git(repo, "rev-parse", "HEAD")
    git(repo, "commit", "--allow-empty", "-m", "later")
    return repo, release


def fake_runs(monkeypatch, outcomes):
    calls = []

    def fake(path, node):
        calls.append((node, (path / SOURCE).read_text(), (path / TEST).read_text()))
        result = outcomes[len(calls) - 1]
        return Run(ok=result.endswith("passed"), summary=result, output=result)

    monkeypatch.setattr(runner, "run", fake)
    return calls


@pytest.mark.parametrize(
    ("outcomes", "expected", "failed_step"),
    [
        (["1 failed", "1 passed", "2 passed"], "proven", None),
        (["1 passed"], "not_proven", "new_test_before"),
        (["1 failed", "1 passed", "1 failed"], "not_proven", "all_tests_after"),
        (["timeout"], "not_proven", "new_test_before"),
        (["test run failed"], "not_proven", "new_test_before"),
        (["1 failed", "1 failed"], "not_proven", "new_test_after"),
    ],
)
def test_proof_and_repeat(shop, monkeypatch, outcomes, expected, failed_step):
    from app.codefix.apply import prove

    repo, release = shop
    fix = draft().model_copy(update={"status": "testing", "approved_by": "reviewer"})
    store.save_fix("inv", fix)
    calls = fake_runs(monkeypatch, outcomes)
    prove("inv", "INC-0001", repo, release, fix)
    saved = store.load_fix("inv")
    assert saved.status == expected
    assert saved.reason is None if not failed_step else failed_step in saved.reason
    assert [r["summary"] for r in saved.runs.model_dump().values() if r] == outcomes
    assert [c[0] for c in calls] == [f"{TEST}::{NAME}", f"{TEST}::{NAME}", None][
        : len(outcomes)
    ]
    assert OLD in calls[0][1]
    assert all(NEW in c[1] for c in calls[1:])
    assert all(c[2] == fix.test_code for c in calls)
    assert saved.branch == "fix/INC-0001"
    log = git(repo, "log", "--format=%H", saved.branch).splitlines()
    assert log[-1] == release and len(log) == (2 if len(outcomes) == 1 else 3)
    assert git(repo, "diff", "--name-only", release, log[-2]) == TEST
    if len(log) == 3:
        assert git(repo, "diff", "--name-only", log[1], log[0]) == SOURCE
    assert not git(repo, "status", "--porcelain")
    assert git(repo, "worktree", "list", "--porcelain").count("worktree ") == 1
    prove("inv", "INC-0001", repo, release, fix)
    assert len(calls) == len(outcomes) and store.load_fix("inv") == saved
    assert git(repo, "branch", "--list", "fix/*") == saved.branch


def test_replaced_draft_is_never_overwritten(shop, monkeypatch):
    from app.codefix.apply import prove

    repo, release = shop
    fix = draft().model_copy(update={"status": "testing", "approved_by": "reviewer"})
    store.save_fix("inv", fix)
    replacement = draft().model_copy(update={"draft_hash": "other"})

    def replace_during_test(*_):
        assert store.load_fix("inv").branch == "fix/INC-0001"
        store.update_fix("inv", lambda current: replacement)
        return Run(ok=False, summary="1 failed", output="1 failed")

    monkeypatch.setattr(runner, "run", replace_during_test)
    prove("inv", "INC-0001", repo, release, fix)
    assert store.load_fix("inv") == replacement
    assert git(repo, "show", "fix/INC-0001:" + SOURCE).endswith(OLD)


@pytest.fixture
def api(shop, sessions, make_settings, monkeypatch):
    from app.api import code_fix
    from app.api.code import get_code_sources

    repo, release = shop
    source_file = SourceFile(path=SOURCE, runtime_suffix=SOURCE)
    sources = CodeSources(
        {
            "inventory": ServiceSource(
                clone=repo, clone_label="shop", files=(source_file,), test_file=None
            )
        }
    )
    now = datetime.now(UTC)
    with sessions.begin() as session:
        session.add(User(role="approver", username="reviewer"))
        session.add(User(role="responder", username="responder"))
        session.add(Incident(id="INC-0001", title="Checkout"))
        session.flush()
        inv = Investigation(
            incident_id="INC-0001",
            status="done",
            window_start=now - timedelta(hours=1),
            window_end=now + timedelta(hours=1),
        )
        event = ChangeEvent(
            service="inventory",
            kind="rollout",
            at=now,
            commit=release[:9] + " inventory release",
        )
        session.add_all([inv, event])
        session.flush()
        session.add(
            Hypothesis(
                investigation_id=inv.id,
                rank=1,
                service="inventory",
                category="deployment_regression",
                mechanism="m",
                status="evidence_verified",
            )
        )
        session.add(
            ConsideredChange(
                investigation_id=inv.id,
                change_event_id=event.id,
                verdict="likely_causal",
                reason="release",
            )
        )
        key = str(inv.id)
    store.save_fix(key, draft())
    application = create_app(make_settings(code_fix_dev_approval=True))
    application.dependency_overrides[get_code_sources] = lambda: sources
    application.dependency_overrides[code_fix.draft_hasher] = lambda: (
        lambda commit, fix: fixture_digest(fix)
    )
    with TestClient(application) as client:
        yield client, key, f"/api/investigations/{key}/code-fix"


def test_dev_approval_is_off_by_default(monkeypatch):
    monkeypatch.delenv("RT_CODE_FIX_DEV_APPROVAL", raising=False)
    assert Settings(_env_file=None).code_fix_dev_approval is False


@pytest.mark.parametrize(
    ("action", "body"),
    [("approve", BODY), ("reject", {"reason": "Wrong change"})],
)
def test_dev_approval_off_refuses_and_writes_nothing(
    api, sessions, monkeypatch, make_settings, action, body
):
    client, key, url = api
    client.app.state.settings = make_settings(code_fix_dev_approval=False)
    calls = fake_runs(monkeypatch, [])
    response = client.post(f"{url}/{action}", json=body)
    assert response.status_code == 401
    assert "RT_CODE_FIX_DEV_APPROVAL=true" in response.text
    assert "local demo" in response.text
    assert not calls and store.load_fix(key) == draft()
    with sessions() as session:
        assert not session.scalars(select(AuditLog)).all()


@pytest.mark.parametrize(
    ("action", "body", "code"),
    [("approve", BODY, 202), ("reject", {"reason": "Wrong change"}, 200)],
)
def test_dev_approval_on_allows_the_approver(api, monkeypatch, action, body, code):
    client, _, url = api  # the fixture turns the setting on
    fake_runs(monkeypatch, ["1 failed", "1 passed", "2 passed"])
    assert client.post(f"{url}/{action}", json=body).status_code == code


def test_no_active_approver_denies_both_decisions(api, sessions):
    client, key, url = api
    with sessions.begin() as session:
        session.scalar(select(User).where(User.role == "approver")).is_active = False
    assert client.post(url + "/approve", json=BODY).status_code == 403
    assert (
        client.post(url + "/reject", json={"reason": "Wrong service"}).status_code
        == 403
    )
    assert store.load_fix(key) == draft()


def real_digest(commit, fix):
    return draft_hash(
        commit, fix.path, fix.before, fix.after, fix.test_name, fix.test_code
    )


@pytest.mark.parametrize(
    ("case", "code"),
    [("full_sha", 202), ("short_sha", 409), ("changed_after_hashing", 409)],
)
def test_the_drafters_hash_is_recomputed(api, shop, monkeypatch, case, code):
    from app.api import code_fix

    client, key, url = api
    del client.app.dependency_overrides[code_fix.draft_hasher]
    fake_runs(monkeypatch, ["1 failed", "1 passed", "2 passed"])
    release = shop[1]
    fix = draft()
    fix.draft_hash = real_digest(release[:9] if case == "short_sha" else release, fix)
    body = {"draft_hash": fix.draft_hash, "typed_target": "inventory"}
    if case == "changed_after_hashing":
        fix.test_code = fix.test_code.replace("2499", "2500")
    store.save_fix(key, fix)
    assert client.post(url + "/approve", json=body).status_code == code


def add_rollout(session, old, new, verdict="likely_causal", later_s=60):
    """A later rollout of inventory, as the change watcher records it."""
    first = session.scalars(select(ChangeEvent).order_by(ChangeEvent.at)).first()

    def state(sha):
        return {"annotations": {"roottrace.io/commit": f"{sha} release"}}

    event = ChangeEvent(
        service="inventory",
        kind="rollout",
        at=first.at + timedelta(seconds=later_s),
        old=state(old),
        new=state(new),
    )
    session.add(event)
    session.flush()
    inv = session.scalars(select(Investigation)).one()
    session.add(
        ConsideredChange(
            investigation_id=inv.id,
            change_event_id=event.id,
            verdict=verdict,
            reason="r",
        )
    )


def approve_and_read_release(api, sessions, monkeypatch):
    client, _, url = api
    fake_runs(monkeypatch, ["1 failed", "1 passed", "2 passed"])
    response = client.post(url + "/approve", json=BODY)
    if response.status_code != 202:
        return response.status_code, None
    with sessions() as session:
        return 202, session.scalars(select(AuditLog.payload)).one()["release"]


def test_a_later_rollback_is_not_the_release(api, sessions, shop, monkeypatch):
    repo, release = shop
    later = git(repo, "rev-parse", "HEAD")
    with sessions.begin() as session:
        session.scalar(select(ChangeEvent)).commit = later
        add_rollout(session, later, release)  # back to the older commit
    assert approve_and_read_release(api, sessions, monkeypatch) == (202, later)


def test_the_latest_release_must_be_marked_causal(api, sessions, shop, monkeypatch):
    repo, release = shop
    with sessions.begin() as session:
        add_rollout(
            session, release, git(repo, "rev-parse", "HEAD"), verdict="coincidental"
        )
    assert approve_and_read_release(api, sessions, monkeypatch) == (409, None)


@pytest.mark.parametrize("case", ["no_window", "outside_window", "no_code_access"])
def test_no_release_to_approve(api, sessions, monkeypatch, case):
    from app.api.code import get_code_sources

    with sessions.begin() as session:
        if case == "no_window":
            session.scalar(select(Investigation)).window_start = None
        elif case == "outside_window":
            session.scalar(select(ChangeEvent)).at -= timedelta(days=1)
    if case == "no_code_access":
        api[0].app.dependency_overrides[get_code_sources] = lambda: CodeSources({})
    assert approve_and_read_release(api, sessions, monkeypatch) == (409, None)


def test_approved_once_and_audited(api, sessions, monkeypatch):
    client, key, url = api
    calls = fake_runs(monkeypatch, ["1 failed", "1 passed", "2 passed"])
    response = client.post(url + "/approve", json=BODY)
    assert response.status_code == 202 and response.json()["status"] == "testing"
    assert client.post(url + "/approve", json=BODY).status_code == 409
    saved = store.load_fix(key)
    assert saved.status == "proven" and saved.approved_by == "reviewer"
    assert len(calls) == 3
    with sessions() as session:
        row = session.scalars(select(AuditLog)).one()
        assert row.event == "code_fix.approved" and row.entity_id == key


def test_approval_after_a_verified_rollback(api, sessions, shop, monkeypatch):
    """The rollback is recorded after the incident window, and the verifier has
    moved the diagnosis to confirmed_by_remediation."""
    repo, release = shop
    later = git(repo, "rev-parse", "HEAD")
    with sessions.begin() as session:
        session.scalar(select(ChangeEvent)).commit = later
        add_rollout(session, later, release, verdict="coincidental", later_s=7200)
        session.scalar(select(Hypothesis)).status = "confirmed_by_remediation"
    assert approve_and_read_release(api, sessions, monkeypatch) == (202, later)
    assert store.load_fix(api[1]).status == "proven"


def test_a_corrected_diagnosis_stays_refused_after_a_rollback(
    api, sessions, shop, monkeypatch
):
    """A person changed only the category, so a verified rollback of the same
    service still moves the diagnosis to confirmed_by_remediation."""
    repo, release = shop
    later = git(repo, "rev-parse", "HEAD")
    with sessions.begin() as session:
        session.scalar(select(ChangeEvent)).commit = later
        add_rollout(session, later, release, verdict="coincidental", later_s=7200)
        hypothesis = session.scalar(select(Hypothesis))
        hypothesis.status = "confirmed_by_remediation"
        session.add(
            Review(
                hypothesis_id=hypothesis.id,
                user_id=session.scalar(select(User.id).where(User.role == "responder")),
                verdict="correct",
                corrected_service="inventory",
                corrected_category="config_error",
            )
        )
    assert approve_and_read_release(api, sessions, monkeypatch) == (409, None)
    assert store.load_fix(api[1]) == draft()
    assert not git(repo, "branch", "--list", "fix/*")


@pytest.mark.parametrize(
    ("case", "code"),
    [
        ("hash", 409),
        ("changed_patch", 409),
        ("changed_test", 409),
        ("inactive", 403),
        ("target", 422),
        ("rejected", 409),
        ("corrected", 409),
        ("inconclusive", 409),
        ("proposed", 409),
        ("unsupported", 409),
        ("superseded", 409),
        ("refused", 409),
        ("role", 403),
        ("path", 409),
        ("missing", 404),
        ("no_commit", 409),
    ],
)
def test_approval_guards(api, sessions, monkeypatch, shop, case, code):
    client, key, url = api
    calls = fake_runs(monkeypatch, [])
    body = BODY.copy()
    with sessions.begin() as session:
        if case == "hash":
            body["draft_hash"] = "other"
        elif case in ("changed_patch", "changed_test"):
            modified = draft()
            if case == "changed_patch":
                modified.after[0].text = "    return price_cents"
            else:
                modified.test_code = modified.test_code.replace("2499", "2500")
            store.save_fix(key, modified)
        elif case == "inactive":
            approver = select(User).where(User.role == "approver")
            session.scalar(approver).is_active = False
        elif case == "target":
            body["typed_target"] = "order"
        elif case == "rejected":
            session.scalar(select(Hypothesis)).status = "human_rejected"
        elif case == "corrected":
            session.scalar(select(Hypothesis)).status = "human_corrected"
        elif case == "inconclusive":
            session.scalar(select(Hypothesis)).status = "remediation_inconclusive"
        elif case in ("unsupported", "proposed"):
            session.scalar(select(Hypothesis)).status = case
        elif case == "superseded":
            later = Investigation(
                incident_id="INC-0001", status="done", finished_at=datetime.now(UTC)
            )
            session.add(later)
            session.flush()
            session.add(
                Hypothesis(
                    investigation_id=later.id,
                    rank=1,
                    service="order",
                    category="deployment_regression",
                    mechanism="later",
                    status="evidence_verified",
                )
            )
        elif case == "role":
            approver = select(User).where(User.role == "approver")
            session.scalar(approver).role = "responder"
        elif case == "no_commit":
            session.scalar(select(ChangeEvent)).commit = None
        elif case == "missing":
            (store.DEFAULT_ROOT / f"{key}.json").unlink()
        else:
            changes = (
                {"status": "refused", "draft_hash": None, "after": None}
                if case == "refused"
                else {"path": "../outside.py"}
            )
            store.update_fix(key, lambda f: f.model_copy(update=changes))
    assert client.post(url + "/approve", json=body).status_code == code
    assert not calls and not git(shop[0], "branch", "--list", "fix/*")


def test_rejection_needs_reason_and_prevents_approval(api, sessions):
    client, key, url = api
    assert client.post(url + "/reject", json={"reason": " "}).status_code == 422
    response = client.post(url + "/reject", json={"reason": "Wrong change"})
    assert response.status_code == 200
    assert store.load_fix(key).reason == "Wrong change"
    assert store.load_fix(key).status == "rejected"
    assert client.post(url + "/approve", json=BODY).status_code == 409
    with sessions() as session:
        assert session.scalars(select(AuditLog.event)).one() == "code_fix.rejected"


def test_rejection_does_not_copy_credentials_into_storage(api, sessions):
    client, key, url = api
    response = client.post(
        url + "/reject", json={"reason": "Bad change token=sample-value"}
    )
    assert response.status_code == 200
    assert "sample-value" not in response.text
    assert "sample-value" not in store.load_fix(key).reason
    with sessions() as session:
        assert "reason" not in session.scalars(select(AuditLog.payload)).one()


@pytest.mark.parametrize(
    "change", ["extra_statement", "extra_import", "call", "different_function"]
)
def test_reject_non_declarative_draft_before_running(shop, monkeypatch, change):
    from app.codefix.apply import prove

    repo, release = shop
    fix = draft().model_copy(update={"status": "testing", "approved_by": "reviewer"})
    if change == "extra_statement":
        fix.test_code += "    print('unrelated')\n"
    if change == "extra_import":
        fix.test_code = "import pytest\n" + fix.test_code
    if change == "call":
        fix.after[0].text = "    return int(price_cents)"
    if change == "different_function":
        fix.test_code = fix.test_code.replace("quoted_price", "another_function")
    store.save_fix("inv", fix)
    calls = fake_runs(monkeypatch, ["1 failed", "1 passed", "2 passed"])
    prove("inv", "INC-0001", repo, release, fix)
    assert not calls
    assert store.load_fix("inv").status == "not_proven"


PLAIN = """def quoted_price(price_cents: int, discount_percent: int) -> int:
    \"\"\"The unit price after the product's discount.\"\"\"
    return price_cents - price_cents * discount_percent // 100


def other(value: int) -> int:
    return value
"""
HEAD = "def quoted_price(price_cents: int, discount_percent: int | None) -> int:"
DOC = '    """The unit price after the product\'s discount."""'
GUARD = ["    if discount_percent is None:", "        discount_percent = 0"]


def guarded(repo, head=HEAD, extra=GUARD):
    """The saved draft's shape: replace the def and docstring lines."""
    (repo / SOURCE).write_text(PLAIN)
    git(repo, "commit", "-am", "typed release")
    old = PLAIN.split("\n")[:2]
    fix = draft().model_copy(update={"status": "testing", "approved_by": "reviewer"})
    fix.before = [DiffLine(n=i + 1, text=t) for i, t in enumerate(old)]
    fix.after = [DiffLine(n=i + 1, text=t) for i, t in enumerate([head, DOC, *extra])]
    return fix, git(repo, "rev-parse", "HEAD")


@pytest.mark.parametrize(
    "head", [HEAD, HEAD.replace(" | None", "")], ids=["widened", "same_hint"]
)
def test_a_none_guard_is_proven(shop, monkeypatch, head):
    from app.codefix.apply import prove

    repo = shop[0]
    fix, release = guarded(repo, head=head)
    store.save_fix("inv", fix)
    fake_runs(monkeypatch, ["1 failed", "1 passed", "2 passed"])
    prove("inv", "INC-0001", repo, release, fix)
    assert store.load_fix("inv").status == "proven"


@pytest.mark.parametrize(
    ("head", "extra"),
    [
        (HEAD, [*GUARD, "    else:", "        discount_percent = 1"]),
        (HEAD, [*GUARD, "        price_cents = 0"]),
        (HEAD, [*GUARD, "    price_cents = 0"]),
        (HEAD, [*GUARD, *GUARD]),
        (HEAD, [GUARD[0], "        discount_percent = int(price_cents)"]),
        (HEAD, [GUARD[0], "        discount_percent = price_cents"]),
        (HEAD, [GUARD[0], '        discount_percent = "0"']),
        (HEAD, [GUARD[0], "        discount_percent = False"]),
        (HEAD, [GUARD[0], "        price_cents = 0"]),
        (HEAD, ["    if discount_percent is not None:", GUARD[1]]),
        (HEAD, ["    if not discount_percent:", GUARD[1]]),
        (HEAD, ["    if other is None:", "        other = 0"]),
        (HEAD, [*GUARD, "    return 0"]),
        (HEAD.replace("| None", "| str"), GUARD),
        (HEAD.replace("price_cents: int", "price_cents: int | None"), GUARD),
        (HEAD.replace("-> int", "-> int | None"), GUARD),
        (HEAD.replace("None)", "None = 0)"), GUARD),
        (HEAD, []),
    ],
)
def test_nothing_wider_than_a_none_guard(shop, monkeypatch, head, extra):
    from app.codefix.apply import prove

    repo = shop[0]
    fix, release = guarded(repo, head, extra)
    store.save_fix("inv", fix)
    calls = fake_runs(monkeypatch, ["1 failed", "1 passed", "2 passed"])
    prove("inv", "INC-0001", repo, release, fix)
    assert not calls
    assert store.load_fix("inv").status == "not_proven"


@pytest.mark.parametrize("where", ["other_function", "module"])
def test_a_guard_edit_stays_in_one_function(shop, monkeypatch, where):
    from app.codefix.apply import prove

    repo = shop[0]
    fix, release = guarded(repo)
    lines = PLAIN.split("\n")[:7]
    after = [HEAD, DOC, *GUARD, *lines[2:7]]
    if where == "other_function":
        after[-1] = "    return value + 1"
    else:
        after.append("LIMIT = 1")
    fix.before = [DiffLine(n=i + 1, text=t) for i, t in enumerate(lines)]
    fix.after = [DiffLine(n=i + 1, text=t) for i, t in enumerate(after)]
    store.save_fix("inv", fix)
    calls = fake_runs(monkeypatch, ["1 failed", "1 passed", "2 passed"])
    prove("inv", "INC-0001", repo, release, fix)
    assert not calls
    assert store.load_fix("inv").status == "not_proven"
