"""HTTP API. One module per area; all are mounted under /api by `create_app()`.

The API never calls Kubernetes or Gemini: it reads Postgres and enqueues jobs.
Endpoint lists in the modules are from blueprint Phase 9; owners and dates are
from the roadmap. Stub modules list full paths and have no router prefix.

Not built yet, and apply across modules:
- Limit: 60 requests per minute per user (MS, Dec 7).
- Roles: viewer reads; responder reviews hypotheses and requests dry runs;
  approver approves actions. Three seeded local accounts come later.
"""
