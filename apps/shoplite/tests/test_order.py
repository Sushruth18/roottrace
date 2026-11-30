import json

import httpx
import pytest
import respx

ORDER = {"user_id": "u-1001", "sku": "ELE-001", "quantity": 3}


def database(sql, params):
    return [(42,)] if sql.startswith("INSERT INTO orders") else []


def reserved(price=2499):
    body = {"sku": "ELE-001", "quantity": 3, "unit_price_cents": price}
    return respx.post("http://inventory:8000/reserve").respond(200, json=body)


def charge_route():
    return respx.post("http://payment:8000/charge")


def approved():
    return httpx.Response(200, json={"payment_id": "pay_1", "status": "approved"})


def statuses(pool):
    return [params[0] for sql, params in pool.statements if sql.startswith("UPDATE orders")]


@respx.mock
def test_happy_path_takes_the_price_from_inventory(start, errors):
    client, pool = start("order", database)
    reserved(price=2499)
    charge = charge_route().mock(return_value=approved())

    response = client.post("/orders", json=ORDER | {"amount_cents": 1, "unit_price_cents": 1})

    assert response.status_code == 201
    assert response.json() == {"order_id": 42, "status": "paid", "amount_cents": 7497}
    assert json.loads(charge.calls.last.request.content) == {
        "order_id": 42,
        "amount_cents": 7497,
        "currency": "USD",
    }
    assert pool.statements[0][1] == ("u-1001", "ELE-001", 3, 7497)
    assert statuses(pool) == ["paid"]
    assert errors() == []


@respx.mock
def test_payment_timeout_is_retried_once_then_500(start, errors):
    client, pool = start("order", database)
    reserved()
    charge = charge_route().mock(side_effect=httpx.ReadTimeout)

    assert client.post("/orders", json=ORDER).status_code == 500

    assert charge.call_count == 2
    assert statuses(pool) == ["failed"]
    (record,) = errors()
    assert record.getMessage() == "timeout calling payment"
    assert (record.timeout_ms, record.attempt) == (1500, 2)


@respx.mock
def test_retry_can_succeed(start, errors):
    client, pool = start("order", database)
    reserved()
    charge = charge_route().mock(side_effect=[httpx.ReadTimeout, approved()])
    assert client.post("/orders", json=ORDER).status_code == 201
    assert charge.call_count == 2
    assert statuses(pool) == ["paid"]
    assert errors() == []


@respx.mock
def test_connection_refused_is_logged_as_such(start, errors, monkeypatch):
    client, pool = start("order", database)
    reserved()
    attempts = []

    async def refuse(*args, **kwargs):
        attempts.append(args)
        # respx discards the OS error behind an exception, so raise from the client itself.
        raise httpx.ConnectError("All connection attempts failed") from ConnectionRefusedError()

    monkeypatch.setattr(client.app.state.upstreams["payment"].client, "request", refuse)

    assert client.post("/orders", json=ORDER).status_code == 500

    assert len(attempts) == 2
    assert statuses(pool) == ["failed"]
    assert [r.getMessage() for r in errors()] == ["connection refused calling payment"]


@pytest.mark.parametrize("status", [400, 422, 500, 503])
@respx.mock
def test_payment_error_response_is_not_retried(start, errors, status):
    client, pool = start("order", database)
    reserved()
    charge = charge_route().respond(status)

    assert client.post("/orders", json=ORDER).status_code == 502

    assert charge.call_count == 1
    assert statuses(pool) == ["failed"]
    (record,) = errors()
    assert record.status == status


@pytest.mark.parametrize(("status", "detail"), [(409, "insufficient stock"), (404, "unknown sku")])
@respx.mock
def test_inventory_rejection_passes_through(start, status, detail):
    client, pool = start("order", database)
    respx.post("http://inventory:8000/reserve").respond(status, json={"detail": detail})
    response = client.post("/orders", json=ORDER)
    assert (response.status_code, response.json()) == (status, {"detail": detail})
    assert pool.statements == []  # no order row, no charge


@pytest.mark.parametrize(
    ("failure", "status", "message"),
    [
        ({"side_effect": httpx.ReadTimeout}, 500, "timeout calling inventory"),
        ({"side_effect": httpx.ConnectError}, 500, "connection error calling inventory"),
        ({"return_value": httpx.Response(503)}, 502, "inventory returned HTTP 503"),
    ],
)
@respx.mock
def test_inventory_failure_is_not_retried(start, errors, failure, status, message):
    client, pool = start("order", database)
    reserve = respx.post("http://inventory:8000/reserve").mock(**failure)
    assert client.post("/orders", json=ORDER).status_code == status
    assert reserve.call_count == 1
    assert pool.statements == []
    assert [r.getMessage() for r in errors()] == [message]
