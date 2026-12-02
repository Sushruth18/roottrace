"""Postgres job queue and the worker process (`python -m app.workers`).

jobs.py      enqueue (used by the API and by handlers), recurring jobs
loop.py      claim, run, retry, recover, shut down
handlers.py  one function per job kind, wired up in register_handlers()

Delivery is AT LEAST ONCE: a job runs again if its worker dies, or if it takes
longer than RT_JOB_LOCK_TIMEOUT_S. Write handlers so that a second run is safe.
"""
