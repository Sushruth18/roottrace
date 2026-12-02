import logging

import pytest

from shoplite.services import payment
from shoplite.services.payment import compute_charge, version_tuple

CHARGE = {"order_id": 1, "amount_cents": 4998, "currency": "USD"}


@pytest.mark.parametrize("currency", ["USD", "EUR", "GBP", "INR"])
def test_approves(start, currency):
    client, _ = start("payment")
    response = client.post("/charge", json=CHARGE | {"currency": currency})
    assert response.status_code == 200
    assert response.json()["status"] == "approved"
    assert response.json()["payment_id"].startswith("pay_")


@pytest.mark.parametrize(
    "change", [{"currency": "JPY"}, {"currency": "usd"}, {"amount_cents": 0}, {"order_id": 0}]
)
def test_rejects_bad_requests(start, change):
    client, _ = start("payment")
    assert client.post("/charge", json=CHARGE | change).status_code == 422


def test_amount_is_charged_unchanged():
    assert compute_charge(4998, "INR") == 4998


# ---------------------------------------------------------------- versions


@pytest.fixture
def quick_processor(monkeypatch):
    async def instant() -> str:
        return "pay_test"

    monkeypatch.setattr(payment, "_call_processor", instant)


@pytest.fixture
def run_as(monkeypatch, start, quick_processor):
    def _run_as(version):
        monkeypatch.setenv("SERVICE_VERSION", version)
        return start("payment")[0]

    return _run_as


AMOUNTS = range(1, 91)


def test_1_4_0_charges_every_amount(run_as, errors):
    client = run_as("1.4.0")
    statuses = {amount: client.post("/charge", json=CHARGE | {"amount_cents": amount}).status_code
                for amount in AMOUNTS}  # fmt: skip
    assert set(statuses.values()) == {200}
    assert errors() == []


@pytest.mark.parametrize("version", ["1.5.0", "1.5.1", "1.10.0", "2.0.0"])
def test_from_1_5_0_a_charge_fails_exactly_when_the_amount_divides_by_three(run_as, version):
    client = run_as(version)
    for amount in AMOUNTS:
        response = client.post("/charge", json=CHARGE | {"amount_cents": amount})
        if amount % 3 == 0:
            assert response.status_code == 500, amount
            assert response.json() == {"detail": "charge failed"}
        else:
            assert response.status_code == 200, amount
            assert response.json()["status"] == "approved"


@pytest.mark.parametrize("version", ["1.4.0", "1.4.9", "0.9.0"])
def test_older_versions_do_not_round(run_as, version):
    client = run_as(version)
    assert client.post("/charge", json=CHARGE | {"amount_cents": 9}).status_code == 200


def test_a_failed_charge_is_logged_with_its_details(run_as, errors):
    client = run_as("1.5.0")
    body = {"order_id": 42, "amount_cents": 4998, "currency": "EUR"}

    assert client.post("/charge", json=body).status_code == 500

    (record,) = errors()
    assert record.getMessage() == "Charge failed: rounding error for currency EUR"
    assert record.name == "shoplite.payment"
    assert (record.order_id, record.amount_cents, record.currency) == (42, 4998, "EUR")
    assert isinstance(record.duration_ms, float) and record.duration_ms >= 0


def test_the_logged_text_for_usd(run_as, caplog):
    client = run_as("1.5.0")
    client.post("/charge", json=CHARGE)  # 4998 divides by three
    assert "Charge failed: rounding error for currency USD" in [
        record.getMessage() for record in caplog.records if record.levelno == logging.ERROR
    ]


def test_approvals_are_unchanged_in_1_5_0(run_as, caplog):
    caplog.set_level(logging.INFO)
    client = run_as("1.5.0")
    assert client.post("/charge", json=CHARGE | {"amount_cents": 4999}).status_code == 200
    (record,) = [r for r in caplog.records if r.getMessage() == "charge approved"]
    assert record.amount_cents == 4999


def test_versions_compare_numerically_not_as_text():
    assert version_tuple("1.10.0") > version_tuple("1.5.0")
    assert "1.10.0" < "1.5.0"  # the string comparison this avoids
    assert version_tuple("1.5.0") == (1, 5, 0)
    assert version_tuple("v2.0") == (2, 0)
    assert version_tuple("1.5.0-rc1") == (1, 5, 0)
    assert version_tuple("") == version_tuple("latest") == ()


def test_compute_charge_without_a_version_is_unchanged():
    assert compute_charge(9, "USD") == 9
