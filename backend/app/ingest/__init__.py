"""Ways into RootTrace.

alerts.py        the one intake path for alerts (poller, manual form, k8s watcher)
grouping.py      which incident a new alert belongs to (pure, no I/O)
alert_poller.py  Prometheus alerts, read through the TelemetrySource seam

change_watcher.py (SK) will live here too.
"""
