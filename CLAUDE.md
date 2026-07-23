# SmartStock AI — Project Guide

> This file is the canonical context for the project. Read it first.

## What this is
Multi-tenant SaaS for smart inventory management and predictive
maintenance across vending machines, smart shelves, and warehouses.
Tracks stock in real time, forecasts demand (ML), predicts machine
failures from sensor data, and verifies physical stock with computer
vision. **All hardware is simulated — there are no physical devices.**

## Stack
- **Backend:** FastAPI (Python), SQLAlchemy, PostgreSQL, Alembic
- **Frontend:** React + TypeScript + TailwindCSS
- **ML:** scikit-learn, XGBoost, Prophet, YOLOv8
- **Infra:** Docker, GitHub Actions, AWS free tier only
- **Dev environment:** WSL2 / Ubuntu-24.04 on Windows

## Repo layout (monorepo)
```
smartstock-ai/            <- the actual git repo (this folder)
  backend/                FastAPI app (feature-based)
    app/
      core/               config + database connection
      features/<feature>/ one folder per feature (e.g. health/)
    tests/                pytest tests
    requirements.txt      pinned dependencies
    pytest.ini            pytest config
  frontend/               React + TS (not started)
  simulator/              hardware simulator (not started, M5)
  ml/                     ML models (not started, M6+)
  docs/adr/               architecture decision records
  docker-compose.yml      Postgres 16 service
  .env / .env.example     environment configuration
```
> Note: the git repo is `smartstock-ai/`. A stray empty `backend/`
> folder may exist one level up (in the `smart inventory/` parent) —
> it is NOT part of the repo and should be ignored/deleted.

Backend uses **feature-based organisation**: `backend/app/core/`
(config, db) and `backend/app/features/<feature>/`.

## Architecture rules — do NOT violate
- Single `machines` table with a `type` enum and `config` JSONB.
  Never separate tables per machine type. (See ADR-001.)
- Variable-count data lives in its own tables keyed by `machine_id`:
  `storage_positions`, `stock`, `transactions`, `sensor_readings`,
  `stock_movements`. Never as columns on `machines`.
- `storage_positions` supports arbitrary-depth nesting via nullable
  `parent_position_id`. (See ADR-002.)
- All data scoped by `tenant_id` — strict multi-tenant isolation.
- `transactions` and `sensor_readings` are insert-only (immutable).
- `products` has both `sku` (tenant's internal code) and `barcode`
  (nullable EAN/UPC), unique per `(tenant_id, barcode)`.
- `batches` table holds expiry/lot data; `stock` references `batch_id`.
- `suppliers` and `purchase_orders` are deferred to M8.
- Secrets via environment variables only. **Never commit `.env`.**
- Conventional Commits: `feat:` / `fix:` / `docs:` / `test:` / `chore:`

See `docs/adr/` for the full reasoning behind these rules.

## Milestones
`M1` skeleton · `M2` data layer · `M3` auth+RBAC · `M4` inventory engine ·
`M5` simulator · `M6` demand forecasting · `M7` predictive maintenance ·
`M8` procurement + computer vision · `M9` frontend · `M10` production

**Do not add features or dependencies beyond the current milestone.**

## Current status — M1 complete
Phase 0 (design) complete: schema locked, ADR-001 and ADR-002 committed.

**M1 (project skeleton) is done.** What now exists:
- `docker-compose.yml` running **Postgres 16** (port 5432, healthcheck,
  named volume `postgres_data`).
- FastAPI app under `backend/app/`:
  - `core/config.py` — settings loaded from env / `.env`, builds the
    Postgres connection URL. Nothing hardcoded.
  - `core/database.py` — SQLAlchemy engine, session factory, and the
    `get_db` request dependency.
  - `features/health/router.py` — `GET /health` runs `SELECT 1` and
    returns `{"status": "ok"}`, so it verifies the DB connection.
  - `main.py` — thin app entrypoint that wires up feature routers.
- `backend/requirements.txt` — pinned dependencies.
- `backend/tests/test_health.py` — passing pytest for `/health`.
- `.gitignore`, `.env` (gitignored), `.env.example`.

Next up: **M2 (data layer)** — the schema described in the
architecture rules, with Alembic migrations.

## Development setup

### Environment configuration
Copy `.env.example` to `.env` and adjust values. `.env` is gitignored
and must never be committed. Both `docker-compose` and the backend read
these variables:
```
POSTGRES_USER, POSTGRES_PASSWORD, POSTGRES_DB, POSTGRES_HOST, POSTGRES_PORT
```

### Start Postgres
From the repo root:
```bash
docker compose up -d      # start
docker compose down       # stop (keeps the data volume)
```
> **WSL/Docker note:** Docker Desktop's WSL integration on `Ubuntu-24.04`
> is flaky — `docker` sometimes disappears from that distro. If so, run
> `docker compose` from **Windows PowerShell** instead; the published
> port 5432 is still reachable from WSL via `localhost`.

### Run the backend
```bash
cd backend
python3 -m venv .venv          # first time only (see prerequisite below)
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload  # http://localhost:8000/health
```
> **Prerequisite (Ubuntu-24.04):** `python3 -m venv` needs the
> `python3.12-venv` apt package, which is not installed by default:
> `sudo apt update && sudo apt install -y python3.12-venv`.

### Run the tests
Postgres must be running (the health test hits the database):
```bash
cd backend
source .venv/bin/activate
pytest -v
```

## Conventions
- **Commits:** Conventional Commits (`feat:`, `fix:`, `docs:`, `test:`,
  `chore:`), committed in small logical chunks.
- **Config:** environment variables only; never hardcode secrets.
- **Dependencies:** pinned in `requirements.txt`; add only what the
  current milestone needs.

## Working with the user
The user is a **beginner learning software engineering**. This project's
primary purpose is his education.
- Explain technical terms the first time they appear.
- Do not silently fix his mistakes — show the error, explain the cause,
  then fix.
- Prefer small reviewable changes over large generated dumps.
- Never add features or dependencies beyond the current milestone.
- When asked to just do something, do it, then append a short summary of
  what changed and why.
