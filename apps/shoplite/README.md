# ShopLite

The demo shop RootTrace investigates. One codebase, six services (gateway, auth, catalog, order,
payment, inventory); `SERVICE_NAME` picks which one a process runs.

```
gateway -> auth, catalog, order
order   -> inventory, payment
catalog, inventory, order -> Postgres
```

## Endpoints
Every service also has `/healthz` and `/readyz`.

| Service | Endpoint | Notes |
|---|---|---|
| gateway | `POST /api/login` `{username}` | returns `{token}` |
| gateway | `GET /api/products?category=` | |
| gateway | `POST /api/orders` `{sku, quantity 1-10}` | `Authorization: Bearer <token>`; 201 on success |
| auth | `POST /login`, `POST /verify` | seeded usernames in `services/auth.py`; sessions in memory |
| catalog | `GET /products`, `GET /products/{sku}` | at most 50 |
| inventory | `POST /reserve` | 404 unknown sku, 409 insufficient stock; low stock is topped up every 30 s |
| payment | `POST /charge` | fake processor, 20-80 ms |
| order | `POST /orders` | reserve, insert `pending`, charge, mark `paid` or `failed` |

Timeouts: gateway to anything 2000 ms, order to inventory 500 ms, order to payment 1500 ms with one
retry on timeout or connection error. The gateway can therefore return 504 while order is still
waiting on payment.

## Run locally
Needs uv and a Postgres 16 on `localhost:5433`. Run these from `apps/shoplite/`.

```bash
uv sync

# Once, and again after changing sql/ or to restore stock levels.
# PGPASSWORD is your Postgres superuser password.
PGPASSWORD=... uv run python scripts/db_apply.py

uv run python scripts/run_local.py      # Ctrl+C stops all six
uv run pytest                           # no database needed
```

| Service | gateway | auth | catalog | order | payment | inventory |
|---|---|---|---|---|---|---|
| Port | 8101 | 8102 | 8103 | 8104 | 8105 | 8106 |
| Admin port | 9101 | 9102 | 9103 | 9104 | 9105 | 9106 |

To run a single service: `SERVICE_NAME=auth uv run python -m shoplite.main`
(defaults to ports 8000 and 9000).

## Configuration
Environment variables only; the full list with defaults is in `shoplite/config.py`.
Database role passwords are generated into `.local/db.env` (git-ignored).

## Rules
- Logs are one JSON object per line on stdout.
- Nothing in `shoplite/`, `sql/` or `scripts/` may use experiment vocabulary (see the leak audit in
  the root `CLAUDE.md`). `tests/test_leak_words.py` enforces it.
- Start services with `python -m shoplite.main`, never by file path: `shoplite/logging.py` would
  shadow the standard library's `logging`.
- Schema changes go in `sql/init.sql`, which must stay plain SQL and safe to re-run.
  `CREATE TABLE IF NOT EXISTS` will not alter an existing table.
