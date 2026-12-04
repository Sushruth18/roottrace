"""K8sClient.watch(): the streaming GET, reconnects, 410 Gone and dropped events."""

from __future__ import annotations

import json
import threading
from pathlib import Path

import httpx
import pytest

from app.telemetry.errors import TelemetryUnavailable
from app.telemetry.k8s import K8sClient, KubeConfig, WatchEvent

from .conftest import NS

PODS = f"/api/v1/namespaces/{NS}/pods"
EVENTS = f"/api/v1/namespaces/{NS}/events"
CONFIGMAPS = f"/api/v1/namespaces/{NS}/configmaps"
WATCH_FIXTURES = Path(__file__).resolve().parents[3] / "tests" / "fixtures" / "watch"


def obj(name: str, version: int, **over) -> dict:
    return {"metadata": {"name": name, "resourceVersion": str(version)}, **over}


def lines(*events: tuple[str, dict]) -> httpx.Response:
    body = "".join(json.dumps({"type": t, "object": o}) + "\n" for t, o in events)
    return httpx.Response(200, text=body)


def listing(version: int, *items: dict) -> httpx.Response:
    return httpx.Response(
        200,
        json={"metadata": {"resourceVersion": str(version)}, "items": list(items)},
    )


class Script:
    """Answers requests in order; sets `stop` when the script is used up."""

    def __init__(self, *answers) -> None:
        self.answers = list(answers)
        self.requests: list[httpx.Request] = []
        self.stop = threading.Event()
        self.pauses: list[float] = []

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if not self.answers:
            self.stop.set()
            return httpx.Response(200, text="")
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def watch(
        self, kubeconfig: Path, resource: str = "pods", version: str | None = "10"
    ) -> list[WatchEvent]:
        client = K8sClient(
            KubeConfig.load(kubeconfig), 5, transport=httpx.MockTransport(self.handle)
        )
        return list(
            client.watch(
                resource,
                NS,
                version,
                timeout_s=60,
                stop=self.stop,
                sleep=self.pauses.append,
            )
        )

    @property
    def versions(self) -> list[str | None]:
        return [r.url.params.get("resourceVersion") for r in self.requests]


def test_streaming_get_with_the_watch_parameters(kubeconfig) -> None:
    script = Script(
        lines(
            ("ADDED", obj("a", 11)),
            ("MODIFIED", obj("a", 12)),
            ("BOOKMARK", obj("", 15)),
            ("DELETED", obj("a", 16)),
        )
    )
    events = script.watch(kubeconfig)
    assert [(e.type, e.resource_version) for e in events] == [
        ("ADDED", "11"),
        ("MODIFIED", "12"),
        ("BOOKMARK", "15"),
        ("DELETED", "16"),
    ]
    assert all(e.resource == "pods" and e.at.tzinfo for e in events)
    first = script.requests[0]
    assert first.url.path == PODS and {r.method for r in script.requests} == {"GET"}
    assert dict(first.url.params) == {
        "watch": "1",
        "allowWatchBookmarks": "true",
        "resourceVersion": "10",
        "timeoutSeconds": "60",
    }
    assert first.extensions["timeout"]["read"] == 75  # past the server's timeout
    assert script.versions[1] == "16"  # reconnects from where it was


def test_without_a_version_it_lists_first(kubeconfig) -> None:
    script = Script(listing(40, obj("a", 38)), lines(("MODIFIED", obj("a", 41))))
    events = script.watch(kubeconfig, version=None)
    assert [e.type for e in events] == ["RELIST", "MODIFIED"]
    assert events[0].items == [obj("a", 38)]
    assert "watch" not in script.requests[0].url.params
    assert script.versions[1] == "40"


@pytest.mark.parametrize(
    "gone",
    [
        httpx.Response(410, json={"kind": "Status", "message": "too old"}),
        lines(("ERROR", {"kind": "Status", "code": 410, "message": "too old"})),
    ],
    ids=["http-410", "error-event-410"],
)
def test_410_gone_lists_again(kubeconfig, gone) -> None:
    script = Script(gone, listing(90, obj("b", 80)))
    events = script.watch(kubeconfig)
    assert [e.type for e in events] == ["RELIST"]
    assert events[0].items == [obj("b", 80)] and events[0].resource_version == "90"
    assert script.versions == ["10", None, "90"] and script.pauses == []


def test_network_errors_back_off_and_resume(kubeconfig) -> None:
    script = Script(
        httpx.ConnectError("refused"),
        httpx.ReadTimeout("silent"),
        httpx.Response(500, json={"message": "boom"}),
        lines(("ADDED", obj("a", 11))),
        httpx.ConnectError("refused"),
    )
    events = script.watch(kubeconfig)
    assert [e.type for e in events] == ["ADDED"]
    assert script.pauses[:4] == [1.0, 2.0, 4.0, 1.0]  # reset by a received event
    assert script.versions[:5] == ["10", "10", "10", "10", "11"]


@pytest.mark.parametrize("status", [401, 403])
def test_a_refused_token_is_raised(kubeconfig, status) -> None:
    script = Script(httpx.Response(status, json={"message": "Unauthorized"}))
    with pytest.raises(TelemetryUnavailable) as info:
        script.watch(kubeconfig)
    assert info.value.status == status and "not-a-real-token" not in str(info.value)


def test_a_server_that_hangs_up_at_once_does_not_spin(kubeconfig) -> None:
    script = Script(httpx.Response(200, text=""), httpx.Response(200, text=""))
    assert script.watch(kubeconfig) == []
    assert script.pauses[:2] == [1.0, 2.0]


def _event(name: str, version: int, **over) -> dict:
    return obj(
        name,
        version,
        involvedObject={"kind": "Pod", "name": "payment-1", "apiVersion": "v1"},
        reason="Unhealthy",
        **over,
    )


def test_tooling_events_never_leave_the_client(kubeconfig) -> None:
    tooling = _event("t", 2, reportingComponent="chaos-mesh-controller-manager")
    script = Script(
        listing(3, _event("a", 1), tooling),
        lines(("ADDED", tooling), ("ADDED", _event("b", 4))),
    )
    events = script.watch(kubeconfig, "events", None)
    assert [i["metadata"]["name"] for i in events[0].items] == ["a"]
    assert [e.object["metadata"]["name"] for e in events[1:]] == ["b"]
    assert script.requests[0].url.path == EVENTS


def test_the_cluster_ca_configmap_is_left_out(kubeconfig) -> None:
    script = Script(listing(3, obj("kube-root-ca.crt", 1), obj("order-config", 2)))
    events = script.watch(kubeconfig, "configmaps", None)
    assert [i["metadata"]["name"] for i in events[0].items] == ["order-config"]
    assert script.requests[0].url.path == CONFIGMAPS


def test_only_the_five_resources(kubeconfig) -> None:
    with pytest.raises(ValueError, match="cannot watch"):
        Script().watch(kubeconfig, "secrets")


@pytest.mark.parametrize(
    "resource", ["deployments", "replicasets", "configmaps", "pods", "events"]
)
def test_recorded_streams_parse(kubeconfig, resource) -> None:
    text = (WATCH_FIXTURES / f"{resource}.jsonl").read_text(encoding="utf-8")
    recorded = [json.loads(line) for line in text.splitlines()]
    events = Script(httpx.Response(200, text=text)).watch(kubeconfig, resource, "0")
    assert [e.type for e in events] == [line["type"] for line in recorded]
    assert "ADDED" in {e.type for e in events}
    assert events[-1].resource_version
