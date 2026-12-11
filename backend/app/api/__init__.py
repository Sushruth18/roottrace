"""HTTP API. One module per area; all are mounted under /api by `create_app()`.

The API never calls Kubernetes or Gemini: it reads Postgres and enqueues jobs.
Endpoint lists in the modules are from blueprint Phase 9; owners and dates are
from the roadmap. Stub modules list full paths and have no router prefix.

Not built yet, and apply across modules:
- Rate limiting: deferred from Dec 7 until real authentication replaces the
  `get_current_user()` development shim (do not use IP-based rate limiting).
  Intended future design: 60 requests per 60 seconds per authenticated user,
  backed by a shared PostgreSQL counter with atomic updates, failing closed with
  HTTP 503 on storage failure, scoped to routes using real authenticated user
  identity (`GET /api/health` and SSE `/api/incidents/{id}/stream` exempt).
- Roles: viewer reads; responder reviews hypotheses and requests dry runs;
  approver approves actions. Three seeded local accounts come later.
"""
