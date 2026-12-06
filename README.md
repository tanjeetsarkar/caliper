# Caliper

Caliper is a Git-versioned semantic BI application. The local stack uses PostgreSQL for metadata, DuckDB for analytical data, FastAPI for the canonical query path, and a progressive React dashboard.

The local seeder creates 1,000,000 multi-tenant orders, 480,000 monthly cohort snapshots, and an additive cohort rollup, including three planted order anomalies, a calendar-month diagonal shock, and a 48-account pilot cohort.

## Local development

Requirements: Docker Compose, Python 3.12+, Node.js 22.12+, and GNU Make.

1. Copy `.env.example` to `.env` and set a local JWT secret.
2. Run `make up`. Compose applies PostgreSQL migrations, seeds the DuckDB warehouse **only if it does not already exist**, and starts the API and frontend.
3. Check `http://localhost:8000/healthz`; it reports PostgreSQL and DuckDB readiness, table counts, and semantic version.
4. Open `http://localhost:5173`, select a local persona, and sign in. Use the region chart, cohort matrix, Explorer, glossary, and annotations to explore the governed results. Save view persists the current regional filter.

The persona issuer is enabled only when the backend runs with `ENV=local`; its fixed, short-lived JWTs use the same tenant, role, and scope checks as other requests. The compliance persona is read-only for dashboards but can perform authorized governance decisions. Dashboard and annotation controls use server-verified permissions: an eligible user receives an owned sandbox view when needed and can save only their own view. Sign out before switching identities.

PostgreSQL and DuckDB use Docker-managed volumes and loopback-only published ports. Frontend source is mounted without hiding the dependencies installed in the image; rebuild with `make up` after changing its dependency lockfile. The previous `frontend_node_modules` volume, if present, is not used or deleted. `make down` preserves data. **`make seed` replaces the configured warehouse tables**; use it only when deliberately resetting a disposable warehouse.

The local bridge disables IP masquerading and external telemetry is off by default. Pull/build dependencies before running in a fully disconnected environment.

## Freshness and background jobs

`caliper_ingestion_watermarks` in the warehouse is authoritative. A producer must atomically publish the source tables, any corresponding rollup, and a watermark row in one DuckDB transaction. Use a new unique `generation` for each committed source publication, the actual UTC ingestion completion time for `published_at`, and set `rollup_table` plus `rollup_generation` only when that rollup represents the same source generation. For a source-only publication, leave the rollup generation unset: the router will use raw facts. The local seeder demonstrates this protocol.

Existing warehouses are never silently reseeded or assigned invented watermarks. Before using a pre-watermark warehouse, its data owner must verify the source and rollup and publish an authoritative watermark. Missing, invalid, future-dated, or changing watermarks fail explicitly. An `as_of_date` limits the query's business timeline; it does not freeze a historical dataset against later ingestion.

Interactive requests have a 15-second maximum timeout. Background requests return a job ID and are processed by a bounded PostgreSQL `SKIP LOCKED` worker. Claims are fenced by attempt and stale claims are recovered after three minutes; expiry and failure are persisted and audited. Jobs retain the **verified** JWT security context, not the token, and cannot execute or be read after its expiration. Reading a job also requires the same tenant, subject, roles, organization claims, and scopes as its submission; a renewed token with the same permissions may read it until the original job expires. There is no central identity-provider revocation lookup: changed permissions apply when a new token is used, but previously issued tokens remain valid until they expire.

The dashboard polls background queries found in shared links until a result or error is available. Changing views or signing out stops browser polling; already-submitted background jobs continue on the worker until they complete or expire.

The Stage 1 cache, single-flight coordination, and worker bulkhead are local to one API process. They are not distributed across replicas. Sandbox dashboards expire from the readable/writeable UI and API at their stored expiry but their rows are retained; existing dashboards with no expiry remain available.

## Phase 4 governance

The Governance workspace supports private bounded metric drafts, independent approval, protected GitHub proposals and explicit tenant-version activation, frozen results, exact reconciliation, bounded CSV and user-initiated Excel/Google Sheets refresh, adoption/SLO telemetry, and authenticated MCP tools. REST, MCP, exports, and spreadsheets share the tenant-pinned semantic and security path. Missing SLO evidence remains unknown.

**Not launch-ready:** GitHub and spreadsheet host tests are simulated; a real protected repository, deployment, production identity integration, and real spreadsheet clients still require acceptance testing. The synthetic security canary does not certify production controls. The current staging process has a maintenance constraint; see [operations](docs/operations.md).

## Guides

- [Product overview](docs/overview.md) and [local quickstart](docs/quickstart.md)
- [How-to guide](docs/how-to.md), including governance and spreadsheet workflows
- [Architecture](docs/architecture.md) and [operations / release readiness](docs/operations.md)
- [Developer guide](development.md) and [implementation roadmap](docs/blueprints/04_end_to_end_implementation_roadmap.md)

## Developer and acceptance commands

- `make types` regenerates TypeScript API types from the running backend's OpenAPI schema.
- `make test` runs backend tests; PostgreSQL integration tests skip if no test URL is supplied.
- `make test-security` and `make test-analytics` run the security and semantic canaries.
- `make test-frontend` runs the frontend component and hook tests.
- `make check` runs backend Ruff, mypy, and import-linter plus frontend ESLint and the TypeScript/Vite production build.

The ECharts bundle is lazy-loaded; Vite currently reports a chunk-size warning for that chart bundle.

For PostgreSQL-backed tests, set `CALIPER_TEST_DATABASE_URL` to an asyncpg SQLAlchemy URL for a local test database, for example `postgresql+asyncpg://<user>:<password>@localhost:5432/<database>`. The account must be able to create and drop schemas. Tests create uniquely named isolated schemas and temporary DuckDB files; they do not overwrite existing application tables.

- `make test-integration` runs all PostgreSQL integration and performance checks.
- `make sim-herd` checks 50 cold API requests, actual warehouse executions, and audit records.
- `make sim-cancel` uses real HTTP disconnects and PostgreSQL `pg_sleep` to measure interruption of started queries, including a surviving shared waiter.
- `make sim-slow` **recreates the running local backend** with `CHAOS_LATENCY_MS=2500` for visual QA; active requests and jobs may be interrupted. When finished, run `make sim-normal` to recreate the backend using the configured environment/`.env` value. Neither command deletes volumes or reseeds an existing warehouse.

The semantic compiler accepts YAML-declared fields, binds query/context values, masks PII by default, applies tenant and organizational RLS, and compiles aggregate, period-comparison, dual-timeline, and locked-ratio queries. DuckDB-WASM, production rollup scheduling, distributed caching, and unattended spreadsheet refresh remain later-phase work.
