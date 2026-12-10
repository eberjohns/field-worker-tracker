# Field Worker Tracker (FWT)

Backend (FastAPI + PostgreSQL/PostGIS) and web dashboard (React) for a facilities company's field crews: plan who works where (base and operational planners), collect location events from the workers' phones (a separate mobile app), turn them into site visits and attendance with review, run month-end payroll with overtime and job costing, and produce 15 reports. One stack per country (UAE first).

- **Docs index:** [`docs/README.md`](docs/README.md)
- **Status, queue and open questions:** [`docs/status/PROJECT-STATUS.md`](docs/status/PROJECT-STATUS.md)
- **Mobile team pack:** [`docs/mobile/README.md`](docs/mobile/README.md)

---

## Layout

```
backend/   FastAPI app (src/fw/...), Alembic migrations, scheduler worker (`fw.worker`)
web/       React dashboard (Vite, TypeScript, Tailwind, TanStack Router)
tools/     reset, demo data and activity generator, mobile proxy, perf, OpenAPI export
infra/     init-db.sql (docker-compose.yml); backup, db init, deploy scripts, smoke test and the host nginx site for the client's server (docker-compose.vps.yml, runbook 11); edge proxy and server files for a server of our own (docker-compose.prod.yml, runbook 12)
docs/      documentation (start at docs/README.md)
.agents/   agent rules and skills
```

The compose files at the repo root (`docker-compose.yml`, `docker-compose.prod.yml`) are the only ones.

---

## Prerequisites

- [Docker](https://www.docker.com/) and Docker Compose
- [uv](https://docs.astral.sh/uv/) (manages Python 3.12)
- [Node.js](https://nodejs.org/) v22+ and [pnpm](https://pnpm.io/)

---

## Quick start (local)

```bash
cp .env.example .env
docker compose up -d db                     # PostgreSQL + PostGIS (container field-worker-tracker-db-1)

cd backend
uv sync
uv run alembic upgrade head
uv run uvicorn fw.main:app --reload --port 8000

cd ../web                                   # in a second terminal
pnpm install
pnpm dev                                    # http://localhost:5173
```

- API health: http://localhost:8000/health and http://localhost:8000/health/ready
- First sign-in: `ADMIN001` / `ChangeMe123!` after `uv run --directory backend python ../tools/reset_database.py` (local databases only).
- Demo data (mock people, eight weeks of activity): [`docs/runbooks/07-demo-data.md`](docs/runbooks/07-demo-data.md).
- Phone simulator: [`tools/mobile-proxy/README.md`](tools/mobile-proxy/README.md).
- The whole stack in containers (db, api, worker, web): `docker compose up -d`.
- TypeScript types from the OpenAPI: `cd web && pnpm run codegen:api`.

---

## Running Quality Checks

### Backend Checks

```bash
cd backend
uv run ruff check
uv run ruff format --check
uv run pyright
uv run lint-imports
uv run pytest
```

Tests never use the working database (`fw_db`). `tests/conftest.py` points the app at a separate
database whose name must end in `_test` (default `fw_test`, or set `FW_TEST_DATABASE`), and drops,
recreates and migrates it at the start of every run. It refuses to run against any other database.

### Frontend Checks

```bash
cd web
pnpm run lint
pnpm test
pnpm run build
```

