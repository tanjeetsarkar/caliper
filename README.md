# Caliper

Caliper is a Git-versioned semantic BI application. The local stack uses PostgreSQL for metadata, DuckDB for analytical data, FastAPI for the canonical query path, and a progressive React dashboard.

The local seeder creates 1,000,000 multi-tenant orders, 480,000 monthly cohort snapshots, and an additive cohort rollup, including three planted order anomalies, a calendar-month diagonal shock, and a 48-account pilot cohort.

## Local development

Requirements: Docker Compose, Python 3.12+, Node.js 22.12+, and GNU Make.

1. Copy `.env.example` to `.env` and set a local JWT secret.
2. Run `make up`. Compose applies PostgreSQL migrations, seeds the DuckDB warehouse **only if it does not already exist**, and starts the API and frontend.
3. Check `http://localhost:8000/healthz`; it reports PostgreSQL and DuckDB readiness, table counts, and semantic version.
4. Open `http://localhost:5173`, select a local persona, and sign in. Use the region chart, cohort matrix, Explorer, glossary, and annotations to explore the governed results. Save view persists the current regional filter.

The persona issuer is enabled only when the backend runs with `ENV=local`; its fixed, short-lived JWTs use the same tenant, role, and scope checks as other requests. The compliance persona is read-only. Dashboard and annotation controls use server-verified permissions: an eligible user receives an owned sandbox view when needed and can save only their own view. Sign out before switching identities.

PostgreSQL and DuckDB use Docker-managed volumes and loopback-only published ports. Frontend source is mounted without hiding the dependencies installed in the image; rebuild with `make up` after changing its dependency lockfile. The previous `frontend_node_modules` volume, if present, is not used or deleted. `make down` preserves data. **`make seed` replaces the configured warehouse tables**; use it only when deliberately resetting a disposable warehouse.

The local bridge disables IP masquerading and external telemetry is off by default. Pull/build dependencies before running in a fully disconnected environment.

## Freshness and background jobs

`caliper_ingestion_watermarks` in the warehouse is authoritative. A producer must atomically publish the source tables, any corresponding rollup, and a watermark row in one DuckDB transaction. Use a new unique `generation` for each committed source publication, the actual UTC ingestion completion time for `published_at`, and set `rollup_table` plus `rollup_generation` only when that rollup represents the same source generation. For a source-only publication, leave the rollup generation unset: the router will use raw facts. The local seeder demonstrates this protocol.

Existing warehouses are never silently reseeded or assigned invented watermarks. Before using a pre-watermark warehouse, its data owner must verify the source and rollup and publish an authoritative watermark. Missing, invalid, future-dated, or changing watermarks fail explicitly. An `as_of_date` limits the query's business timeline; it does not freeze a historical dataset against later ingestion.

Interactive requests have a 15-second maximum timeout. Background requests return a job ID and are processed by a bounded PostgreSQL `SKIP LOCKED` worker. Claims are fenced by attempt and stale claims are recovered after three minutes; expiry and failure are persisted and audited. Jobs retain the **verified** JWT security context, not the token, and cannot execute or be read after its expiration. Reading a job also requires the same tenant, subject, roles, organization claims, and scopes as its submission; a renewed token with the same permissions may read it until the original job expires. There is no central identity-provider revocation lookup: changed permissions apply when a new token is used, but previously issued tokens remain valid until they expire.

The dashboard polls background queries found in shared links until a result or error is available. Changing views or signing out stops browser polling; already-submitted background jobs continue on the worker until they complete or expire.

The Stage 1 cache, single-flight coordination, and worker bulkhead are local to one API process. They are not distributed across replicas. Sandbox dashboards expire from the readable/writeable UI and API at their stored expiry but their rows are retained; existing dashboards with no expiry remain available.

## Phase 4 governance (partial)

The Governance workspace provides owner-scoped metric drafts with sandbox previews and YAML export, GitHub pull-request proposals, maker-checker approval, immutable frozen query results, exact-value reconciliation, bounded CSV exports, adoption telemetry, and a bearer-authenticated MCP Streamable HTTP server. Background CSV exports use the existing PostgreSQL worker and are capped by the query contract; interactive CSV exports are limited to 5,000 rows. Frozen results preserve the exact bounded query result and its semantic, generation, and authorization context; they do not recreate historical warehouse state.

GitHub proposals require `GITHUB_TOKEN` and `GITHUB_REPOSITORY`; optional `GITHUB_BASE_BRANCH` and `GITHUB_DRAFTS_PATH` select the target branch and repository folder. Configure `GITHUB_WEBHOOK_SECRET` and a GitHub pull-request webhook pointed at `/api/v1/github/webhook` to record merged proposals. Keep these values in the deployment secret manager, not in source control. The MCP endpoint is mounted at `/mcp` and requires a valid bearer JWT with `mcp:connect`, plus the tool-specific catalog/query scopes.

The SLO view uses a rolling 30-day window unless noted. It reports completed-query p95 total latency (target 3 s), cache/rollup fast-path share (target 75%), successful warehouse cancellations divided by client-abort attempts (target 95%), fresh results among completed queries with freshness provenance (target 99%), and matched or reviewer-signed reconciliations divided by reconciliation runs (target 100%). Adoption metrics are median time from dashboard view to first region insight, CSV exports divided by dashboard views (alert above 15%), spinner-abandonment events divided by dashboard-tile query attempts (target 2%), and drafts merged within five business days divided by drafts mature for five business days. Semantic coverage, security-canary pass rate, and dead-tile ratio stay unknown until authoritative sources exist. Reconciliation compares the exact represented decimal values and does not apply a tolerance.

This phase is **not launch-ready**. App-managed approvals do not prevent users with direct Git or deployment access from bypassing the application; enforce equivalent branch protection and deployment policy outside Caliper. Live Excel/Google Sheets connectors are deferred; CSV is the only spreadsheet-oriented export. Semantic coverage, security canary pass rate, and dead-tile ratio remain unknown until their authoritative sources are implemented. Verify the configured GitHub provider, external MCP identity and isolation, PostgreSQL integration tests, and target deployment policies before release.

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

The semantic compiler accepts YAML-declared fields, binds query/context values, masks PII by default, applies tenant and organizational RLS, and compiles aggregate, period-comparison, dual-timeline, and locked-ratio queries. DuckDB-WASM, production rollup scheduling, distributed caching, and live spreadsheet connectors remain later-phase work.
