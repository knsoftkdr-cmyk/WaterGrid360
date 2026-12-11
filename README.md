# WaterGrid 360

Water operations platform for the **JC Nagi Reddy RWS Scheme, Tadipatri**. It reads Mirrant (IOsense) telemetry read-only and turns it into one operational picture: asset registry, data quality, incidents and work orders.

The plan is in [docs/DEVELOPMENT_PLAN.md](docs/DEVELOPMENT_PLAN.md). Progress on DATA-01 to DATA-08 is tracked in [docs/DATA_TRACKER.md](docs/DATA_TRACKER.md), which also lists the commands for import, quality checks and reconciliation. The Mirrant findings are in [docs/Mirrant_Cloud_Live_Discovery_2026-12-09.md](docs/Mirrant_Cloud_Live_Discovery_2026-12-09.md).

## Stack

| Layer | Choice |
|---|---|
| Database | Supabase Postgres + PostGIS. Telemetry goes in a table partitioned by month (`wg.observation`) |
| API | Python 3.11, FastAPI, psycopg 3 |
| Web | React 19, TypeScript, Vite, Tailwind CSS 4 |

All app tables live in the private schema `wg`. Supabase's auto REST API therefore does not expose them, and the FastAPI backend is the only way in.

We don't use TimescaleDB because Supabase deprecated it on Postgres 17. Native partitioning gives the same partition pruning.

## Layout

```
backend/          FastAPI app, migration runner, registry seed, tests
db/migrations/    SQL migrations, applied in order and once each
db/seed/          Mirrant device registry (30 devices from the live account)
frontend/         React UI
docs/             Plan and Mirrant discovery notes
mirrant_exports/  Raw CSV exports from Mirrant Cloud (not in git)
```

## First-time setup

1. **Create the Supabase connection.** Copy `.env.example` to `.env` and set `DATABASE_URL`. You can find it in Supabase under Project Settings → Database → Connection string. Use the Session pooler URI on port 5432 and add `?sslmode=require`.
2. **Set up the backend.**
   ```powershell
   cd backend
   python -m venv .venv
   .venv\Scripts\python -m pip install -r requirements-dev.txt
   .venv\Scripts\python -m app.cli setup      # runs migrations + seeds the 30 devices
   .venv\Scripts\python -m uvicorn app.main:app --port 8000
   ```
3. **Start the frontend.** Vite proxies `/api` to port 8000.
   ```powershell
   cd frontend
   npm install
   npm run dev
   ```
   Then open http://localhost:5173.

## Tests

```powershell
cd backend; .venv\Scripts\python -m pytest
cd frontend; npm run build
```
