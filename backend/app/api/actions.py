"""Remediation actions. This API never writes to Kubernetes.

    GET  /api/incidents/{id}/actions
        Builds: MS, date not given.
    GET  /api/actions/{id}
        Builds: MS, date not given.
    POST /api/actions/{id}/dry-run
        Role: responder. Builds: MS with SK, Dec 8.
    POST /api/actions/{id}/approve
        body {typed_target, reason}. Role: approver. Builds: MS, Dec 6.
    POST /api/actions/{id}/block
        body {reason}. Builds: MS, Dec 6.
    POST /api/actions/{id}/cancel
        body {reason}. Builds: MS, Dec 6.

Dec 6 also covers the action catalog, the policy engine and the HMAC token bound
to the action hash. Each decision is a new `approvals` row. The blueprint does
not say which role may block or cancel.
"""

from fastapi import APIRouter

router = APIRouter(tags=["actions"])
