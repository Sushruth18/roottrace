"""Traceback frames and the trigger comparison (pure)."""

from __future__ import annotations

import pytest
from codefix_support import ERROR, FILE, traceback_text

from app.codefix.frames import error_line, last_mapped_frame, parse_frames
from app.codefix.sources import SourceFile
from app.codefix.trigger import find_trigger

MAPPED = [SourceFile(path=FILE, runtime_suffix=FILE)]


def test_frames_with_the_code_text_and_carets_skipped():
    frames = parse_frames(traceback_text())
    assert [(f.line, f.function) for f in frames] == [(10, "handle"), (6, "quote")]
    assert frames[1].code == "return base - base * rate // scale"


def test_the_last_frame_in_a_mapped_file_wins_even_when_library_frames_follow():
    text = (
        traceback_text(error="x").rsplit("\n", 1)[0]
        + '\n  File "/usr/lib/python3.12/json/__init__.py", line 1, in dumps\n'
        "    return x\n" + ERROR
    )
    frame, mapped = last_mapped_frame(text, MAPPED)
    assert (frame.line, mapped.path) == (6, FILE)


def test_it_matches_the_end_of_the_path_not_a_look_alike():
    assert last_mapped_frame(traceback_text(path=f"/site-packages/{FILE}"), MAPPED)
    assert last_mapped_frame(traceback_text(path=FILE), MAPPED)
    assert (
        last_mapped_frame(traceback_text(path=f"/site-packages/x{FILE}"), MAPPED)
        is None
    )
    assert (
        last_mapped_frame(traceback_text(path="/site-packages/other/quote.py"), MAPPED)
        is None
    )


def test_a_runtime_suffix_that_differs_from_the_repo_path():
    mapped = [SourceFile(path=f"src/{FILE}", runtime_suffix=FILE)]
    frame, entry = last_mapped_frame(traceback_text(), mapped)
    assert entry.path == f"src/{FILE}" and frame.line == 6


def test_no_traceback_or_no_mapped_frame_gives_none():
    assert last_mapped_frame("", MAPPED) is None
    assert last_mapped_frame("something went wrong", MAPPED) is None
    assert last_mapped_frame(traceback_text(path="/lib/elsewhere.py"), MAPPED) is None


def test_the_code_text_may_be_missing():
    frame, _ = last_mapped_frame(traceback_text(code=None), MAPPED)
    assert frame.code is None and error_line(traceback_text(code=None)) == ERROR


@pytest.mark.parametrize("line", ["9" * 5000, "9" * 8, "0", "000"])
def test_a_frame_with_an_absurd_line_number_is_skipped(line):
    assert last_mapped_frame(traceback_text(line=line), MAPPED) is None
    text = traceback_text() + "\n" + traceback_text(line=line)
    frame, _ = last_mapped_frame(text, MAPPED)
    assert frame.line == 6  # the earlier usable frame


def test_the_error_is_the_last_line():
    assert error_line(traceback_text()) == ERROR


# --- trigger -----------------------------------------------------------------

CODE = "return base - base * rate // scale"


def fail(n=6, **extras):
    return [{"item": f"A-{i}", **extras} for i in range(n)]


def work(n=6, **extras):
    return [{"item": f"B-{i}", **extras} for i in range(n)]


def test_an_empty_value_is_shown_as_empty_and_null_is_a_value():
    trigger, why = find_trigger(fail(rate=None), work(rate=10), CODE)
    assert why is None
    assert (trigger.field, trigger.value, trigger.shown_as) == ("rate", None, "empty")
    assert (trigger.failing_with_value, trigger.failing_total) == (6, 6)
    assert (trigger.working_with_value, trigger.working_total) == (0, 6)


def test_a_wrong_number_is_reported_as_it_is():
    trigger, _ = find_trigger(fail(rate=250), work(rate=10), CODE)
    assert (trigger.value, trigger.shown_as) == (250, "250")


def test_examples_are_the_values_only_seen_when_failing_and_counted_distinct():
    trigger, _ = find_trigger(
        fail(rate=None) * 2, work(rate=10), CODE
    )  # 12 lines, 6 items
    assert trigger.example_field == "item"
    assert trigger.examples == [f"A-{i}" for i in range(6)]
    assert trigger.examples_total == 6


def test_at_most_50_examples_but_the_total_is_all_of_them():
    trigger, _ = find_trigger(fail(60, rate=None), work(rate=10), CODE)
    assert len(trigger.examples) == 50 and trigger.examples_total == 60


def test_the_example_field_is_the_one_with_most_distinct_failing_only_values():
    failing = [{"rate": None, "item": f"A-{i}", "shape": f"s{i % 2}"} for i in range(8)]
    working = [{"rate": 1, "item": f"B-{i}", "shape": "s0"} for i in range(8)]
    trigger, _ = find_trigger(failing, working, CODE)
    assert trigger.example_field == "item"  # 8 values, shape has one only-failing value


def test_request_and_trace_ids_are_not_examples_but_business_keys_are():
    failing = [
        {
            "rate": None,
            "request_id": f"r{i}",
            "trace_id": f"t{i}",
            "order_id": f"o{i % 3}",
        }
        for i in range(6)
    ]
    working = [
        {"rate": 1, "request_id": f"w{i}", "trace_id": f"u{i}", "order_id": f"p{i}"}
        for i in range(6)
    ]
    trigger, _ = find_trigger(failing, working, CODE)
    assert trigger.example_field == "order_id" and trigger.examples_total == 3


def test_every_failing_line_must_carry_the_field():
    failing = fail(rate=None) + [{"item": "A-x"}]  # one failing line lacks the field
    trigger, why = find_trigger(failing, work(rate=10), CODE)
    assert trigger is None and why


def test_working_lines_without_the_field_are_not_counted_as_null():
    working = work(5, rate=10) + work(20)  # 20 lines do not carry `rate` at all
    trigger, why = find_trigger(fail(rate=None), working, CODE)
    assert why is None
    assert (trigger.working_total, trigger.working_with_value) == (5, 0)


def test_missing_from_all_working_lines_is_not_a_difference():
    trigger, why = find_trigger(fail(rate=None), work(20), CODE)
    assert trigger is None and "5" in why


@pytest.mark.parametrize("failing,working", [(4, 10), (10, 4)])
def test_at_least_5_lines_on_each_side(failing, working):
    trigger, why = find_trigger(fail(failing, rate=None), work(working, rate=10), CODE)
    assert trigger is None and "5" in why


def test_no_common_value_gives_null_and_says_so():
    failing = [{"rate": i, "item": f"A-{i}"} for i in range(8)]
    trigger, why = find_trigger(failing, work(rate=1000), CODE)
    assert trigger is None and "no field" in why.lower()


def test_a_value_a_working_line_has_is_not_the_trigger():
    working = work(5, rate=10) + [{"item": "B-x", "rate": None}]
    trigger, _ = find_trigger(fail(rate=None), working, CODE)
    assert trigger is None


def test_log_metadata_is_never_the_trigger():
    failing = [
        {
            "logger": "app.fail",
            "exception": "Tb",
            "lineno": 6,
            "pathname": "a.py",
            "item": f"A-{i}",
        }
        for i in range(8)
    ]
    working = [
        {
            "logger": "app.ok",
            "exception": "",
            "lineno": 9,
            "pathname": "b.py",
            "item": f"B-{i}",
        }
        for i in range(8)
    ]
    trigger, _ = find_trigger(failing, working, "return logger.exception")
    assert trigger is None


def test_two_fields_qualify_and_the_one_in_the_failing_line_wins():
    failing = fail(rate=None, batch="b9")
    working = work(rate=10, batch="b1")
    trigger, _ = find_trigger(failing, working, CODE)
    assert trigger.field == "rate"


@pytest.mark.parametrize("code", ["return base", "return base * rate * batch"])
def test_two_fields_qualify_and_the_line_names_none_or_both_gives_null(code):
    trigger, why = find_trigger(
        fail(rate=None, batch="b9"), work(rate=10, batch="b1"), code
    )
    assert trigger is None and "rate" in why and "batch" in why


def test_a_field_name_inside_a_longer_word_is_not_named():
    trigger, why = find_trigger(
        fail(rate=None, batch="b9"), work(rate=10, batch="b1"), "return corporate_rates"
    )
    assert trigger is None and "none" in why


# --- secret field names ------------------------------------------------------

SECRET_NAMES = ["password", "db_password", "DB_PASS", "api_token", "apiKey", "secret"]


@pytest.mark.parametrize("name", [*SECRET_NAMES, "Authorization"])
def test_a_secret_field_is_never_the_trigger(name):
    trigger, why = find_trigger(
        fail(**{name: "hunter2"}), work(**{name: "other"}), f"return {name}"
    )
    assert trigger is None
    assert "hunter2" not in why and name not in why


@pytest.mark.parametrize("name", SECRET_NAMES)
def test_a_secret_field_does_not_compete_and_is_never_the_example_field(name):
    failing = [{"rate": None, "batch": "b", name: f"tok-{i}"} for i in range(6)]
    working = [{"rate": 10, "batch": "b", name: "z"} for _ in range(6)]
    trigger, _ = find_trigger(failing, working, CODE)
    assert trigger.field == "rate" and trigger.example_field == "rate"
    assert "tok-" not in trigger.model_dump_json()


@pytest.mark.parametrize("name", ["rate", "bypass", "token_count", "author"])
def test_a_harmless_name_is_still_compared(name):
    trigger, _ = find_trigger(fail(**{name: 1}), work(**{name: 2}), CODE)
    assert trigger.field == name


def test_secret_names_the_shared_rules_miss_are_dropped_whole_names_only():
    names = [
        *("secret_key", "secretKey", "password_hash", "passwordHash", "PASS", "passwd"),
        *("credential", "credentials", "Cookie", "session", "session_id", "session-id"),
    ]
    compared = {}
    for name in [*names, "passengers", "session_count", "cookies_sold", "passed"]:
        trigger, _ = find_trigger(fail(**{name: "x1"}), work(**{name: "x2"}), CODE)
        compared[name] = trigger is not None
    assert [n for n in names if compared[n]] == []
    assert compared["passengers"] and compared["session_count"]
    assert compared["cookies_sold"] and compared["passed"]
