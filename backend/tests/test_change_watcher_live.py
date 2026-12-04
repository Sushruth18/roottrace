"""The real process against the kind cluster (marker `live`); skipped without it.

20 s with nobody changing anything: nothing is recorded, and SIGTERM ends it cleanly.
Writes to the throwaway test database only; the cluster is read as roottrace-reader.
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time

import pytest
from conftest import BACKEND_DIR
from sqlalchemy import func, select

from app.config import get_settings
from app.db.models import ChangeEvent
from app.telemetry.k8s import K8sClient, KubeConfigError

pytestmark = pytest.mark.live
RUN_S = 20


def test_idle_cluster_records_nothing_and_sigterm_is_clean(
    database_url, sessions
) -> None:
    settings = get_settings()
    try:
        client = K8sClient.from_kubeconfig(settings.k8s_kubeconfig, 5)
    except KubeConfigError as exc:
        pytest.skip(str(exc))
    if client.health() != "available":
        pytest.skip("kubernetes unreachable")
    client.close()

    env = os.environ | {"RT_DATABASE_URL": database_url, "RT_WATCH_TIMEOUT_S": "8"}
    process = subprocess.Popen(
        [sys.executable, "-m", "app.ingest.change_watcher"],
        cwd=BACKEND_DIR,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        time.sleep(RUN_S)  # long enough for every stream to be closed and reopened
        assert process.poll() is None, process.communicate()[0]
        process.send_signal(signal.SIGTERM)
        output, _ = process.communicate(timeout=15)
    finally:
        process.kill()
    assert process.returncode == 0, output
    assert "watcher.baseline " in output and "watcher.stopped " in output
    assert "change.recorded" not in output
    assert "Traceback" not in output and "stopped:" not in output
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(ChangeEvent)) == 0
