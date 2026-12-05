# 02. Caliper MVP Tech Stack, Software Trade-Offs & Repository Structure

> **Goal:** Build a production-grade Stage 1 **Caliper** MVP that boots locally in under 60 seconds with a single `docker compose up`, cleanly supports multiple business domains (SaaS, E-Commerce, Operations, Banking) via YAML templates, and can be deployed either in the cloud or inside a zero-egress air-gapped enterprise VPC.

---

## 1. Tech Stack Decisions (Informed by Open-Source BI & Adoption Reality)

Our analysis of Apache Superset, Metabase, Lightdash, Rill, Evidence, and Cube—combined with real-world organizational adoption bottlenecks—drove each stack choice for Caliper:
*   **Adopt from Superset:** Stateless web tier, Apache ECharts power, SQL pushdown, and MCP readiness. **Avoid:** Heavy multi-container Redis + Celery + WebSocket requirements just to run locally.
*   **Adopt from Lightdash & Cube:** Git-versioned YAML semantic models preventing metric drift. **Avoid:** Forcing non-technical analysts to learn raw Git commands on Day 1 (solved via our **Visual Metric Draft Mode**).
*   **Adopt from Rill:** Embedded **DuckDB** for sub-second local development and pre-aggregated cohort rollups. **Avoid:** Splitting local vs. team sharing into incompatible architectures.
*   **Adopt from Metabase & Evidence:** Progressive-disclosure UX, plain-English context, and governed spreadsheet/narrative outputs. **Avoid:** Locking RLS, masking, and governance behind paid walls.

### Stage 1 MVP Tech Stack Matrix

| Layer | Selected Technology | Why This Choice Wins for MVP & Smooth Adoption | Rejected Alternative & Why | Upgrade Trigger (Stage 2/3) |
| :--- | :--- | :--- | :--- | :--- |
| **Backend Framework** | **Python 3.12 + FastAPI + Pydantic v2** | Async-native (essential for cancellation & single-flight), strict contract schemas, rich data ecosystem (`sqlglot`, `duckdb`, `mcp`). | Flask/Django (sync-first); Node.js (weaker SQL AST & analytical ecosystem). | Horizontally scale stateless replicas behind an internal load balancer. |
| **SQL & Guardrail Compiler** | **SQLGlot** | Pure Python AST builder across 20+ SQL dialects; cleanly compiles locked-ratio CTEs, column masking, and `as_of_date` snapshots without string-concatenation SQL injection. | Raw Jinja/SQL strings (fragile & injection-prone); ORM-only query builders (poor cohort CTE support). | Add warehouse-specific partition-pruning optimizer rules. |
| **Local Analytical Engine** | **DuckDB (Embedded File)** | Columnar, vectorized engine querying 1M+ rows in milliseconds locally—also doubles as a Stage 3 pre-aggregated cohort rollup engine. | Requiring paid cloud Snowflake/BigQuery in local dev (blocks offline work & slows CI). | Plug in Snowflake / BigQuery / ClickHouse / Trino via `WarehouseAdapter`. |
| **Metadata, Approvals & Queue** | **PostgreSQL 16 (`asyncpg`)** | Stores dashboards, audit logs, Maker-Checker approvals, frozen snapshots, reconciliation logs, and `SKIP LOCKED` async jobs. **Zero Redis/Celery needed on Day 1.** | SQLite (weak concurrent locking); MongoDB (weak transactional constraints like `checker != maker`). | Add Redis when running $> 1$ API replica or $> 100$ concurrent users. |
| **Stage 1 Cache** | **In-Process `cachetools` + `asyncio` Single-Flight** | Zero operational moving parts; proves freshness/as-of cache keys and single-flight coalescing locally immediately. | Redis on Day 1 (unnecessary complexity for single-node MVP). | Swap `CacheStore` adapter to `RedisCacheStore`. |
| **Frontend Framework** | **React 19 + TypeScript + Vite** | Instant HMR, zero-egress static build (runs cleanly inside air-gapped corporate VPCs), auto-typed against FastAPI OpenAPI specs. | Next.js SSR (extra server tier unnecessary for an interactive stateful BI SPA). | Serve static bundle via internal Nginx or CDN. |
| **Data Fetching & Cancellation** | **TanStack Query (React Query)** | Native `AbortController` cancellation on rapid filter clicks, automatic SWR updates, and request deduplication. | Raw `useEffect` + `fetch` (race-condition bugs); heavy Redux boilerplate. | Stay on TanStack Query. |
| **Visualization Engine** | **Apache ECharts** | High-speed Canvas rendering (50K+ points), built-in `markPoint` annotations, heatmaps for Cohort Triangles, Apache 2.0 license. | Chart.js (weak cohort/matrix support); raw D3 (slow to build standard BI primitives). | Optionally add Deck.gl for geospatial branch/store maps. |
| **UI Primitives & Styling** | **Tailwind CSS + Radix UI** | Accessible popovers (for inline Glossary & Provenance), restrained semantic color tokens, clean slide-over drawers. | Material UI / Ant Design (visual clutter that competes with data signals). | Stay on Tailwind + Radix. |
| **Client-Side Slicing** | **`@duckdb/duckdb-wasm` (Lazy Loaded)** | Loaded only inside Explorer/Cohort Drill-Down views—gives sub-50ms local sorting/filtering without slowing initial page load. | Eager WASM loading (adds 3–5 MB startup penalty). | Add dedicated Web Worker pool for multi-tab analysis. |
| **Spreadsheet & AI Interop** | **OpenAPI CSV/JSON Feed + Python MCP SDK** | Gives Finance a governed Live Spreadsheet Connector (curing the Excel shadow-BI reflex) and AI agents safe Metric Catalog access. | Letting users scrape raw DB tables or write raw Text-to-SQL. | Add native Excel/Google Sheets add-in wrapper over `/api/v1/sheets`. |
| **Observability & Load Testing** | **OpenTelemetry + Structlog + Locust** | Standardized tracing + Python load testing to simulate Monday-morning traffic spikes locally before production launch. | Unstructured print logs (impossible to measure SLOs). | Export OTLP traces to corporate Prometheus/Tempo/Datadog. |

---

## 2. Clean Modular Monolith Repository Structure

Folder boundaries enforce our five architectural layers plus opt-in governance and adoption modules. **Strict Dependency Rule:** Imports flow strictly downward (`api` $\rightarrow$ `router` $\rightarrow$ `semantic` $\rightarrow$ `core`).

~~~text
caliper/
├── Makefile                        # Developer commands (make up, make seed, make test-prod)
├── docker-compose.yml              # Zero-egress local stack (Postgres + Backend + Frontend)
├── docker-compose.sim.yml          # Production stress overlay (Locust load gen + Chaos latency)
├── .env.example                    # Documented environment config
│
├── semantic_models/                # GIT-VERSIONED BUSINESS TRUTH (Layer 3)
│   ├── project.yaml                # Global timezone, data sources, default governance settings
│   ├── glossary.yaml               # Multi-audience terminology definitions (Stakeholder/Analyst/Dev)
│   ├── models/
│   │   ├── orders.yaml             # Starter transactional model (E-Commerce / Retail)
│   │   ├── cohort_performance.yaml # Dual-timeline cohort template (SaaS Retention / Loan Vintages)
│   │   └── slo_telemetry.yaml      # Self-monitoring model querying Caliper's own audit logs!
│   └── tests/
│       └── test_semantic_rules.py  # CI validation: schema, fan-out guards, locked-ratio math
│
├── backend/                        # PYTHON / FASTAPI MODULAR MONOLITH
│   ├── pyproject.toml              # Dependencies + ruff + mypy + pytest + import-linter
│   ├── Dockerfile                  # Self-contained offline-friendly image (zero external runtime calls)
│   ├── alembic/                    # PostgreSQL migrations (dashboards, approvals, snapshots, audits)
│   └── app/
│       ├── main.py                 # FastAPI entrypoint, startup YAML validation, OTel hooks
│       ├── config.py               # Strict Pydantic Settings
│       │
│       ├── core/                   # SHARED CONTRACTS & PROTOCOLS (Zero internal imports)
│       │   ├── contracts.py        # QueryIntent, QueryResult, Provenance, SecurityContext, GlossaryTerm
│       │   ├── errors.py           # Typed errors (PolicyViolation, UnsafeFanOut, ApprovalRequired)
│       │   └── protocols.py        # CacheStore, JobQueue, WarehouseAdapter, AuthProvider, GitDraftProvider
│       │
│       ├── gateway/                # LAYER 2: Security, Identity, Governance & Audit
│       │   ├── auth.py             # Stateless JWT verification + hierarchical org_unit claims
│       │   ├── approvals.py        # Opt-in Maker-Checker four-eyes gate (tier='regulated')
│       │   ├── rate_limit.py       # Per-tenant concurrency semaphore
│       │   └── audit.py            # Async writer to query_audit_logs
│       │
│       ├── semantic/               # LAYER 3: Semantic Graph, Guards & SQLGlot Compiler
│       │   ├── loader.py           # Loads models/*.yaml & glossary.yaml; computes Git SHA
│       │   ├── graph.py            # Join path resolver & Fan-Out / Chasm Trap validator
│       │   ├── rls.py              # Fail-closed RLS predicates + PII column-masking rewriter
│       │   ├── guards.py           # Mandatory grain-guard & low-sample-size evaluator
│       │   └── compiler.py         # Dual-timeline, locked_ratio CTEs, as_of_date -> SQLGlot SQL
│       │
│       ├── router/                 # LAYER 4: Cache, Rollups, Single-Flight & Cancellation
│       │   ├── cache_key.py        # Tenant + RLS + Semantic SHA + Freshness + as_of_date SHA-256 key
│       │   ├── rollup_matcher.py   # Routes compatible cohort queries to additive rollup tables
│       │   ├── memory_cache.py     # Stage 1 In-Memory LRU + Asyncio Single-Flight
│       │   ├── cancellation.py     # Maps client_request_id -> active DB interrupt handle
│       │   ├── job_queue.py        # Stage 1 Postgres SKIP LOCKED async job worker
│       │   └── executor.py         # Canonical ExecuteQuery(QueryIntent, SecurityContext) pipeline
│       │
│       ├── adapters/               # LAYER 5: External Compute & Metadata Persistence
│       │   ├── metadata_db.py      # Dashboards, annotations, approvals, frozen snapshots, reconciliation
│       │   ├── duckdb_adapter.py   # Local engine + additive rollup engine (with conn.interrupt())
│       │   ├── postgres_adapter.py # Postgres analytical engine (with pg_cancel_backend())
│       │   └── chaos_wrapper.py    # Dev-only latency/fault injector for testing UX resilience
│       │
│       ├── api/                    # THIN ENTRYPOINTS (All call executor.py)
│       │   ├── v1/
│       │   │   ├── query.py        # POST /api/v1/query/execute & GET /api/v1/query/jobs/{id}
│       │   │   ├── catalog.py      # Approved models, metrics & 3-audience glossary search
│       │   │   ├── dashboards.py   # Progressive dashboards, sandbox expiry & annotations
│       │   │   ├── drafts.py       # Visual Metric Draft -> YAML generator / Git PR bridge
│       │   │   ├── approvals.py    # Maker-Checker queue & Immutable Snapshot freeze endpoints
│       │   │   ├── reconcile.py    # Onboarding Shadow Dual-Run reconciliation diff endpoints
│       │   │   ├── sheets.py       # Governed Live Spreadsheet Connector (CSV/JSON with RLS)
│       │   │   └── exports.py      # Audited CSV export (feeds Trust Gap Export-to-View SLO)
│       │   └── mcp/
│       │       └── server.py       # Governed MCP Server (catalog, glossary, run_metric_query)
│       │
│       └── scripts/
│           └── seed_local_data.py  # Seeds 1M multi-tenant rows + cohort snapshots + rollup cube
│
├── frontend/                       # LAYER 1: React + TypeScript + ECharts SPA
│   ├── package.json
│   ├── vite.config.ts
│   ├── src/
│   │   ├── api/
│   │   │   ├── client.ts           # Typed fetch passing AbortSignal & JWT
│   │   │   └── generated.ts        # Auto-generated types from FastAPI OpenAPI spec
│   │   ├── hooks/
│   │   │   ├── useQueryIntent.ts   # TanStack Query with AbortController, SWR & URL sync
│   │   │   └── useEdgeSlice.ts     # Lazy-loaded DuckDB-WASM explorer slicing
│   │   ├── components/
│   │   │   ├── tiles/
│   │   │   │   ├── KpiCard.tsx           # Pre-attentive variance + sparkline + certification shield
│   │   │   │   ├── ChartTile.tsx         # ECharts wrapper with all 4 mandatory behavioral states
│   │   │   │   ├── CohortMatrixTile.tsx  # Cohort curves/triangle + diagonal shock highlight + low-N dim
│   │   │   │   └── ProvenancePopover.tsx # 1-click "Explain This Number" + 3-audience glossary links
│   │   │   ├── adoption/
│   │   │   │   ├── MetricDraftModal.tsx  # Analyst-friendly Visual Metric Builder -> YAML PR
│   │   │   │   ├── ReconciliationPanel.tsx # Side-by-side Legacy vs. Caliper cutover diff view
│   │   │   │   └── GlossaryLookup.tsx    # Global plain-English terminology search drawer
│   │   │   ├── annotations/
│   │   │   │   └── PointAnnotation.tsx   # Contextual chart pins
│   │   │   └── layout/
│   │   │       └── ProgressiveDashboard.tsx # 3-Tier Overview -> Breakdown -> Explorer Drawer
│   │   └── pages/
│   │       ├── DashboardView.tsx
│   │       ├── ExplorerDrawer.tsx
│   │       ├── ApprovalQueueView.tsx     # Opt-in Maker-Checker sign-off screen
│   │       └── SloHealthView.tsx         # Self-monitoring 3-Pillar SLO & Adoption Health Dashboard
│
└── tests/                          # PRODUCTION-SCENARIO VERIFICATION SUITES
    ├── security/
    │   ├── test_tenant_isolation.py # Mandatory 100% cross-tenant & SQLi canary suite
    │   ├── test_column_masking.py   # Verifies PII redaction without 'pii:unmask' scope
    │   └── test_maker_checker.py    # Verifies self-approval is structurally blocked by DB & API
    ├── analytics/
    │   ├── test_locked_ratios.py    # Verifies static cohort denominators resist filter drift
    │   └── test_point_in_time.py    # Verifies historical as_of_date reproducibility
    ├── integration/
    │   ├── test_cancellation.py     # Verifies AbortController kills active DB queries
    │   └── test_single_flight.py    # Verifies 50 concurrent hits = 1 DB execution
    └── load/
        └── locustfile.py            # Simulates Monday 9:00 AM traffic spike
~~~

---

## 3. Running Locally & Multi-Domain Seeding in 60 Seconds

### Multi-Domain Local Seed Data (`seed_local_data.py`)
To verify that Caliper stays simple across very different business models, `seed_local_data.py` builds a deterministic local DuckDB file (`./data/local_warehouse.duckdb`) in ~5 seconds containing:
1.  **1,000,000 Transactional Order Rows** (`fct_orders`) split across two isolated tenants (`acme_corp` and `globex_inc`) with 4 regions and 3 planted anomalies.
2.  **480,000 Monthly Account Cohort Snapshots** (`fct_account_monthly_snapshots`) + a materialized **Additive Rollup Cube** (`rollup_cohort_additive`) containing 24 starting cohorts, 2 contract terms (`12_months`, `36_months`), a planted **diagonal calendar shock** (a macro event impacting all cohorts simultaneously in Month 18), and one intentionally small pilot cohort ($N = 48$) to test low-sample-size UI warnings.
3.  **Four Dev Personas** (enabled strictly when `ENV=local`):
    *   `Acme Executive` (`acme_corp`, full access, masked PII).
    *   `Acme Regional Manager` (`acme_corp`, scoped to `BRANCH_401`, `BRANCH_402`).
    *   `Acme Compliance Checker` (`acme_corp`, holds `approver` + `pii:unmask` scopes for testing Maker-Checker & masking).
    *   `Globex Analyst` (`globex_inc`, completely isolated tenant).

### Zero-Egress Local Docker Compose Blueprint

~~~yaml
# docker-compose.yml
services:
  postgres:
    image: postgres:16-alpine
    environment:
      POSTGRES_DB: caliper_meta
      POSTGRES_USER: caliper
      POSTGRES_PASSWORD: localdevpassword
    ports: ["5432:5432"]
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U caliper -d caliper_meta"]
      interval: 3s
      retries: 10

  backend:
    build: ./backend
    ports: ["8000:8000"]
    environment:
      ENV: local
      METADATA_DB_URL: postgresql+asyncpg://caliper:localdevpassword@postgres:5432/caliper_meta
      DUCKDB_PATH: /data/local_warehouse.duckdb
      SEMANTIC_DIR: /semantic_models
      JWT_SECRET: local-dev-only-secret-change-in-prod
      CHAOS_LATENCY_MS: ${CHAOS_LATENCY_MS:-0}
      DISABLE_EXTERNAL_TELEMETRY: "true" # Air-gap / VPC friendly by default
    volumes:
      - ./backend:/app
      - ./semantic_models:/semantic_models:ro
      - ./data:/data
    depends_on:
      postgres:
        condition: service_healthy
    command: >
      sh -c "alembic upgrade head &&
             python -m app.scripts.seed_local_data &&
             uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload"

  frontend:
    image: node:22-alpine
    working_dir: /app
    ports: ["5173:5173"]
    volumes:
      - ./frontend:/app
    environment:
      VITE_API_BASE_URL: http://localhost:8000
    command: sh -c "npm install && npm run dev -- --host 0.0.0.0"
~~~

### Developer `Makefile` Ergonomics
*   `make up` — Boots Postgres, runs migrations, seeds multi-domain DuckDB data, starts FastAPI + Vite.
*   `make types` — Regenerates `frontend/src/api/generated.ts` from FastAPI OpenAPI schemas.
*   `make test-security` — Runs cross-tenant isolation, column masking, and Maker-Checker self-approval rejection tests.
*   `make test-analytics` — Runs locked-ratio denominator stability, point-in-time reproducibility, and fan-out rejection tests.
*   `make sim-slow` — Boots with `CHAOS_LATENCY_MS=2500` to QA Stale-While-Revalidate badges and rapid-click cancellation.
*   `make sim-herd` — Runs Locust with 100 concurrent users to verify single-flight coalescing.

---

## 4. Production-Scenario Local Verification Suites

Before shipping any release—or onboarding a regulated customer—run these six local production simulations:

1.  **Cross-Tenant Isolation & Cache-Poisoning (`tests/security/test_tenant_isolation.py`):** Runs identical intents for `acme_corp` and `globex_inc` back-to-back; asserts distinct totals, zero cross-tenant cache hits, parameterized SQLi immunity, and fail-closed startup rejection if any YAML lacks a `security` block.
2.  **Column Masking & Hierarchical RLS (`tests/security/test_column_masking.py`):** Queries `customer_email` and `account_number` as `Acme Executive` (asserts redacted values `***`) versus `Acme Compliance Checker` with `pii:unmask` scope (asserts full value + mandatory audit trail entry).
3.  **Four-Eyes Maker-Checker Enforcement (`tests/security/test_maker_checker.py`):** Submits a `tier: regulated` change as `usr_maker` and attempts to approve it using the same user ID; asserts both API (`403`) and PostgreSQL `chk_four_eyes` constraint reject self-approval.
4.  **Locked Denominator & Point-in-Time Reproducibility (`tests/analytics/test_locked_ratios.py`, `test_point_in_time.py`):** Applies downstream activity filters to a `locked_ratio` query and verifies the static cohort base never shrinks; appends retroactive adjustments after `2026-10-31` and verifies `as_of_date: "2026-10-31"` reproduces the exact prior closing numbers to the cent.
5.  **Thundering Herd Coalescing (`tests/load/locustfile.py`):** Fires 50 simultaneous uncached dashboard requests for `acme_corp`; asserts `query_audit_logs` records **1** `miss` and **49** `coalesced` entries.
6.  **End-to-End Rapid-Click Cancellation (`tests/integration/test_cancellation.py`):** Under `CHAOS_LATENCY_MS=2000`, fires 5 filter clicks 150 ms apart; asserts requests 1–4 cleanly interrupt DuckDB (`status='cancelled'`) and request 5 returns `200 OK`.