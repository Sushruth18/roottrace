import pytest

from shoplite.services.payment import compute_charge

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
