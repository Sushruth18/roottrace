import asyncio
import contextlib
import json
import logging
import socket

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient

from shoplite import runtime_state
from shoplite.admin import SILENT, admin_config, create_admin_app, run_silently
from shoplite.config import DEFAULT_VERSIONS, Settings
from shoplite.main import create_app

# service -> (valid update, state afterwards)
VALID = {
    "inventory": (
        {"crash_on_start": True, "crash_duration_s": 60, "query_delay_s": 0.5},
        {"crash_on_start": True, "crash_duration_s": 60, "query_delay_s": 0.5},
    ),
    "order": ({"cache_growth_kb_per_request": 512}, {"cache_growth_kb_per_request": 512}),
    "payment": ({"error_rate": 0.3}, {"error_rate": 0.3}),
}
DEFAULTS = {
    "inventory": {"crash_on_start": False, "crash_duration_s": 300, "query_delay_s": 0.0},
    "order": {"cache_growth_kb_per_request": 0},
    "payment": {"error_rate": 0.0},
}
ALL_KEYS = {key: value for update, _ in VALID.values() for key, value in update.items()}
OUT_OF_RANGE = [
    ("inventory", {"crash_duration_s": 0}),
    ("inventory", {"crash_duration_s": 3601}),
    ("inventory", {"crash_duration_s": 1.5}),
    ("inventory", {"crash_on_start": "yes"}),
    ("inventory", {"crash_on_start": 1}),
    ("inventory", {"query_delay_s": -0.1}),
    ("inventory", {"query_delay_s": 10.1}),
    ("inventory", {"query_delay_s": None}),
    ("order", {"cache_growth_kb_per_request": -1}),
    ("order", {"cache_growth_kb_per_request": 4097}),
    ("order", {"cache_growth_kb_per_request": True}),
    ("payment", {"error_rate": -0.01}),
    ("payment", {"error_rate": 1.01}),
    ("payment", {"error_rate": "0.5"}),
]


@pytest.fixture
def admin(tmp_path):
    """admin(service) -> a client for that service's admin app."""

    def _admin(service):
        settings = Settings(service_name=service, state_dir=str(tmp_path))
        return TestClient(create_admin_app(settings))

    return _admin


@pytest.mark.parametrize("service", VALID)
def test_valid_update_is_reflected_and_delete_resets(admin, service):
    client, (update, expected) = admin(service), VALID[service]
    assert client.get("/state").json() == DEFAULTS[service]
    assert client.post("/state", json=update).json() == expected
    assert client.get("/state").json() == expected
    assert client.delete("/state").json() == DEFAULTS[service]
    assert client.get("/state").json() == DEFAULTS[service]


def test_updates_merge(admin):
    client = admin("inventory")
    client.post("/state", json={"query_delay_s": 2})
    client.post("/state", json={"crash_duration_s": 10})
    assert client.get("/state").json() == DEFAULTS["inventory"] | {
        "query_delay_s": 2.0,
        "crash_duration_s": 10,
    }


@pytest.mark.parametrize("service", DEFAULT_VERSIONS)
def test_keys_of_other_services_and_unknown_keys_are_rejected(admin, service):
    client = admin(service)
    own = DEFAULTS.get(service, {})
    for key, value in ALL_KEYS.items():
        if key not in own:
            assert client.post("/state", json={key: value}).status_code == 422, key
    assert client.post("/state", json={"unknown": 1}).status_code == 422
    assert client.get("/state").json() == own


@pytest.mark.parametrize(("service", "update"), OUT_OF_RANGE)
def test_out_of_range_changes_nothing(admin, service, update):
    client = admin(service)
    # A valid key in the same request must not be applied either.
    body = VALID[service][0] | update
    assert client.post("/state", json=body).status_code == 422
    assert client.get("/state").json() == DEFAULTS[service]


@pytest.mark.parametrize("body", [b"", b"[]", b"3", b"{not json", b'{"error_rate": NaN}'])
def test_malformed_body_is_422(admin, body):
    assert admin("payment").post("/state", content=body).status_code == 422


@pytest.mark.parametrize("bind_host", ["0.0.0.0", "10.1.2.3", "::"])
def test_binds_to_loopback_whatever_bind_host_says(bind_host):
    config = admin_config(Settings(service_name="auth", bind_host=bind_host))
    assert config.host == "127.0.0.1"
    assert config.access_log is False
    assert config.log_level == SILENT > logging.CRITICAL


@pytest.mark.parametrize("service", DEFAULT_VERSIONS)
def test_main_app_does_not_describe_it(start, service):
    client, _ = start(service)
    schema = json.dumps(client.get("/openapi.json").json())
    assert not [word for word in [*ALL_KEYS, "/state"] if word in schema]
    assert client.get("/state").status_code == 404


class Capture(logging.Handler):
    def __init__(self):
        super().__init__(level=1)
        self.records = []

    def emit(self, record):
        self.records.append(record)


@pytest.fixture
def captured(caplog):
    """Every record, including any on uvicorn's loggers should they stop propagating."""
    caplog.set_level(1)
    handler = Capture()
    loggers = [logging.getLogger(n) for n in ("uvicorn", "uvicorn.error", "uvicorn.access")]
    levels = [logger.level for logger in loggers]
    for logger in loggers:
        logger.addHandler(handler)
        logger.setLevel(1)
    yield lambda: [*caplog.records, *handler.records]
    for logger, level in zip(loggers, levels, strict=True):
        logger.removeHandler(handler)
        logger.setLevel(level)


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


async def send_garbage(port: int) -> None:
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(b"not http at all\r\n\r\n")
    await reader.read()
    writer.close()


async def exercise(config: uvicorn.Config, wrap, requests) -> list[int]:
    """Run a real server in a task, send the requests and a malformed one, stop it."""
    server = uvicorn.Server(config)
    server.capture_signals = contextlib.nullcontext  # leave pytest's handlers alone
    task = asyncio.create_task(wrap(server.serve()))
    while not server.started:
        await asyncio.sleep(0.01)
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{config.port}") as client:
        statuses = [(await client.request(m, p, **kw)).status_code for m, p, kw in requests]
    await send_garbage(config.port)
    server.should_exit = True
    await task
    return statuses


async def test_real_server_writes_nothing(tmp_path, captured):
    not_a_directory = tmp_path / "file"
    not_a_directory.write_text("")
    settings = Settings(
        service_name="inventory", admin_port=free_port(), state_dir=str(not_a_directory)
    )
    statuses = await exercise(
        admin_config(settings),
        run_silently,
        [
            ("GET", "/state", {}),
            ("POST", "/state", {"json": {"query_delay_s": 1}}),
            ("DELETE", "/state", {}),  # 500: STATE_DIR is a file
            ("POST", "/state", {"json": {"unknown": 1}}),
            ("POST", "/state", {"json": {"crash_on_start": True}}),  # 500
        ],
    )
    assert statuses == [200, 200, 500, 422, 500]
    ours = [r for r in captured() if not r.name.startswith(("httpx", "httpcore", "asyncio"))]
    assert [f"{r.name}: {r.getMessage()}" for r in ours] == []
    assert [r for r in captured() if r.name == "asyncio" and r.levelno >= logging.WARNING] == []


async def test_capture_does_see_an_ordinary_server(captured):
    """Control for the test above: the same traffic to a normal server is logged."""

    async def passthrough(serving):
        await serving

    config = uvicorn.Config(
        create_app(Settings(service_name="auth")),
        host="127.0.0.1",
        port=free_port(),
        log_config=None,
        lifespan="off",
    )
    await exercise(config, passthrough, [("GET", "/healthz", {})])
    messages = [record.getMessage() for record in captured()]
    assert "Invalid HTTP request received." in messages
    assert any(message.startswith("Uvicorn running on") for message in messages)


async def test_silence_does_not_leak_into_other_tasks(captured):
    async def quiet():
        logging.getLogger("uvicorn.error").warning("inside")

    await asyncio.create_task(run_silently(quiet()))
    logging.getLogger("uvicorn.error").warning("outside")
    messages = {record.getMessage() for record in captured()}
    assert "outside" in messages and "inside" not in messages


def test_reset_releases_the_cache():
    runtime_state.update(cache_growth_kb_per_request=4)
    runtime_state.cache_receipt()
    assert runtime_state.cached_bytes() == 4096
    runtime_state.reset()
    assert runtime_state.cached_bytes() == 0
