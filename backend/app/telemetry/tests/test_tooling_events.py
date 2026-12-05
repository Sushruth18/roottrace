"""Events Chaos Mesh writes into the app's namespace never reach RootTrace.

The shape below is the structure of a real event in namespace shop during an S4 run
(2026-12-05, `kubectl get events -n shop --field-selector involvedObject.kind=PodNetworkChaos`):
structural fields only, the object renamed, no message. Its source component is
"podnetworkchaos", which does not contain "chaos-mesh": it is dropped by the involved
object's API group.
"""

from __future__ import annotations

import copy
from typing import Any

from app.ingest import platform_alerts
from app.telemetry import k8s
from app.telemetry.k8s import filter_events, is_tooling_event

POD_NETWORK_CHAOS_UPDATED: dict[str, Any] = {
    "apiVersion": "v1",
    "kind": "Event",
    "type": "Normal",
    "reason": "Updated",
    "count": 1,
    "eventTime": None,
    "firstTimestamp": "2026-12-05T08:28:08Z",
    "lastTimestamp": "2026-12-05T08:28:08Z",
    "involvedObject": {
        "apiVersion": "chaos-mesh.org/v1alpha1",
        "kind": "PodNetworkChaos",
        "name": "payment-0000000000-aaaaa",
        "namespace": "shop",
    },
    "metadata": {"name": "payment-0000000000-aaaaa.1", "namespace": "shop"},
    "reportingComponent": "",
    "reportingInstance": "",
    "source": {"component": "podnetworkchaos"},
}

POD_EVENT: dict[str, Any] = {
    "apiVersion": "v1",
    "kind": "Event",
    "type": "Normal",
    "reason": "Pulled",
    "count": 1,
    "eventTime": None,
    "firstTimestamp": "2026-12-05T08:28:08Z",
    "lastTimestamp": "2026-12-05T08:28:08Z",
    "involvedObject": {
        "apiVersion": "v1",
        "kind": "Pod",
        "name": "payment-0000000000-aaaaa",
        "namespace": "shop",
    },
    "metadata": {"name": "payment-0000000000-aaaaa.2", "namespace": "shop"},
    "reportingComponent": "kubelet",
    "reportingInstance": "",
    "source": {"component": "kubelet"},
}


def test_platform_alerts_and_the_collector_use_the_same_filter() -> None:
    # platform_alerts.observe_event drops an event with this very function before it
    # looks at it; the collector's filter_events and watch/list (_hidden) call it too.
    assert platform_alerts.is_tooling_event is k8s.is_tooling_event


def test_pod_network_chaos_updated_event_is_dropped() -> None:
    event = copy.deepcopy(POD_NETWORK_CHAOS_UPDATED)
    assert is_tooling_event(event)
    # Collector (collect_raw -> events -> filter_events): dropped and only counted.
    result = filter_events([event], since=None)
    assert result.events == [] and result.dropped == 1
    # Watch and list_raw (change watcher, bundle capture): never leaves the client.
    assert k8s._hidden("events", event)


def test_a_normal_pod_event_in_shop_is_kept() -> None:
    event = copy.deepcopy(POD_EVENT)
    assert not is_tooling_event(event)
    result = filter_events([event], since=None)
    assert result.dropped == 0
    assert [(e.kind, e.name, e.reason) for e in result.events] == [
        ("Pod", "payment-0000000000-aaaaa", "Pulled")
    ]
    assert not k8s._hidden("events", event)


def test_mixed_list_keeps_only_the_pod_event() -> None:
    items = [copy.deepcopy(POD_NETWORK_CHAOS_UPDATED) for _ in range(5)]
    items.append(copy.deepcopy(POD_EVENT))
    result = filter_events(items, since=None)
    assert result.dropped == 5
    assert [e.reason for e in result.events] == ["Pulled"]
