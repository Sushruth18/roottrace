# Contracts

Shared JSON Schemas (draft 2020-12). Owners: TG + MS (see `.github/CODEOWNERS`); both review every change.

| File | What it is |
|---|---|
| `schemas/investigation_result.schema.json` | Structured answer Gemini returns. Generated from `backend/app/ai/schemas.py`; do not edit by hand. |
| `schemas/evidence_item.schema.json` | One stored evidence record (database and API). Hand-written. |
| `mocks/` | Frontend mocks generated from these schemas (not yet populated). |

Pack items in `backend/app/ai/fixtures/` are a compact projection of EvidenceItem sent to Gemini (`at` = `ts_start`; summary text + `data` go into `summary`). TG owns them; they are not a contract.

Rules:
- Changes go in a contracts-only PR.
- To regenerate the InvestigationResult schema after changing `schemas.py`, run from the repo root:
  `cd backend && uv run python -m app.ai.scripts.export_contracts`
- `cd backend && uv run pytest app/ai` fails if the committed file differs from a fresh export.
