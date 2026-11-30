import json

import httpx
import pytest
import respx

AUTH = {"Authorization": "Bearer abc123"}
ORDER = {"sku": "ELE-001", "quantity": 2}


def verified(mock):
    mock.post("http://auth:8000/verify").respond(200, json={"user_id": "u-1001"})


@respx.mock
def test_happy_path_sends_the_verified_user_and_no_price(start, errors):
    client, _ = start("gateway")
    verified(respx)
    created = {"order_id": 7, "status": "paid", "amount_cents": 4998}
    order = respx.post("http://order:8000/orders").respond(201, json=created)

    response = client.post("/api/orders", json=ORDER | {"amount_cents": 1}, headers=AUTH)

    assert (response.status_code, response.json()) == (201, created)
    assert json.loads(order.calls.last.request.content) == ORDER | {"user_id": "u-1001"}
    assert errors() == []


@pytest.mark.parametrize(
    "headers", [{}, {"Authorization": "abc123"}, {"Authorization": "Bearer "},
                {"Authorization": "Bearer " + "x" * 200}],
)  # fmt: skip
@respx.mock
def test_missing_token_is_401_without_calling_anyone(start, headers):
    client, _ = start("gateway")
    response = client.post("/api/orders", json=ORDER, headers=headers)
    assert response.status_code == 401
    assert not respx.calls


@respx.mock
def test_rejected_token_is_401(start, errors):
    client, _ = start("gateway")
    respx.post("http://auth:8000/verify").respond(401, json={"detail": "invalid token"})
    assert client.post("/api/orders", json=ORDER, headers=AUTH).status_code == 401
    assert errors() == []


@pytest.mark.parametrize(
    ("failure", "status", "cause"),
    [
        ({"return_value": httpx.Response(500)}, 502, "HTTP 500"),
        ({"side_effect": httpx.ReadTimeout}, 504, "timed out after 2000 ms"),
        ({"side_effect": httpx.ConnectError}, 502, "connection error"),
    ],
)
@respx.mock
def test_downstream_failures(start, errors, failure, status, cause):
    client, _ = start("gateway")
    verified(respx)
    respx.post("http://order:8000/orders").mock(**failure)

    response = client.post("/api/orders", json=ORDER, headers=AUTH)

    assert response.status_code == status
    (record,) = errors()
    assert record.upstream == "order" and cause in record.getMessage()


@respx.mock
def test_downstream_4xx_is_relayed(start, errors):
    client, _ = start("gateway")
    verified(respx)
    respx.post("http://order:8000/orders").respond(409, json={"detail": "insufficient stock"})
    response = client.post("/api/orders", json=ORDER, headers=AUTH)
    assert (response.status_code, response.json()) == (409, {"detail": "insufficient stock"})
    assert errors() == []


@pytest.mark.parametrize("quantity", [0, 11])
def test_quantity_limits(start, quantity):
    client, _ = start("gateway")
    with respx.mock:
        verified(respx)
        response = client.post("/api/orders", json=ORDER | {"quantity": quantity}, headers=AUTH)
    assert response.status_code == 422


@respx.mock
def test_login_and_products_are_forwarded(start):
    client, _ = start("gateway")
    respx.post("http://auth:8000/login").respond(200, json={"token": "t"})
    products = respx.get("http://catalog:8000/products").respond(200, json={"products": []})
    assert client.post("/api/login", json={"username": "alice"}).json() == {"token": "t"}
    assert client.get("/api/products?category=home").json() == {"products": []}
    assert products.calls.last.request.url.params["category"] == "home"
