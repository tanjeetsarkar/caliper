# Development guide

Start with the [local quickstart](docs/quickstart.md). This guide describes
working on the application rather than deploying it.

## Prerequisites and setup

Use Docker Compose, GNU Make, Python 3.12+, and Node.js 22.12+. The default
Compose ports are loopback-only: PostgreSQL 5432, API 8000, and frontend 5173.
Check for an existing stack before starting or stopping anything.

For host-side checks, from the repository root:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e './backend[dev]'
cd frontend
npm ci
cd ..
```

Copy `.env.example` to `.env` only if `.env` does not already exist. Compose
uses its own service-network database URL and data volumes. `make up` builds
images, applies Alembic migrations, and initializes a missing demo warehouse.
Frontend dependency changes require an image rebuild; the source mount does
not replace installed dependencies.

## Project map

| Area | Location |
| --- | --- |
| FastAPI endpoints and MCP | [backend/app/api](backend/app/api) |
| Contracts, policy, semantics, query router | [backend/app](backend/app) |
| PostgreSQL migrations | [backend/alembic/versions](backend/alembic/versions) |
| Platform semantic models | [semantic_models](semantic_models) |
| React dashboard and governance workspace | [frontend/src](frontend/src) |
| User-operated spreadsheet scripts | [integrations](integrations) |
| Product, operating, and historical design docs | [docs](docs) |

Changes to API contracts should update dependent callers and regenerate
`frontend/src/api/generated.ts` with `make types` while the intended backend is
running at `http://localhost:8000`. Review the generated diff.

## Validation

```sh
make test                 # PostgreSQL integration tests skip without a test URL
make test-frontend
make check                # Ruff, mypy, import-linter, ESLint, TypeScript/Vite
```

For database-backed tests, use a **test-only** PostgreSQL database and account
permitted to create and drop schemas. Set `CALIPER_TEST_DATABASE_URL` to an
asyncpg SQLAlchemy URL, then run:

```sh
make test-integration
make sim-herd
make sim-cancel
```

Tests create unique schemas and temporary DuckDB databases. They do not require
resetting the Compose application database. `make test-security` and
`make test-analytics` run focused canaries. Do not interpret skipped integration
tests as a pass. `make sim-slow` and `make sim-normal` recreate the default
Compose backend; avoid them on a shared environment.

Run `docker compose config --quiet` to validate configuration and
`git diff --check` to check whitespace. The chart bundle is lazy loaded and
Vite may report its size warning.

## Development safety

`make down` preserves data volumes. `make seed` replaces warehouse tables and
must only be used with a disposable warehouse. The local demo issuer is
enabled only with `ENV=local`; never use it for production. The Compose network
has external masquerading disabled, so a real GitHub integration requires an
appropriately networked deployment. Do not commit credentials or refresh
codes. See [architecture](docs/architecture.md) and
[operations](docs/operations.md) for release and trust boundaries.
