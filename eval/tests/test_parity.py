"""The harness's RT request against devrun's, as the SDK would put them on the wire.

Both real code paths run, each building its own RealTransport; the HTTP client is
stopped just before the network. They may differ only as listed in KNOWN.

Intended differences that never reach the wire: RT may use 3 attempts (devrun 1), the
harness turns the fallback model off, and the investigation IDs differ.
"""

import json
import socket

import httpx
import httpx2
import pytest
import run_eval as harness
from app.ai import devrun
from app.ai.llm_config import GeminiSettings
from helpers import DEV_BUNDLE, DEV_RUN
from systems.rt import RT

# The values of .env.example, given directly: no .env is read.
ENV = {
    "GEMINI_API_KEY": "test",
    "RT_MODEL_INVESTIGATE": "gemini-3.6-flash",
    "RT_MODEL_LIGHT": "gemini-3.5-flash-lite",
    "RT_GEMINI_TIMEOUT_MS": "30000",
    "RT_GEMINI_FALLBACK": "true",
}

# (devrun, harness). The harness fixes a 120 s timeout, which the SDK also sends to
# Gemini as the server deadline.
KNOWN = {
    "header x-server-timeout": ("30", "120"),
    "client timeout": (
        dict.fromkeys(("connect", "read", "write", "pool"), 30.0),
        dict.fromkeys(("connect", "read", "write", "pool"), 120.0),
    ),
}


@pytest.fixture
def wire(monkeypatch):
    """The requests the SDK tried to send. Every one is answered 400: no retry."""
    sent = []

    def stop(library):
        def send(_client, request, **_kwargs):
            sent.append(
                {
                    "method": request.method,
                    "url": str(request.url),
                    "body": json.loads(request.content),
                    "client timeout": request.extensions["timeout"],
                    **{f"header {k.lower()}": v for k, v in request.headers.items()},
                }
            )
            error = {"error": {"code": 400, "message": "stopped by the test"}}
            return library.Response(400, json=error, request=request)

        return send

    def no_network(*_args, **_kwargs):
        raise AssertionError("a test tried to reach the network")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    for library in (httpx, httpx2):
        monkeypatch.setattr(library.Client, "send", stop(library))
    monkeypatch.delenv("RT_ENV", raising=False)  # both refuse real clients in test
    return sent


def test_the_harness_sends_devruns_request(wire, monkeypatch, tmp_path):
    base = GeminiSettings.from_env(ENV | {"RT_LLM_CALL_LOG": str(tmp_path / "c.jsonl")})
    monkeypatch.setattr(devrun, "_load_settings", lambda: base)
    devrun.run(DEV_RUN, role="light", out_root=tmp_path / "devruns")
    harness.run_eval(
        systems=[RT()],
        run_ids=[DEV_RUN],
        settings=base,
        out=tmp_path / "eval",
        bundle_dir=DEV_BUNDLE.parent,
        git=("abc1234", False),
        log=lambda _m: None,
    )
    assert len(wire) == 2
    dev, evaluated = wire
    differs = {
        name: (dev.get(name), evaluated.get(name))
        for name in dev.keys() | evaluated.keys()
        if dev.get(name) != evaluated.get(name)
    }
    assert differs == KNOWN
