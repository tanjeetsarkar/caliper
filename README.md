# Caliper

Caliper is a Git-versioned semantic BI application. The initial local harness uses PostgreSQL for metadata, DuckDB for analytical seed data, FastAPI for the API, and a minimal Vite frontend.

The local DuckDB seeder creates 1,000,000 multi-tenant orders, 480,000 monthly cohort snapshots, and an additive cohort rollup, including three planted order anomalies, a calendar-month diagonal shock, and a 48-account pilot cohort.

## Local development

Requirements: Docker Compose, Python 3.12+, Node.js 22+, and GNU Make.

1. Copy `.env.example` to `.env` and replace the local JWT secret if needed.
2. Run `make up`. Compose applies PostgreSQL migrations, seeds the DuckDB warehouse, and starts the API and frontend.
3. Check `http://localhost:8000/healthz`; it reports PostgreSQL and DuckDB readiness and seeded table counts.
4. Open `http://localhost:5173`.

The containers use Docker-managed volumes for PostgreSQL and DuckDB, a local bridge with IP masquerading disabled, and loopback-only published ports. External telemetry is disabled by default. Pull/build dependencies before running in a fully disconnected environment.

## Developer commands

- `make types` generates TypeScript API types from the running FastAPI OpenAPI schema.
- `make test-security` runs JWT, tenant isolation, SQL parameterization, fail-closed loading, and masking canaries.
- `make test-analytics` runs locked-ratio, point-in-time, fan-out, and compiler-latency canaries.
- `make check` runs Ruff, mypy, and import-linter.

Test suites seed their own temporary DuckDB files, so they do not depend on or modify the local `data/` warehouse.

The semantic compiler accepts only YAML-declared fields, binds query/context values, masks PII by default, applies tenant and organizational RLS, and compiles aggregate, period-comparison, dual-timeline, and locked-ratio queries.

The frontend is intentionally a small API/type-generation scaffold; dashboard and visualization features belong to later roadmap phases.
