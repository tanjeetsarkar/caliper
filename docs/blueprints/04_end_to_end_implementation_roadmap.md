# 04. Caliper Complete Implementation, Scale-Up & Organizational Adoption Roadmap

> **Product:** **Caliper** — *BI without the drift.*
> **Execution Principle:** Build vertically in thin, verifiable slices (Phases 0–4), scale infrastructure strictly on measurable SLO triggers (Phase 5), and roll out across departments using the proven **Metric Spine & Shadow Dual-Run Playbook** (Phase 6).

## Quick-Reference Master Matrix

| Phase | Duration | Primary Objective | Reference Spec Sections |
| :--- | :--- | :--- | :--- |
| **Phase 0** | Weeks 1–2 | Repo scaffolding, 60-sec Docker parity, multi-domain 1M-row DuckDB + cohort seed | Doc 2 (§2–3), Doc 1 (§3F) |
| **Phase 1** | Weeks 3–5 | Security Gateway, Glossary/YAML Compiler, Locked Ratios, Masking & Security Canaries | Doc 1 (§2–3), Doc 3 (§2.1–2.2) |
| **Phase 2** | Weeks 6–8 | Canonical Executor, Freshness/As-Of Cache, Rollup Router, Single-Flight & Cancellation | Doc 1 (§3C–D), Doc 3 (§2.3–2.4) |
| **Phase 3** | Weeks 9–12 | Progressive UI, ECharts, Cohort Matrix + Diagonal Shocks, 4 Tile States & Provenance UX | Doc 3 (§1, §2.5–2.6) |
| **Phase 4** | Weeks 13–15 | Visual Metric Drafts, Opt-In Approvals, Reconciliation Diff, Live Sheets, SLO View & MCP | Doc 1 (§4), Doc 3 (§2.6–2.7) |
| **Phase 5** | Trigger-Driven | Scale-up to Stage 2 (Redis, Workers, DuckDB-WASM) & Stage 3 (Rollups, Air-Gapped VPC) | Doc 1 (§1, §5), Doc 2 (§1) |
| **Phase 6** | Per-Domain (4–12 wks) | Smooth Organizational Adoption: Metric Spine, Shadow Dual-Run, Cutover & Domain Activation | Doc 1 (§2C), Doc 3 (§2.8) |

## Phase 0: Foundation & Zero-Friction Local Harness (Weeks 1–2)

**Goal:** Stand up the modular monolith so any developer can run `make up` and immediately work against PostgreSQL metadata, 1M transactional rows, 480K cohort snapshots, an additive rollup cube, and auto-typed React APIs.

### Concrete Tasks

1. **Initialize Repository Layout:** Scaffold the exact `caliper/` directory tree from `docs/02_mvp_techstack_and_repo_structure.md` (§2) with `ruff`, `mypy`, `eslint`, and automated import-linter rules enforcing downward layer dependencies.
2. **Metadata DB Migrations:** Create the initial Alembic migration for `tenants`, `dashboards`, `annotations`, `approval_requests` (with `chk_four_eyes`), `frozen_snapshots`, `reconciliation_runs`, `async_jobs`, and `query_audit_logs` (`docs/01_design_specifications.md` §3F).
3. **Multi-Domain Local Seeder:** Build `seed_local_data.py` generating multi-tenant `fct_orders`, `fct_account_monthly_snapshots`, and `rollup_cohort_additive` (including planted anomalies, a diagonal calendar shock, and a small $N = 48$ pilot cohort).
4. **Core Contracts & Protocols:** Implement `core/contracts.py` (`QueryIntent`, `QueryResult`, `Provenance`, `SecurityContext`, `GlossaryTerm`) and `core/protocols.py` (all 5 swappable interfaces).
5. **Docker & Typegen:** Configure zero-egress `docker-compose.yml` and `make types`.

### Phase 0 Exit Gate

* `make up` boots cleanly in under 60 seconds with zero external internet dependencies at runtime.
* `GET /healthz` verifies PostgreSQL + DuckDB connectivity and row counts.
* `make types` generates clean frontend TypeScript contracts with zero errors.

## Phase 1: Security Gateway & Generalized Semantic Compiler (Weeks 3–5)

**Goal:** Build the compiler heart translating Git YAML models, `glossary.yaml`, and `QueryIntent` into provably safe, parameterized SQL with opt-in cohort and masking intelligence.

### Concrete Tasks

1. **Stateless JWT & Hierarchical Auth (`gateway/auth.py`):** Construct frozen `SecurityContext` supporting `tenant_id`, hierarchical `allowed_org_units`, and optional `pii:unmask` scopes. Fail-closed on missing tenant/attributes.
2. **YAML Model & Glossary Loader (`semantic/loader.py`):** Parse `glossary.yaml`, `orders.yaml`, and `cohort_performance.yaml`; compute Git SHA (`semantic_version`); reject startup if any model omits `security`.
3. **Join, Fan-Out & Grain Guards (`semantic/graph.py`, `semantic/guards.py`):** Reject unsafe `one_to_many` fan-outs (`UnsafeFanOutError`) and emit non-blocking `ux_warnings[]` when `mandatory_grain_guards` dimensions are mixed.
4. **RLS & Column-Masking Compiler (`semantic/rls.py`):** Wrap all RLS clauses in parentheses with bound parameters; automatically mask `masked_columns` unless `pii:unmask` is present.
5. **SQLGlot Dual-Timeline & Locked-Ratio Compiler (`semantic/compiler.py`):** Compile standard aggregates, period-over-period CTEs, `as_of_date` snapshot boundaries, relative `__cohort_age__`, and `locked_ratio` static-base CTEs returning exact numerator, denominator, and sample count $N$.
6. **Security & Analytics Canaries:** Build `make test-security` and `make test-analytics`.

### Phase 1 Exit Gate

* `make test-security` passes **100%** (cross-tenant isolation, SQLi immunity, PII masking, fail-closed startup).
* `make test-analytics` passes **100%** (locked denominator stability, point-in-time reproducibility, fan-out blocking).
* p95 compilation latency $< 40\text{ ms}$.

## Phase 2: Query Router, Freshness/As-Of Cache, Rollups & Cancellation (Weeks 6–8)

**Goal:** Implement the canonical `ExecuteQuery` pipeline handling high concurrency, rollup acceleration, and clean query interruption.

### Concrete Tasks

1. **Cancellable Warehouse Adapters (`adapters/`):** Implement `DuckDBAdapter` (`conn.interrupt()`), `PostgresAdapter` (`pg_cancel_backend()`), and dev-only `chaos_wrapper.py`.
2. **Additive Rollup Matcher (`router/rollup_matcher.py`):** Automatically redirect compatible cohort queries to `model.rollup_table` when all requested dimensions and additive building blocks are present, flagging `served_via_rollup: true`.
3. **Freshness & Snapshot Cache + Single-Flight (`router/cache_key.py`, `memory_cache.py`):** Hash tenant, RLS, masking flag, semantic SHA, freshness bucket, and `as_of_date` into SHA-256 keys; implement SWR and waiter-counted `asyncio.Future` coalescing.
4. **End-to-End Cancellation & Async Bulkhead (`router/cancellation.py`, `job_queue.py`):** Wire FastAPI client-disconnect detection to database interruption (only when `waiter_count == 0`); implement PostgreSQL `SKIP LOCKED` background worker for `priority: "background"` jobs.
5. **Canonical API & Telemetry (`api/v1/query.py`, `catalog.py`, `gateway/audit.py`):** Expose query and 3-audience glossary catalog endpoints; record full timing and cache telemetry into `query_audit_logs`.

### Phase 2 Exit Gate

* `make sim-herd`: 50 concurrent identical requests trigger **1** DB execution and **49** coalesced hits.
* `tests/integration/test_cancellation.py`: Rapid filter clicks under `CHAOS_LATENCY_MS=2000` achieve $> 95\%$ warehouse cancellation efficiency.
* Cohort queries served via `rollup_cohort_additive` complete in $< 100\text{ ms}$ p95 locally.

## Phase 3: Progressive-Disclosure UI, Cohort Matrix & Provenance UX (Weeks 9–12)

**Goal:** Deliver the human-centered frontend implementing every behavioral guardrail from `docs/03_component_lifecycles_and_behavior.md`.

### Concrete Tasks

1. **Query & URL Sync Hook (`useQueryIntent.ts`):** Wire TanStack Query with `AbortController`, SWR refresh indicators, and URL deep-link state serialization.
2. **3-Tier Progressive Dashboard (`ProgressiveDashboard.tsx`):** Build Tier-1 `KpiCard`s (directional variance pills, sparklines, certification shield), Tier-2 `ChartTile`s (muted neutrals + click-to-filter), and Tier-3 slide-over `ExplorerDrawer`.
3. **Cohort Matrix & Calendar-Shock Tile (`CohortMatrixTile.tsx`):** Implement Curve + Triangle toggle, interactive **Calendar-Month Diagonal Highlight**, Dual-Readout tooltips (`rate — num / denom, N`), and low-$N$ visual dimming.
4. **Four Mandatory Tile States & Provenance (`ChartTile.tsx`, `ProvenancePopover.tsx`, `GlossaryLookup.tsx`):** Enforce Fresh, Syncing/Stale, True Zero, and Error cards; build 1-click *"Explain This Number"* + searchable 3-audience Glossary drawer.
5. **Contextual Annotations & Dashboard Persistence:** Wire `PointAnnotation.tsx` and sandbox auto-expiry badges.

### Phase 3 Exit Gate

* Visual QA under `make sim-slow` (`CHAOS_LATENCY_MS=2500`) shows zero blank flashes during SWR updates and zero stale-filter overwrites.
* Every component passes the **Developer Behavioral PR Checklist** (`docs/03_component_lifecycles_and_behavior.md` §3).
* Cache/rollup interactive slice latency $\le 250\text{ ms}$ (p95).

## Phase 4: Adoption Enablers, Governance, Self-Monitoring SLOs & MCP (Weeks 13–15)

**Goal:** Ship the bridge features that make organizational rollout smooth—eliminating Git anxiety, spreadsheet escape, cutover distrust, and AI hallucinations.

### Concrete Tasks

1. **Visual Metric Draft Studio (`api/v1/drafts.py`, `MetricDraftModal.tsx`):** Let analysts draft and preview metrics visually and export clean YAML / automated Git PRs.
2. **Opt-In Maker-Checker & Snapshot Freeze (`gateway/approvals.py`, `ApprovalQueueView.tsx`):** Activate four-eyes sign-off UI and period-end snapshot locking for `tier: regulated` models; verify `tests/security/test_maker_checker.py`.
3. **Shadow Dual-Run Reconciliation Panel (`api/v1/reconcile.py`, `ReconciliationPanel.tsx`):** Build side-by-side Legacy vs. Caliper comparison logging and root-cause tagging to smooth enterprise cutovers.
4. **Governed Live Spreadsheet Connector & CSV Audit (`api/v1/sheets.py`, `exports.py`):** Expose RLS-enforced live feeds for Excel/Google Sheets and log CSV exports to monitor the Trust Gap ratio.
5. **Built-In 3-Pillar SLO & Adoption Health Dashboard (`slo_telemetry.yaml`, `SloHealthView.tsx`):** Dogfood Caliper on its own `query_audit_logs` and `reconciliation_runs`.
6. **Governed MCP AI Server (`api/mcp/server.py`):** Expose `list_semantic_catalog`, `lookup_glossary_term`, and `run_metric_query` with full RLS enforcement.

### Phase 4 Exit Gate (Stage 1 Launch Readiness)

* External MCP client queries certified metrics and glossary terms accurately while being demonstrably blocked across tenants and masked on PII.
* `SloHealthView` tracks all 3 SLO pillars live.
* Stage 1 SLO targets verified locally: p95 live query $\le 3.0\text{ s}$, cache/rollup hit ratio $\ge 75\%$, security canary pass rate $= 100\%$.

## Phase 5: Trigger-Driven Scale-Up Playbook (Post-MVP Infrastructure)

Upgrade infrastructure **only** when your live `SloHealthView` crosses these exact numeric thresholds—never speculatively:

| Measurable SLO Trigger | Bottleneck Diagnosed | Clean Adapter Swap (Zero Core Rewrites) |
| :--- | :--- | :--- |
| **Concurrent users** $> 100$ OR **API replicas** $> 1$ | In-process memory cache is not shared across nodes. | Swap `CacheStore` $\rightarrow$ `RedisCacheStore` (with distributed Lua single-flight). |
| **Explorer re-sorts** $> 20\%$ **of total queries** | Users hitting server repeatedly to sort/filter fetched breakdowns. | Activate lazy `@duckdb/duckdb-wasm` in `useEdgeSlice.ts` for datasets $\le 50\text{K}$ rows. |
| **Background exports degrade interactive p95** $> 3.0\text{ s}$ | Heavy scans starving interactive connection pools. | Deploy `router/job_queue.py` as separate Bulkhead worker containers with capped DB pools. |
| **Top 10 KPI/cohort queries** $> 40\%$ **of warehouse spend** | Repeatedly scanning raw multi-million-row fact tables. | Materialize scheduled additive `rollup_table` cubes and enable `rollup_matcher.py`. |
| **Multi-tenant noisy neighbor triggers frequent `429`s** | Shared warehouse queue saturated by one large tenant. | Map enterprise tenants to dedicated warehouse compute queues in `project.yaml`. |
| **Strict data-residency / regulatory mandate** | Cloud SaaS egress prohibited by InfoSec. | Deploy self-contained Docker/Kubernetes bundle in an air-gapped VPC with `DISABLE_EXTERNAL_TELEMETRY=true`. |

## Phase 6: Smooth Organizational Adoption & Cross-Industry Activation Playbook

Never treat rollout as a "migrate 400 old dashboards" project. Use this structured playbook to onboard startups, mid-market firms, and regulated enterprises smoothly.

### 1. Select the Organization's Rollout Track

| Org Archetype | Starting Stack & Governance | Best First Wedge | Rollout Cadence |
| :--- | :--- | :--- | :--- |
| **Agile Startup** ($< 100$ users) | Stage 1 + `tier: operational` | Weekly Executive Deck (10 core growth/revenue KPIs) | 2–4 weeks |
| **Mid-Market Org** ($100 - 2,000$ users) | Stage 2 + Visual Drafts + Live Sheets | The single most disputed cross-department KPI (e.g., Sales vs. Finance Revenue) | 6–10 weeks |
| **Regulated Enterprise / Bank** ($2,000+$ users) | Stage 3 + `tier: regulated` + Air-Gap VPC | One bounded, high-pain domain (e.g., Credit Vintage Monitoring or Branch Scorecards) | 3–6 months (domain by domain) |

### 2. Execute the 4-Step "Metric Spine" Cutover Protocol (Per Department)

1. **Step 1 — Lock the Metric Spine (Weeks 1–2):**
   * Pick the **5 to 20 highest-stakes KPIs** (not 500).
   * Fill out `glossary.yaml` with agreed plain-English definitions across Stakeholder, Analyst, and Developer lenses. If Sales and Finance genuinely use two different numbers, name them explicitly (`revenue_booked_sales` vs. `revenue_recognized_gaap`) instead of fighting over one ambiguous label.
   * Assign a named `owner` and commit models into `semantic_models/models/`.
2. **Step 2 — Run a Shadow Dual-Run (Weeks 3–4):**
   * Publish the new progressive dashboard alongside the legacy tool (Tableau, Power BI, SAS, or Excel packs).
   * Log daily automated checks in `reconciliation_runs` and review variances in `ReconciliationPanel.tsx`.
   * Classify every difference: fix any YAML mapping gap, or document discovered silent bugs in the legacy report (`explained_legacy_bug`).
3. **Step 3 — Enforce the Single-Source Cutover (Weeks 5–6):**
   * Once reconciliation hits **100% matched / explained** for two consecutive reporting cycles, freeze edits on the legacy dashboards, redirect scheduled alerts to Caliper, and adopt the **"Provenance-First Meeting Rule"** (inspect *"Explain This Number"* live in meetings).
4. **Step 4 — Open Governed Self-Service, Sheets & AI/MCP (Weeks 7+):**
   * Train analysts on Visual Metric Draft Mode and Cohort Matrices.
   * Connect Finance to the Live Spreadsheet Connector (`/api/v1/sheets`).
   * Enable the MCP server for executive AI assistants—now backed by a battle-tested Metric Spine.

### 3. Adoption Bottleneck Diagnostic & Mitigation Matrix

Watch `SloHealthView.tsx` weekly during rollout and intervene immediately when these warning signs appear:

| Bottleneck & Early Signal | Root Cause | Concrete Countermeasure Built into Caliper |
| :--- | :--- | :--- |
| **"Git Anxiety"** *(Analysts stop requesting new metrics; Draft-to-Official lag* $> 5$ *days)* | Business analysts feel locked out by Git/YAML workflows. | Route analysts through `MetricDraftModal.tsx` (visual draft $\rightarrow$ auto YAML PR) and enforce a 48-hour Steward PR review SLA. |
| **Excel / Shadow-BI Escape** *(CSV Export-to-View Ratio* $> 15\%$*)* | Users distrust latency, need offline what-if models, or lack a breakdown dimension. | Give Finance the **Live Spreadsheet Connector** (`/api/v1/sheets`), inspect freshness badges, and promote the missing dimension into `ExplorerDrawer`. |
| **Passive Semantic Layer** *(Teams keep building uncertified ad-hoc SQL charts)* | No incentive or enforcement to use verified YAML models. | Display prominent green **Certified** vs. amber **Unverified Sandbox (30-day auto-expiry)** badges on every tile; require Certified badges in leadership meetings. |
| **Cutover Trust Erosion** *(One unexplained 2% mismatch stalls adoption)* | Stakeholders lose faith during migration. | Use `ReconciliationPanel.tsx` during Shadow Dual-Run to surface exact row-level causes (timezone, null handling, late adjustments) transparently before cutover. |
| **Dashboard "Data Museum" Bloat** *(Dead-Tile Ratio* $> 30\%$*)* | Abandoned charts clutter navigation. | Run quarterly Dead-Tile sweeps via `SloHealthView` and auto-archive zero-view dashboards after 90 days. |

### 4. Cross-Industry Domain Activation Recipes (Zero Code Forks)

To onboard a new industry vertical after Phase 4, simply copy `cohort_performance.yaml` and configure these four levers:

* **SaaS & Subscription Retention:** Set `tier: operational`, `origin_dimension: signup_month`, `age_label: "Months Since Signup"`, `locked_ratio` (`origin_cohort_base`) for Net Dollar Retention & Logo Churn, and `mandatory_grain_guards: [billing_cycle]`.
* **E-Commerce & Retail Performance:** Set `tier: operational`, hierarchical RLS on `country -> store_id`, `origin_dimension: first_order_month` for Repeat Purchase LTV, and `mandatory_grain_guards: [sales_channel]`.
* **Banking Performance & Credit Vintages:** Flip `tier: regulated` (activating Maker-Checker & Frozen Month-End Snapshots), enable `as_of_column: snapshot_month`, set `origin_dimension: origination_month`, `age_label: "Months on Book (MOB)"`, lock 30+/90+ DPD ratios to `origin_cohort_base` with `min_sample_size_threshold: 100`, mask borrower PII in `masked_columns`, enable `mandatory_grain_guards: [tenure_bucket]`, and materialize `rollup_cohort_additive` for sub-100ms vintage triangle slicing.
* **Healthcare & Operations Outcomes:** Set `tier: regulated`, mask patient/operator identifiers in `masked_columns`, track `admission_date` vs. `followup_date` for 30-day readmission or warranty defect curves, and deploy in a zero-egress private VPC.