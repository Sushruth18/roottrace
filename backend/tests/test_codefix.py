"""Code-fix shared format and store: examples accepted, bad status refused, round trip."""

from __future__ import annotations

import copy
import threading
import time
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.codefix.schemas import (
    ApproveCodeFixRequest,
    CodeFixResponse,
    CodeResponse,
    CreatePullRequestRequest,
    RejectCodeFixRequest,
)
from app.codefix.store import load_fix, save_fix, update_fix
from app.main import AREAS

CODE_EXAMPLE = {
    "status": "found",
    "reason": None,
    "service": "inventory",
    "change": {
        "old_commit": "1111111",
        "new_commit": "2222222",
        "message": "inventory: product discounts",
        "author": "Mrudula",
        "removed_by_rollback": ["inventory: product discounts"],
    },
    "location": {
        "path": "shoplite/services/inventory.py",
        "function": "quoted_price",
        "line": 35,
        "error": "TypeError: unsupported operand type(s) for *: 'int' and 'NoneType'",
        "evidence_id": "E-L-001",
        "line_confirmed": True,
        "added_by_release": True,
        "snippet": [
            {"n": 34, "text": "    ...", "failing": False},
            {"n": 35, "text": "    return price_cents - ...", "failing": True},
        ],
        "log": None,
    },
    "trigger": {
        "field": "discount_percent",
        "value": None,
        "shown_as": "empty",
        "failing_with_value": 20,
        "failing_total": 20,
        "working_with_value": 0,
        "working_total": 30,
        "example_field": "sku",
        "examples": ["ELE-001", "HOM-002"],
        "examples_total": 20,
    },
}

FIX_EXAMPLE = {
    "status": "drafted",
    "reason": None,
    "explanation": "An empty discount is treated as 0.",
    "path": "shoplite/services/inventory.py",
    "before": [{"n": 35, "text": "    return price_cents - ..."}],
    "after": [{"n": 35, "text": "    return price_cents - ..."}],
    "test_name": "test_an_empty_discount_means_full_price",
    "test_code": "def test_...",
    "checks": [{"name": "Only the failing file changes", "ok": True}],
    "draft_hash": "...",
    "approved_by": None,
    "branch": None,
    "pull_request": None,
    "runs": {"new_test_before": None, "new_test_after": None, "all_tests_after": None},
}

RUN = {"ok": False, "summary": "1 failed", "output": "..."}


def _fix(**overrides: object) -> dict:
    return copy.deepcopy(FIX_EXAMPLE) | overrides


def test_code_example_is_accepted_and_serialises_back_unchanged():
    assert (
        CodeResponse.model_validate(CODE_EXAMPLE).model_dump(mode="json")
        == CODE_EXAMPLE
    )


def test_fix_example_is_accepted_and_serialises_back_unchanged():
    assert (
        CodeFixResponse.model_validate(FIX_EXAMPLE).model_dump(mode="json")
        == FIX_EXAMPLE
    )


def test_code_may_have_null_location_and_trigger_with_a_reason():
    body = CODE_EXAMPLE | {
        "status": "partial",
        "reason": "no stack trace",
        "location": None,
        "trigger": None,
    }
    parsed = CodeResponse.model_validate(body)
    assert parsed.location is None and parsed.trigger is None


UNAVAILABLE = CODE_EXAMPLE | {
    "status": "unavailable",
    "reason": "no release is linked to this investigation",
    "service": None,
    "change": None,
    "location": None,
    "trigger": None,
}


def test_unavailable_code_with_null_service_and_change_is_accepted():
    parsed = CodeResponse.model_validate(UNAVAILABLE)
    assert parsed.service is None and parsed.change is None
    assert parsed.model_dump(mode="json") == UNAVAILABLE


@pytest.mark.parametrize("status", ["partial", "unavailable"])
@pytest.mark.parametrize("reason", [None, "", "   "])
def test_code_that_is_not_found_needs_a_reason(status, reason):
    with pytest.raises(ValidationError):
        CodeResponse.model_validate(UNAVAILABLE | {"status": status, "reason": reason})


def test_found_code_needs_no_reason():
    assert CodeResponse.model_validate(CODE_EXAMPLE).reason is None


def test_change_and_location_fields_that_may_be_null():
    body = copy.deepcopy(CODE_EXAMPLE)
    body["change"].update(old_commit=None, message=None, author=None)
    body["location"]["evidence_id"] = None
    assert CodeResponse.model_validate(body).model_dump(mode="json") == body
    del body["location"]["evidence_id"]  # still a required key
    with pytest.raises(ValidationError):
        CodeResponse.model_validate(body)


def test_refused_fix_may_have_null_draft_fields():
    body = _fix(
        status="refused",
        reason="the failing code was not in this release",
        before=None,
        after=None,
        test_name=None,
        test_code=None,
        draft_hash=None,
    )
    assert CodeFixResponse.model_validate(body).draft_hash is None


def test_runs_and_pull_request_shapes():
    body = _fix(
        status="not_proven",
        runs={"new_test_before": RUN, "new_test_after": RUN, "all_tests_after": None},
        pull_request={
            "url": "https://example.test/pr/1",
            "checks": "waiting",
            "merged": False,
        },
    )
    parsed = CodeFixResponse.model_validate(body)
    assert parsed.runs.new_test_before.summary == "1 failed"
    assert parsed.pull_request.checks == "waiting"


@pytest.mark.parametrize("status", ["done", "Drafted", "", "found", None])
def test_wrong_fix_status_is_refused(status):
    with pytest.raises(ValidationError):
        CodeFixResponse.model_validate(_fix(status=status))


@pytest.mark.parametrize("status", ["drafted", "missing", ""])
def test_wrong_code_status_is_refused(status):
    with pytest.raises(ValidationError):
        CodeResponse.model_validate(CODE_EXAMPLE | {"status": status})


def test_wrong_pull_request_checks_value_is_refused():
    pr = {"url": "u", "checks": "green", "merged": False}
    with pytest.raises(ValidationError):
        CodeFixResponse.model_validate(_fix(pull_request=pr))


def test_missing_and_unknown_fields_are_refused():
    missing = _fix()
    del missing["draft_hash"]
    with pytest.raises(ValidationError):
        CodeFixResponse.model_validate(missing)
    with pytest.raises(ValidationError):
        CodeFixResponse.model_validate(_fix(surprise=1))


def test_request_bodies():
    assert (
        ApproveCodeFixRequest(typed_target="inventory", draft_hash="abc").draft_hash
        == "abc"
    )
    assert RejectCodeFixRequest(reason="not needed").reason == "not needed"
    assert (
        CreatePullRequestRequest(typed_target="inventory").typed_target == "inventory"
    )
    with pytest.raises(ValidationError):
        ApproveCodeFixRequest(typed_target="inventory")  # draft_hash is required
    with pytest.raises(ValidationError):
        CreatePullRequestRequest(typed_target="inventory", extra="x")


def test_both_routers_are_registered():
    from app.api import code, code_fix

    assert code in AREAS and code_fix in AREAS


# --- store -------------------------------------------------------------------


def test_saved_fix_loads_back_the_same(tmp_path: Path):
    fix = CodeFixResponse.model_validate(
        _fix(
            runs={
                "new_test_before": RUN,
                "new_test_after": None,
                "all_tests_after": None,
            },
            pull_request={"url": "u", "checks": "passed", "merged": True},
        )
    )
    path = save_fix("inv-1", fix, root=tmp_path)
    assert path == tmp_path / "inv-1.json"
    assert load_fix("inv-1", root=tmp_path) == fix


def test_load_of_unknown_fix_is_none(tmp_path: Path):
    assert load_fix("nope", root=tmp_path) is None


def test_save_replaces_and_leaves_no_temporary_files(tmp_path: Path):
    first = CodeFixResponse.model_validate(FIX_EXAMPLE)
    second = first.model_copy(update={"status": "proven"})
    save_fix("inv-1", first, root=tmp_path)
    save_fix("inv-1", second, root=tmp_path)
    assert load_fix("inv-1", root=tmp_path).status == "proven"
    assert not list(tmp_path.glob("*.tmp"))


def test_a_save_that_fails_keeps_the_old_file(tmp_path: Path):
    good = CodeFixResponse.model_validate(FIX_EXAMPLE)
    save_fix("inv-1", good, root=tmp_path)
    bad = good.model_copy(update={"status": "nonsense"})  # copy skips validation
    with pytest.raises(ValidationError):
        save_fix("inv-1", bad, root=tmp_path)
    assert load_fix("inv-1", root=tmp_path) == good
    assert not list(tmp_path.glob("*.tmp"))


@pytest.mark.parametrize("bad_id", ["../evil", "a/b", ".hidden", "", "x" * 200])
def test_unsafe_ids_are_refused(tmp_path: Path, bad_id: str):
    fix = CodeFixResponse.model_validate(FIX_EXAMPLE)
    with pytest.raises(ValueError):
        save_fix(bad_id, fix, root=tmp_path)
    with pytest.raises(ValueError):
        load_fix(bad_id, root=tmp_path)


def test_two_writers_on_one_fix_never_leave_a_damaged_file(tmp_path: Path):
    big = "x" * 200_000  # big enough that an unguarded write would be visibly torn
    variants = [
        CodeFixResponse.model_validate(_fix(explanation=f"{i}:{big}")) for i in range(8)
    ]
    errors: list[BaseException] = []

    def write(fix: CodeFixResponse) -> None:
        try:
            for _ in range(10):
                save_fix("inv-1", fix, root=tmp_path)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    def read() -> None:
        try:
            for _ in range(40):
                load_fix("inv-1", root=tmp_path)  # raises if it ever sees a torn file
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=write, args=(v,)) for v in variants]
    threads.append(threading.Thread(target=read))
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    assert load_fix("inv-1", root=tmp_path) in variants
    assert not list(tmp_path.glob("*.tmp"))


# --- update_fix --------------------------------------------------------------


def _redrafted() -> CodeFixResponse:
    return CodeFixResponse.model_validate(_fix(explanation="a new draft"))


def test_update_fix_gets_none_when_there_is_no_fix_and_saves_the_result(tmp_path):
    seen = []

    def change(current):
        seen.append(current)
        return _redrafted()

    saved = update_fix("inv-1", change, root=tmp_path)
    assert seen == [None]
    assert saved == load_fix("inv-1", root=tmp_path) == _redrafted()


def test_update_fix_passes_the_stored_fix_to_change(tmp_path):
    save_fix("inv-1", CodeFixResponse.model_validate(FIX_EXAMPLE), root=tmp_path)
    saved = update_fix(
        "inv-1",
        lambda cur: cur.model_copy(update={"approved_by": "alice"}),
        root=tmp_path,
    )
    assert saved.approved_by == "alice"
    assert load_fix("inv-1", root=tmp_path).approved_by == "alice"


def test_a_change_that_raises_keeps_the_old_file(tmp_path):
    save_fix("inv-1", CodeFixResponse.model_validate(FIX_EXAMPLE), root=tmp_path)
    path = tmp_path / "inv-1.json"
    before = path.read_bytes()

    def change(current):
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError, match="boom"):
        update_fix("inv-1", change, root=tmp_path)
    assert path.read_bytes() == before
    assert not list(tmp_path.glob("*.tmp"))
    # the lock was released: a later update goes through
    update_fix(
        "inv-1", lambda cur: cur.model_copy(update={"status": "proven"}), root=tmp_path
    )
    assert load_fix("inv-1", root=tmp_path).status == "proven"


def test_a_change_that_raises_creates_no_file_when_there_was_none(tmp_path):
    def change(current):
        raise RuntimeError("boom")

    with pytest.raises(RuntimeError):
        update_fix("inv-1", change, root=tmp_path)
    assert load_fix("inv-1", root=tmp_path) is None


def test_a_change_that_returns_a_bad_fix_keeps_the_old_file(tmp_path):
    good = CodeFixResponse.model_validate(FIX_EXAMPLE)
    save_fix("inv-1", good, root=tmp_path)
    with pytest.raises(ValidationError):
        update_fix(
            "inv-1",
            lambda cur: cur.model_copy(update={"status": "nonsense"}),
            root=tmp_path,
        )
    assert load_fix("inv-1", root=tmp_path) == good


def test_save_fix_inside_update_fix_does_not_deadlock(tmp_path):
    result = []

    def run():
        def change(current):
            save_fix("inv-1", _redrafted(), root=tmp_path)  # same lock, same thread
            return CodeFixResponse.model_validate(FIX_EXAMPLE)

        result.append(update_fix("inv-1", change, root=tmp_path))

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(timeout=5)
    assert not worker.is_alive(), "deadlocked"
    assert load_fix("inv-1", root=tmp_path) == result[0]


def test_approval_is_never_lost_when_a_redraft_runs_at_the_same_time(tmp_path):
    """One thread approves; the other drafts again only if the fix is not approved yet.

    Whichever goes first, the approval must survive. Without one lock held from load to
    save, both read "not approved" and the redraft overwrites the approval. The sleep
    inside the redraft widens that window so the failure shows up every time.
    """

    def approve(current):
        return current.model_copy(update={"approved_by": "alice"})

    def redraft_unless_approved(current):
        if current is not None and current.approved_by is not None:
            return current
        time.sleep(0.02)
        return _redrafted()

    for round_no in range(10):
        inv = f"inv-{round_no}"
        save_fix(inv, CodeFixResponse.model_validate(FIX_EXAMPLE), root=tmp_path)
        gate = threading.Barrier(2)
        errors: list[BaseException] = []

        def run(change, inv=inv, gate=gate, errors=errors):
            try:
                gate.wait()
                update_fix(inv, change, root=tmp_path)
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [
            threading.Thread(target=run, args=(redraft_unless_approved,)),
            threading.Thread(target=run, args=(approve,)),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert errors == []
        assert load_fix(inv, root=tmp_path).approved_by == "alice", f"round {round_no}"
