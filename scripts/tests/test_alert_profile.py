"""scripts/alert_profile.py and the two rules files. Fake cluster and Prometheus."""

import alert_profile
import pytest
import yaml
from conftest import configmap

URL = "http://prometheus"


def switch(stack, target, **kwargs):
    kwargs.setdefault("busy", list)
    ticks = iter(range(0, 10_000, 60))
    return alert_profile.switch(target, stack.kubectl, stack.get_json, URL, render=configmap,
                                sleep=lambda _: None, clock=lambda: next(ticks), **kwargs)


def rules(profile):
    return yaml.safe_load(alert_profile.PROFILES[profile][1].read_text())["groups"]


# ------------------------------------------------------------------ the rules files
def test_the_demo_rules_differ_from_the_standard_ones_in_timing_only():
    [standard], [demo] = rules("standard"), rules("demo")
    assert standard["name"] == demo["name"] and demo.pop("interval") == "10s"
    assert "interval" not in standard
    for a, b in zip(standard["rules"], demo["rules"], strict=True):
        assert {k: v for k, v in a.items() if k != "for"} == \
               {k: v for k, v in b.items() if k != "for"}
    assert [r["for"] for r in standard["rules"]] == ["1m", "2m"]
    assert [r["for"] for r in demo["rules"]] == ["15s", "30s"]


def test_no_profile_is_named_in_alert_labels_or_annotations():
    for profile in alert_profile.PROFILES:
        for rule in rules(profile)[0]["rules"]:
            text = f"{rule.get('labels')} {rule.get('annotations')}".lower()
            assert "demo" not in text and "profile" not in text


def test_expected_timings():
    assert alert_profile.expected("standard") == {
        "HighErrorRate": (60, 15), "LatencyP95High": (120, 15)}
    assert alert_profile.expected("demo") == {
        "HighErrorRate": (15, 10), "LatencyP95High": (30, 10)}


# ------------------------------------------------------------------ switching
def test_switch_to_demo_and_back(stack):
    state = switch(stack, "demo")
    assert state.profile == "demo" and state.annotation == "demo"
    assert [w[0] for w in stack.writes] == ["apply", "patch"]
    state = switch(stack, "standard")
    assert state.profile == "standard" and stack.mounted == "prometheus-rules-standard"


def test_switching_to_the_active_profile_writes_nothing(stack):
    switch(stack, "demo")
    stack.writes.clear()
    assert switch(stack, "demo").profile == "demo"
    assert stack.writes == []


def test_a_missing_mark_is_added_without_a_restart(stack):
    del stack.configmaps["prometheus-rules-standard"]["metadata"]["annotations"]
    stack.alerts = [{"labels": {"alertname": "X"}, "state": "firing"}]  # no restart: no matter
    assert switch(stack, "standard").annotation == "standard"
    assert [w[0] for w in stack.writes] == ["apply"]


@pytest.mark.parametrize("state", ["pending", "firing"])
def test_active_alerts_refuse_a_restart(stack, state):
    stack.alerts = [{"labels": {"alertname": "HighErrorRate", "service_name": "payment"},
                     "state": state}]
    with pytest.raises(alert_profile.ProfileError, match="HighErrorRate/payment"):
        switch(stack, "demo")
    assert stack.writes == []
    assert switch(stack, "demo", force=True).profile == "demo"


def test_demo_is_refused_while_a_capture_runs_but_standard_is_not(stack):
    with pytest.raises(alert_profile.ProfileError, match="capture run or batch"):
        switch(stack, "demo", busy=lambda: ["pid 7"])
    assert stack.writes == []
    switch(stack, "demo")
    assert switch(stack, "standard", busy=lambda: ["pid 7"]).profile == "standard"


def test_rules_that_never_load_are_an_error(stack):
    stack.loads = False
    with pytest.raises(alert_profile.ProfileError, match="did not load the demo rules"):
        switch(stack, "demo")


def test_capture_processes(monkeypatch):
    lines = ("1 /usr/bin/python3 chaos/inject.py run --scenario S7 --capture\n"
             "2 uv run chaos/inject.py run --scenario S7\n"
             "3 uv run chaos/batch.py --plan x\n"
             "4 uv run chaos/batch.py --dry-run\n"
             "5 /usr/bin/bash -c grep 'inject.py run --capture' notes\n")

    class Result:
        stdout = lines

    monkeypatch.setattr(alert_profile.subprocess, "run", lambda *a, **k: Result())
    assert alert_profile.capture_processes() == ["pid 1", "pid 3"]
