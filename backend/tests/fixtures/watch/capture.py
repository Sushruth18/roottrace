"""Dev tool: record short watch streams of namespace shop as test fixtures.

    cd backend && uv run python tests/fixtures/watch/capture.py

GET only (through ReadOnlyHTTP) as roottrace-reader. A watch from resourceVersion=0
replays the current objects as ADDED events, so each file is a real stream. Kept
small: managedFields and the last-applied annotation are removed, only the
<service>-config ConfigMaps and the payment and order objects are kept, and events
about experiment tooling are left out. Run gitleaks over backend/ afterwards.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.config import get_settings
from app.telemetry.http import ReadOnlyHTTP
from app.telemetry.k8s import WATCH_RESOURCES, KubeConfig, is_tooling_event

HERE = Path(__file__).resolve().parent
APPS = ("order", "payment")


def _keep(resource: str, item: dict[str, Any]) -> bool:
    meta = item.get("metadata") or {}
    name = meta.get("name", "")
    if resource == "events":
        return not is_tooling_event(item)
    if resource == "configmaps":
        return name in {f"{app}-config" for app in APPS}
    return any(name == app or name.startswith(f"{app}-") for app in APPS)


def _trim(item: dict[str, Any]) -> dict[str, Any]:
    meta = item.get("metadata") or {}
    meta.pop("managedFields", None)
    (meta.get("annotations") or {}).pop(
        "kubectl.kubernetes.io/last-applied-configuration", None
    )
    return item


def main() -> None:
    settings = get_settings()
    config = KubeConfig.load(settings.k8s_kubeconfig)
    http = ReadOnlyHTTP(
        "kubernetes",
        config.server,
        30,
        headers={"Authorization": f"Bearer {config.token}"},
        verify=config.ssl_context(),
    )
    for resource, group in WATCH_RESOURCES.items():
        response = http.get(
            f"{group}/namespaces/{settings.k8s_namespace}/{resource}",
            {
                "watch": 1,
                "allowWatchBookmarks": "true",
                "resourceVersion": "0",
                "timeoutSeconds": 3,
            },
            stream=True,
            read_timeout_s=30,
        )
        lines = []
        for line in response.iter_lines():
            if not line.strip():
                continue
            event = json.loads(line)
            if event["type"] == "ADDED" and _keep(resource, event["object"]):
                event["object"] = _trim(event["object"])
                lines.append(event)
            elif event["type"] == "BOOKMARK":
                lines.append(event)
        response.close()
        if resource == "events":
            lines = lines[:12]
        path = HERE / f"{resource}.jsonl"
        path.write_text(
            "".join(json.dumps(e, sort_keys=True) + "\n" for e in lines),
            encoding="utf-8",
        )
        print(f"{path.name}: {len(lines)} events, {path.stat().st_size} bytes")


if __name__ == "__main__":
    main()
