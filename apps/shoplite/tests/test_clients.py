import httpx
import pytest
import respx
from fastapi import Request
from fastapi.testclient import TestClient

from shoplite.clients import UpstreamTimeout, UpstreamUnavailable, create_upstreams
from shoplite.config import Settings
from shoplite.main import create_app


def timeouts(service: str) -> dict[str, int]:
    upstreams = create_upstreams(Settings(service_name=service))
    return {name: upstream.timeout_ms for name, upstream in upstreams.items()}


def test_call_graph_and_timeouts():
    assert timeouts("gateway") == {"auth": 2000, "catalog": 2000, "order": 2000}
    assert timeouts("order") == {"inventory": 2000, "payment": 1500}
    for leaf in ("auth", "catalog", "payment", "inventory"):
        assert timeouts(leaf) == {}


@pytest.mark.parametrize(
    ("raised", "expected", "message"),
    [
        (httpx.ReadTimeout, UpstreamTimeout, "upstream payment timed out after 1500 ms"),
        (httpx.ConnectError, UpstreamUnavailable, "payment service unavailable"),
    ],
)
@respx.mock
async def test_transport_errors_are_mapped(raised, expected, message):
    respx.get("http://payment:8000/x").mock(side_effect=raised)
    payment = create_upstreams(Settings(service_name="order"))["payment"]
    with pytest.raises(expected, match=message):
        await payment.request("GET", "/x")
    await payment.aclose()


@respx.mock
def test_upstream_error_becomes_a_response():
    respx.get("http://payment:8000/x").mock(side_effect=httpx.ReadTimeout)
    app = create_app(Settings(service_name="order", db_host="127.0.0.1", db_port=1))

    @app.get("/probe")
    async def probe(request: Request):
        await request.app.state.upstreams["payment"].request("GET", "/x")

    with TestClient(app) as client:
        response = client.get("/probe")
    assert response.status_code == 504
    assert response.json() == {"detail": "upstream payment timed out after 1500 ms"}
