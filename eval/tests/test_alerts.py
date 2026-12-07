"""The alert rule, on hand-made histories."""

from datetime import timedelta
from types import SimpleNamespace

from alerts import derive_alerts
from helpers import T0

from app.telemetry.models import Alert, Point, Series


def at(second: int):
    return T0 + timedelta(seconds=second)


def history(name, service, state, *seconds, severity="critical"):
    labels = {
        "alertname": name,
        "service_name": service,
        "alertstate": state,
        "severity": severity,
    }
    return Series(labels=labels, points=[Point(at=at(s), value=1) for s in seconds])


def for_state(name, service, *samples):
    """samples: (sample second, activeAt second)."""
    return Series(
        labels={"alertname": name, "service_name": service},
        points=[Point(at=at(s), value=at(a).timestamp()) for s, a in samples],
    )


def raw(series=(), states=()):
    return SimpleNamespace(alert_series=list(series), alert_for_state=list(states))


def source(*alerts):
    return SimpleNamespace(prom_alerts=lambda: list(alerts))


def filed(service="gateway", **labels):
    return Alert(
        name="UserReport",
        labels={
            "alertname": "UserReport",
            "service_name": service,
            "severity": "warning",
            "source": "manual",
            **labels,
        },
        annotations={"description": "checkout looks slow to a person"},
        state="firing",
        active_at=at(500),
        value=None,
    )


def test_empty_alerts_field_takes_the_history():
    derived = derive_alerts(
        source(),
        raw(
            [
                history("HighErrorRate", "order", "pending", 60, 75),
                history("HighErrorRate", "order", "firing", 120, 135),
                history("HighLatency", "payment", "pending", 90),  # never fired
                history("Watchdog", "prometheus", "firing", 0),  # not a shop service
            ],
            [for_state("HighErrorRate", "order", (60, 55), (120, 55), (135, 55))],
        ),
    )
    assert derived.derivation == "history"
    (alert,) = derived.alerts
    assert (alert.name, alert.service, alert.severity) == (
        "HighErrorRate",
        "order",
        "critical",
    )
    assert alert.first_fired_at == at(55)  # activeAt, not the first firing sample


def test_the_first_activation_that_fired_dates_the_alert():
    derived = derive_alerts(
        source(),
        raw(
            [history("HighErrorRate", "order", "firing", 120, 900)],
            [for_state("HighErrorRate", "order", (30, 20), (120, 55), (900, 840))],
        ),
    )
    assert derived.alerts[0].first_fired_at == at(55)


def test_the_alerts_field_is_not_used_for_prometheus_alerts():
    still_active = filed().model_copy(update={"labels": {"service_name": "order"}})
    derived = derive_alerts(source(still_active), raw())
    assert derived.alerts == () and derived.derivation == "none"


def test_a_manual_alert_keeps_four_fields_only():
    derived = derive_alerts(source(filed()), raw())
    assert derived.derivation == "manual"
    (alert,) = derived.alerts
    assert alert.model_dump() == {
        "name": "UserReport",
        "service": "gateway",
        "severity": "warning",
        "first_fired_at": at(500),
    }
    assert "manual" not in alert.model_dump_json()
    assert "slow to a person" not in alert.model_dump_json()


def test_history_and_manual_together_oldest_first():
    derived = derive_alerts(
        source(filed()), raw([history("HighErrorRate", "order", "firing", 900)])
    )
    assert derived.derivation == "history+manual"
    assert [a.name for a in derived.alerts] == ["UserReport", "HighErrorRate"]
