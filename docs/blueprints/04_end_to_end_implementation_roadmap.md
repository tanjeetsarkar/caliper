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

## Verification Protocol: Build, Prove, Then Advance

Every feature must be verified **in the phase that introduces it**, then rechecked whenever a later phase changes a dependent contract, adapter, or user journey. Passing a build or a unit test is necessary but does not prove that the deployed feature works.

1. **Before building:** Define the positive case, boundary/negative case, expected result, and required evidence from the phase table below.
2. **After building:** Run focused automated tests, exercise the feature through its actual API or browser entry point, and verify persisted state and telemetry where applicable.
3. **Before phase sign-off:** Run the phase exit gates and all applicable [cross-cutting checks](#cross-cutting-verification-after-every-phase). A missing test harness or unavailable environment is a blocker, not a pass.
4. **Record evidence:** Attach commands/results, browser observations, request/trace IDs, relevant database assertions, and latency samples to the implementation PR or release record. Record the semantic version, dataset generation, environment, and any approved deferrals; redact tokens and PII.
5. **Track status honestly:** **Planned** -> **Implemented, unverified** -> **Verified**. Use **Blocked** when verification cannot run, and reopen verification when a regression is reported. A phase is complete only when its feature checks and exit gates pass.

### Current Acceptance Commands

The Makefile provides `make up`, `make types`, `make test`, `make test-security`, `make test-analytics`, `make test-frontend`, `make test-integration`, `make sim-herd`, `make sim-cancel`, `make sim-slow`, `make sim-normal`, and `make check`. PostgreSQL integration and simulation commands require `CALIPER_TEST_DATABASE_URL` and permission to create/drop isolated test schemas; see the [README](../../README.md). `make check` includes backend Ruff, mypy, import-linter, frontend ESLint, and a TypeScript/Vite production build. `make sim-slow` recreates the local backend and must be followed by `make sim-normal`.

For the running local stack, start with:

```sh
docker compose ps --all
docker compose logs --tail=100 backend frontend
curl --fail http://localhost:8000/healthz
curl --fail http://localhost:5173/
docker compose exec frontend npm ls @tanstack/react-query echarts
```

Then open the frontend in a browser: verify the module graph loads, the sign-in screen renders, and authenticated dashboard requests succeed. An HTTP 200 HTML response or an "Up" container status alone does **not** pass frontend readiness.

### Local Phase 2–3 Evidence

The following measurements are local acceptance evidence, not production SLO claims. Re-run them after relevant changes and complete all applicable cross-cutting checks for each release.

* With prebuilt images, isolated fresh volumes, separate ports, and a local same-origin frontend proxy, the stack reached API/frontend readiness in 15 seconds and the browser completed sign-in, filtering, saving, Explorer, annotation, and reload. Retained-volume startup and the dependency rebuild also passed without reseeding business data.
* On Linux x86_64, Python 3.14.10 and DuckDB 1.5.6, two isolated performance runs used 480,000 cohort facts and 3,840 rollup rows, semantic version `git:107f9577868a+c8b889a1aa5c`, and generations `c99a83af-6845-4d01-b765-1dd4573a67c7` and `267e3d2d-2dc7-4293-9a7f-563454d098ec`. Each run used five distinct warmups per cold class, 50 sequential cold requests with distinct as-of dates, and 50 cache hits. Nearest-rank p95 was respectively 16.4/16.7 ms warehouse rollup, 42.7/44.1 ms HTTP rollup, 20.8/23.1 ms HTTP cache, 102.6/104.7 ms warehouse raw, 131.3/129.2 ms HTTP raw, and 16.0/16.0 ms compilation. The raw baseline disabled rollup routing in an isolated test executor.
* The integration server now declares its socket's TCP protocol so asyncio enables `TCP_NODELAY`. An earlier test-only socket configuration added about 41 ms to response-body transfer and produced HTTP rollup p95 above 100 ms in some runs; on the running Compose server, 50 `/healthz` body transfers measured 0.4 ms p95. The benchmark now asserts the full HTTP rollup time, not just warehouse time, is below 100 ms.
* A cold 50-request API herd produced one warehouse execution, one miss, and 49 coalesced responses. A rapid-filter simulation using real HTTP disconnects and 2-second PostgreSQL queries interrupted 20/20 started, abandoned queries and the latest query completed; a separate shared-waiter test retained the surviving request.
* In the Vite development browser on the retained-volume local stack, the seed had 1,000,000 orders (generation `a2b8ac1a-4d2c-4d09-ab02-f63307e27e34`) and 480,000 cohort facts (generation `318b1d0c-60d4-4807-bb61-fff2147d1b98`), with semantic version `sha256:c8b889a1aa5c`. After six warmups, three consecutive runs of 50 alternating south/west region-filter interactions measured nearest-rank p95 of 44.2, 34.6, and 26.2 ms, with 150 chart updates and no additional query requests. The respective maxima were 451.6, 370.5, and 35.9 ms, so individual outliers still exceeded the p95 target. Timing ends when the chart option reflects the selection and the tile is idle, not when animation completes; rerun on the target environment.
* Browser and integration QA exercised slow responses, retained same-session data, sign-out/tenant switching without retaining previous-tenant values, URL history, background-job polling, changed job permissions, cohort diagonals/low-N points, and role-scoped persistence. The final checks passed `make check`, 60 backend tests with PostgreSQL integration, 24 frontend tests, 11 security canaries, and 19 analytics canaries. Phase 4 adoption/freshness SLOs and Phase 5 distributed or edge capabilities are not established by these local tests.

## Phase 0: Foundation & Zero-Friction Local Harness (Weeks 1–2)

**Goal:** Stand up the modular monolith so any developer can run `make up` and immediately work against PostgreSQL metadata, 1M transactional rows, 480K cohort snapshots, an additive rollup cube, and auto-typed React APIs.

### Concrete Tasks

1. **Initialize Repository Layout:** Scaffold the exact `caliper/` directory tree from the [tech stack and repository structure](./02_mvp_tech_stack_and_repo_structure.md) (§2) with `ruff`, `mypy`, `eslint`, and automated import-linter rules enforcing downward layer dependencies.
2. **Metadata DB Migrations:** Create the initial Alembic migration for `tenants`, `dashboards`, `annotations`, `approval_requests` (with `chk_four_eyes`), `frozen_snapshots`, `reconciliation_runs`, `async_jobs`, and `query_audit_logs` ([design specifications](./01_complete_design_specifications.md) §3F).
3. **Multi-Domain Local Seeder:** Build `seed_local_data.py` generating multi-tenant `fct_orders`, `fct_account_monthly_snapshots`, and `rollup_cohort_additive` (including planted anomalies, a diagonal calendar shock, and a small $N = 48$ pilot cohort).
4. **Core Contracts & Protocols:** Implement `core/contracts.py` (`QueryIntent`, `QueryResult`, `Provenance`, `SecurityContext`, `GlossaryTerm`) and `core/protocols.py` (all 5 swappable interfaces).
5. **Docker & Typegen:** Configure zero-egress `docker-compose.yml` and `make types`.

### Feature Verification Steps

| Feature | Steps to verify after building | Required pass evidence |
| :--- | :--- | :--- |
| Repository layout and tooling | Run `make check`; deliberately test a forbidden upward layer import in an isolated test fixture. | Lint/type/build checks pass and the architecture rule rejects the forbidden import. |
| Metadata migrations | Apply Alembic to both an empty disposable database and a database at the previous revision; inspect tables, constraints, and indexes. Exercise four-eyes constraints and preserve existing records. | Both upgrade paths succeed; invalid records are rejected and existing data survives. Offline SQL generation alone is insufficient. |
| Multi-domain seed | Seed a disposable warehouse; assert 1M orders, 480K snapshots, tenant distribution, rollup totals, planted anomalies, diagonal shock, and the 48-account pilot cohort. Repeat seeding and inject a transaction failure. | Counts and planted fixtures are reproducible; failure leaves the previous tables and watermarks intact. |
| Contracts and protocols | Validate accepted and rejected request/result fixtures; check schema/column agreement, row counts, nulls, ratios, and adapter conformance. | Invalid payloads fail explicitly; every adapter satisfies the shared contract. |
| Docker and type generation | Provision dependencies, run `make up`, check service logs/readiness, render the browser app, then run `make types` and `make check`. Repeat with existing named volumes after a dependency change. | API and frontend work on both fresh and retained volumes; generated types compile without drift. |

### Phase 0 Exit Gate

* `make up` boots cleanly in under 60 seconds with zero external internet dependencies at runtime.
* `GET /healthz` verifies PostgreSQL + DuckDB connectivity and row counts.
* `make types` generates clean frontend TypeScript contracts with zero errors.

**Readiness regression resolved:** Frontend source mounts no longer hide image-installed dependencies. Rebuild the frontend image after lockfile changes; an old `frontend_node_modules` volume is not used or deleted. PostgreSQL and warehouse volumes are preserved.

## Phase 1: Security Gateway & Generalized Semantic Compiler (Weeks 3–5)

**Goal:** Build the compiler heart translating Git YAML models, `glossary.yaml`, and `QueryIntent` into provably safe, parameterized SQL with opt-in cohort and masking intelligence.

### Concrete Tasks

1. **Stateless JWT & Hierarchical Auth (`gateway/auth.py`):** Construct frozen `SecurityContext` supporting `tenant_id`, hierarchical `allowed_org_units`, and optional `pii:unmask` scopes. Fail-closed on missing tenant/attributes.
2. **YAML Model & Glossary Loader (`semantic/loader.py`):** Parse `glossary.yaml`, `orders.yaml`, and `cohort_performance.yaml`; compute Git SHA (`semantic_version`); reject startup if any model omits `security`.
3. **Join, Fan-Out & Grain Guards (`semantic/graph.py`, `semantic/guards.py`):** Reject unsafe `one_to_many` fan-outs (`UnsafeFanOutError`) and emit non-blocking `ux_warnings[]` when `mandatory_grain_guards` dimensions are mixed.
4. **RLS & Column-Masking Compiler (`semantic/rls.py`):** Wrap all RLS clauses in parentheses with bound parameters; automatically mask `masked_columns` unless `pii:unmask` is present.
5. **SQLGlot Dual-Timeline & Locked-Ratio Compiler (`semantic/compiler.py`):** Compile standard aggregates, period-over-period CTEs, `as_of_date` snapshot boundaries, relative `__cohort_age__`, and `locked_ratio` static-base CTEs returning exact numerator, denominator, and sample count $N$.
6. **Security & Analytics Canaries:** Build `make test-security` and `make test-analytics`.

### Feature Verification Steps

| Feature | Steps to verify after building | Required pass evidence |
| :--- | :--- | :--- |
| JWT and hierarchical authorization | Exercise valid, expired, tampered, and missing-claim tokens; compare two tenants and restricted/unrestricted organizational roles. Attempt caller-supplied tenant overrides. | Invalid identity fails closed; returned rows obey the authenticated tenant and territory. |
| Semantic/glossary loading | Load valid models; introduce missing security, invalid fields, and broken glossary references in isolated fixtures. Change semantic content and reload. | Invalid models block startup; valid changes alter the semantic version and retain three-audience definitions. |
| Join, fan-out, and grain guards | Execute safe joins, attempt unsafe fan-out, and compare grouped/filtered vs. mixed-grain queries. | Unsafe joins fail; mixed grain emits the expected warning without changing valid arithmetic. |
| RLS and PII masking | Inspect bound SQL and returned data for normal and authorized unmask contexts; submit injection-shaped filter values. | Security clauses remain parameterized; no unauthorized rows or PII appear. |
| Dual timelines and locked ratios | Compare results with independently computed fixtures for period boundaries, `as_of_date`, cohort age, null/zero denominators, and mixed ratio/additive requests. Apply snapshot filters. | Exact numerator/denominator/N are correct; snapshot filters do not shrink the locked starting base; point-in-time results are reproducible for a fixed dataset. |
| Security/analytics canaries | Run both canary suites and measure compiler latency over a representative set of intents. | Both suites pass 100%; measured p95 compilation is below 40 ms. |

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

### Feature Verification Steps

| Feature | Steps to verify after building | Required pass evidence |
| :--- | :--- | :--- |
| Cancellable adapters and chaos mode | Run real DuckDB and PostgreSQL queries; cancel a long execution while an unrelated query runs. Test timeout, connection cleanup, and non-local chaos configuration. | Only the abandoned query is interrupted; unrelated work succeeds; resources are released; chaos is rejected outside local mode. |
| Rollup matcher | Execute the same supported intent against raw facts and rollups; compare every dimension, additive value, numerator, denominator, and N. Request unsupported fields and mismatched rollup generations. Benchmark at least 50 cold rollup requests through the HTTP API after warmup. | Results match within declared numeric tolerances; incompatible/stale rollups fall back to raw facts and provenance reflects the actual route; local end-to-end rollup p95 is below 100 ms. |
| Cache identity, freshness, and SWR | Repeat a query; vary tenant, territory, masking/scopes, semantic version, parameters, and `as_of_date`. Publish a new generation; test stale allowed/disallowed, TTL/eviction, and absent watermarks. | Contexts never share unauthorized results; stale responses are labeled and refresh to the new generation; missing freshness fails explicitly. |
| Single-flight and disconnects | Send 50 simultaneous identical **cold-cache API requests** and count actual warehouse executions. Disconnect one shared waiter, then all waiters. Run rapid filter changes through the browser. | One warehouse execution and 49 coalesced responses; a remaining waiter preserves shared work; zero waiters interrupt it; obsolete results do not overwrite the latest intent. |
| Background job bulkhead | Submit `priority: "background"`; poll with the same subject and permissions, another subject or tenant, and changed roles, organization claims, or scopes. Run competing claimers, job failures/expiry, worker restart, and interactive queries during background load. | Execute returns 202 with a stable request/job ID; claims are exclusive; terminal states and recovery are persisted; changed or unauthorized security contexts cannot read earlier results; interactive latency meets its target. |
| API, catalog, and audit telemetry | Exercise authenticated success, validation failure, timeout, cancellation, warehouse failure, and audit-store failure. Inspect OpenAPI and actual PostgreSQL audit rows; search glossary audiences. | Status codes and result envelopes match OpenAPI; request/trace identity and timing/cache/security metadata persist; failures never masquerade as successful empty data. |

### Phase 2 Exit Gate

* `make sim-herd`: 50 concurrent identical requests trigger **1** DB execution and **49** coalesced hits.
* `tests/integration/test_cancellation.py`: Rapid filter clicks under `CHAOS_LATENCY_MS=2000` achieve $> 95\%$ warehouse cancellation efficiency.
* Cohort queries served via `rollup_cohort_additive` complete in $< 100\text{ ms}$ p95 locally.

**Implementation status: Implemented; local exit gates verified.** PostgreSQL-backed integration, cold-herd, cancellation, and measured rollup/cache gates passed for the workload above. Full release sign-off still requires the applicable cross-cutting checks on the target deployment.

## Phase 3: Progressive-Disclosure UI, Cohort Matrix & Provenance UX (Weeks 9–12)

**Goal:** Deliver the human-centered frontend implementing every behavioral guardrail from the [component lifecycle and behavioral UX specification](./03_component_lifecycles_and_behavioral_ux.md).

### Concrete Tasks

1. **Query & URL Sync Hook (`useQueryIntent.ts`):** Wire TanStack Query with `AbortController`, SWR refresh indicators, and URL deep-link state serialization.
2. **3-Tier Progressive Dashboard (`ProgressiveDashboard.tsx`):** Build Tier-1 `KpiCard`s (directional variance pills, sparklines, certification shield), Tier-2 `ChartTile`s (muted neutrals + click-to-filter), and Tier-3 slide-over `ExplorerDrawer`.
3. **Cohort Matrix & Calendar-Shock Tile (`CohortMatrixTile.tsx`):** Implement Curve + Triangle toggle, interactive **Calendar-Month Diagonal Highlight**, Dual-Readout tooltips (`rate — num / denom, N`), and low-$N$ visual dimming.
4. **Four Mandatory Tile States & Provenance (`ChartTile.tsx`, `ProvenancePopover.tsx`, `GlossaryLookup.tsx`):** Enforce Fresh, Syncing/Stale, True Zero, and Error cards; build 1-click *"Explain This Number"* + searchable 3-audience Glossary drawer.
5. **Contextual Annotations & Dashboard Persistence:** Wire `PointAnnotation.tsx` and sandbox auto-expiry badges.

### Feature Verification Steps

| Feature | Steps to verify after building | Required pass evidence |
| :--- | :--- | :--- |
| Query hook and URL state | Open a shared deep link, reload, change filters, and navigate browser history. Test malformed URL state, slow out-of-order responses, request aborts, and a background-priority link. | Valid intent survives navigation; malformed state is handled explicitly; latest filters win; superseded interactive requests carry cancellation through the API; background jobs are polled to a result or error, and abandoned polling stops without pretending to cancel the server job. |
| Progressive dashboard | Render the actual app on desktop and narrow viewports. Compare each KPI, sparkline, and directional delta against API data; click chart filters and open/close Explorer. | Three tiers remain usable; business math comes from the canonical result; visible filters and Explorer agree with the active intent; keyboard/focus navigation works. |
| Cohort matrix and calendar shock | Toggle curves/triangle; hover multiple cohort ages for the same calendar month, including the planted shock. Inspect exact tooltips and the 48-account pilot cohort. | The correct diagonal highlights in both modes; rate/num/denom/N match API values; low-N points are visibly cautioned without inventing zeros for missing observations. |
| Four tile states and provenance | Force fresh, stale/SWR, true-empty, timeout/network/server-error responses for **each tile type**. Retry/reset filters; inspect owner, semantic version, freshness, scope, masking, formula, certification, and glossary audiences. | Readable old data remains during refresh; empty is distinct from error; recovery works; support traces and provenance are honest; no stale-filter overwrite or blank flash occurs. |
| Annotations and dashboard persistence | Create/update a dashboard, annotate a specific point/filter context, reload, and restart services. Try cross-tenant reads/writes and non-owner updates; test sandbox expiry boundaries. | Dashboard and note context persist; authorization is enforced; expiry badges reflect stored dates and expired content follows the declared lifecycle policy. |
| Local demo personas | Sign in/out with each fixed persona, switch tenants/roles, and attempt token issuance outside local mode. Verify read-only personas cannot perform writes. | Cached views are cleared on identity changes; scopes/RLS/masking match the persona; local token issuance is unavailable outside local deployment. |

### Phase 3 Exit Gate

* Visual QA under `make sim-slow` (`CHAOS_LATENCY_MS=2500`) shows zero blank flashes during SWR updates and zero stale-filter overwrites.
* Every component passes the [Developer Behavioral PR Checklist](./03_component_lifecycles_and_behavioral_ux.md#3-developer-behavioral--architectural-pr-checklist).
* Cache/rollup interactive slice latency $\le 250\text{ ms}$ (p95).

**Implementation status: Implemented; local exit gates verified.** Fresh and retained frontend deployments, slow-network browser QA, and the measured local latency gates passed for the workload above. Full release sign-off still requires the applicable cross-cutting checks on the target deployment.

## Phase 4: Adoption Enablers, Governance, Self-Monitoring SLOs & MCP (Weeks 13–15)

**Goal:** Ship the bridge features that make organizational rollout smooth—eliminating Git anxiety, spreadsheet escape, cutover distrust, and AI hallucinations.

### Concrete Tasks

1. **Visual Metric Draft Studio (`api/v1/drafts.py`, `MetricDraftModal.tsx`):** Let analysts draft and preview metrics visually and export clean YAML / automated Git PRs.
2. **Opt-In Maker-Checker & Snapshot Freeze (`gateway/approvals.py`, `ApprovalQueueView.tsx`):** Activate four-eyes sign-off UI and period-end snapshot locking for `tier: regulated` models; verify `tests/security/test_maker_checker.py`.
3. **Shadow Dual-Run Reconciliation Panel (`api/v1/reconcile.py`, `ReconciliationPanel.tsx`):** Build side-by-side Legacy vs. Caliper comparison logging and root-cause tagging to smooth enterprise cutovers.
4. **Governed CSV Export (`api/v1/phase4.py`):** Export bounded RLS-enforced results, using the existing background worker for larger requests; live Excel/Google Sheets connectors are deferred.
5. **Built-In 3-Pillar SLO & Adoption Health Dashboard (`slo_telemetry.yaml`, `SloHealthView.tsx`):** Dogfood Caliper on its own `query_audit_logs` and `reconciliation_runs`.
6. **Governed MCP AI Server (`api/mcp/server.py`):** Expose `list_semantic_catalog`, `lookup_glossary_term`, and `run_metric_query` with full RLS enforcement.

### Feature Verification Steps

| Feature | Steps to verify after building | Required pass evidence |
| :--- | :--- | :--- |
| Visual metric drafts | Create valid and invalid formulas, preview a private sandbox metric, export YAML, and propose through the configured Git provider. Test provider failure and retry. | Preview matches canonical execution; exported YAML reloads; ownership/glossary/security are present; failed proposals show errors and retries do not create duplicates. |
| Maker-checker and frozen snapshots | Attempt self-approval, unauthorized/cross-tenant approval, concurrent decisions, and operational vs. regulated promotion. Freeze a period, then ingest a late adjustment. | Four-eyes protection exists in API and DB; promotion follows tier policy; frozen results remain reproducible and auditable. |
| Reconciliation | Compare a matched pair, a genuine mismatch, and an explained legacy defect; exercise timezone/null/late-arrival differences and explanation sign-off. | Stored comparisons expose causes; unmatched differences remain open; only authorized explanations count toward cutover readiness. |
| CSV export (live sheets deferred) | Export data under restricted and unmask contexts; test formula injection, expired tokens, failures, and background export load. | Values match the canonical query result; no bypass of RLS/masking; exports are audited without starving interactive work. |
| SLO/adoption health | Generate known query, view, cancellation, reconciliation, export, and draft events; recompute each displayed metric independently, including empty windows. | Available pillars match source events; denominators/time windows and missing-data states are explicit; alerts trigger at documented thresholds. Unimplemented sources remain unknown. |
| Governed MCP | Call all three tools from a real MCP client; compare results with API/dashboard requests under the same intent and identity; test invalid/expired identity and cross-tenant attempts. | Catalog/glossary/query contracts agree across surfaces; the canonical security path is enforced; failures and provenance are surfaced accurately. |

### Phase 4 Exit Gate (Stage 1 Launch Readiness)

* External MCP client queries certified metrics and glossary terms accurately while being demonstrably blocked across tenants and masked on PII.
* `SloHealthView` tracks all 3 SLO pillars live.
* Stage 1 SLO targets verified locally: p95 live query $\le 3.0\text{ s}$, cache/rollup hit ratio $\ge 75\%$, security canary pass rate $= 100\%$.

**Implementation status: Partial; Phase 4 is not launch-ready.** The current code provides drafts, opt-in approvals, frozen exact query results, reconciliation, bounded CSV, partial SLO telemetry, and an authenticated MCP server. Live spreadsheet connectors are deferred, several SLO inputs remain unknown, and external MCP-client/provider/database verification is still required. App-managed approval does not prevent bypass through direct Git or deployment access; enforce branch protection and deployment policy outside the application.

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

### Feature Verification Steps

For each scale-up, first capture evidence that its trigger is met, establish the existing behavior/performance baseline, and define rollback. An adapter swap must pass the earlier phase checks as well as its row below.

| Scale-up feature | Steps to verify after building | Required pass evidence |
| :--- | :--- | :--- |
| Redis cache/distributed single-flight | Send identical and differently scoped requests across multiple API replicas; kill a lock owner and test Redis outage, TTL, invalidation, and stale refresh. | One shared execution for the herd; no context leakage; abandoned locks recover; outage behavior is explicit and measured. |
| DuckDB-WASM edge slicing | Compare server and browser results for complete datasets at/below 50K rows; test larger/truncated datasets, nulls, sorting, identity changes, and worker cleanup. | Exact parity; ineligible data stays server-side; loading is lazy; local sorting meets its target; prior identity data is discarded. |
| Separate bulkhead workers | Run sustained export/background load alongside interactive traffic; restart workers and exhaust their capped pools. | Interactive p95 stays at/below 3 s; job recovery is safe; resource limits and failure behavior are demonstrated. |
| Scheduled materialized rollups | Publish/refuse failed refresh generations; reconcile scheduled cubes with raw facts and benchmark the top query set. | Atomic freshness publication, exact metric parity, correct fallback, and measured latency/spend improvement. |
| Dedicated tenant compute queues | Saturate one tenant while another uses its assigned queue; test routing errors and per-tenant limits. | Isolation is preserved; unaffected tenants retain their SLO; failures do not silently route to unauthorized compute. |
| Air-gapped/residency deployment | Pre-provision dependencies; deploy with outbound traffic blocked and inspect browser/server network activity, including fonts, charts, telemetry, and authentication. | Required user journeys work without runtime egress; data remains in the approved boundary; deployment/recovery procedures are repeatable. |

### Phase 5 Exit Gate

Each activated upgrade requires a met trigger, passing adapter/cross-surface regression checks, measured improvement against its baseline, and a verified rollback procedure. Untriggered upgrades remain deferred, including browser-side slicing until its trigger is met.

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

### Feature Verification Steps

| Adoption feature | Steps to verify after activation | Required pass evidence |
| :--- | :--- | :--- |
| Rollout-track selection | Confirm the selected governance tier, infrastructure stage, first domain, and success criteria with accountable stakeholders. | Track selection is documented and justified by actual needs/SLOs, not organization size alone. |
| Metric spine | Review the chosen 5-20 KPIs with owners; validate formulas, glossary audiences, scope, and lineage against approved source fixtures. | Definitions and owners are signed off; genuinely different metrics have distinct names; executive metrics are 100% certified/audited. |
| Shadow dual-run | Run both systems for the same periods and scope; classify and sign off every variance. | 100% of checks are matched or explained for two consecutive reporting cycles before cutover. |
| Single-source cutover | Verify legacy edit freeze, scheduled-alert redirection, role access, and a live provenance-first meeting; exercise the rollback plan. | No competing mutable source remains; users can inspect provenance; rollback preserves approved definitions and snapshots. |
| Governed self-service, sheets, and MCP | Have analysts, Finance, and executive-assistant users complete their actual draft/slice/annotation/feed/tool journeys. | Training tasks succeed with correct scopes; cross-surface numbers match; failures are recoverable without bypassing governance. |
| Adoption bottleneck interventions | Generate or observe each diagnostic signal; verify draft review, live-feed, certification, reconciliation, and dead-tile interventions. | Alerts use defined windows/denominators; actions have accountable owners; archival is reviewed and recoverable. |
| Industry-domain recipes | Load each activated recipe with representative data and no code fork; test its time/cohort mapping, locked base, grain guards, PII, governance, and residency requirements. | Domain-specific results match approved fixtures while the same canonical engine and security tests continue to pass. |

### Phase 6 Exit Gate

Sign off per domain only after its metric spine, two-cycle reconciliation, cutover/rollback, role-based user journeys, and applicable governance/residency checks are verified. Continue monitoring adoption and SLOs after cutover; a successful launch is not proof of sustained adoption.

## Cross-Cutting Verification After Every Phase

Run applicable rows before phase sign-off and after changes to shared contracts, semantic models, authentication, deployment, or adapters. Future-only capabilities may be marked **Not applicable yet** with their introducing phase; already-built capabilities may not be skipped.

| Invariant | Verification scenario | Pass condition |
| :--- | :--- | :--- |
| Runtime/dependency parity | Boot fresh and retained-volume deployments; check logs, module imports, API readiness, and a complete authenticated browser journey. | Installed dependencies match lockfiles; all required surfaces work, not merely their builds or HTML endpoints. |
| Contract/type compatibility | Regenerate OpenAPI types; run `make check` and relevant suites; exercise actual success/error/202 responses through consumers. | Request/result shapes, status codes, nulls, schema/columns, and typed clients agree. |
| Tenant, role, scope, and PII isolation | Repeat equivalent operations across tenants, territories, ordinary/unmask roles, and identity changes, including cache, jobs, persistence, exports, and MCP when available. | No unauthorized rows, fields, metadata, cached content, or writes cross security boundaries; invalid identity fails closed. |
| Mathematical and cross-surface parity | Compare API, dashboard, raw/rollup, background, sheets, MCP, and edge outputs as introduced, using fixed intent, identity, semantic version, and dataset generation. | Dimensions, additive values, ratios, numerator/denominator/N, and comparison periods agree within declared tolerances. |
| Time and freshness correctness | Test month/year boundaries, timezones/DST, `as_of_date`, late arrivals, stale/missing watermarks, and mismatched rollup generations. | Correct period/cohort boundaries; no future snapshots leak into point-in-time results; stale data is never labeled fresh. |
| Persistence and lifecycle safety | Reload/restart; upgrade from the prior schema; test transaction failure, duplicate submission, job expiry/recovery, sandbox expiry, and frozen snapshots when introduced. | Durable state survives; partial writes are rolled back; retries follow declared semantics; lifecycle and authorization rules remain enforced. |
| Concurrency, cancellation, and recovery | Test cold-cache herds, one/all waiter disconnects, rapid filter changes, background contention, warehouse/metadata failures, and worker shutdown. | Shared work is waiter-safe; abandoned work stops; latest intent wins; failures are visible and persisted where possible. |
| Honest, accessible UX | Exercise fresh/stale/empty/error on every tile; retry/reset; inspect warnings, ratio readouts, certification, glossary links, responsive layout, keyboard/focus, and contrast. | No fake zeros or hidden stale state; provenance is accessible; every applicable item in the [behavioral PR checklist](./03_component_lifecycles_and_behavioral_ux.md#3-developer-behavioral--architectural-pr-checklist) passes. |
| Audit and observability | Correlate actual requests with persisted telemetry for success, cache, rollup, timeout, cancellation, and failure; interrupt audit persistence deliberately. | Stable request/trace IDs, correct source surface and timing/status fields; no success-shaped fallback when required auditing fails; secrets/PII are not logged. |
| Zero-egress and deployment safety | Verify with outbound traffic blocked after dependency provisioning; inspect browser/server requests; test local-only auth/chaos gates outside local mode. | No required runtime downloads/telemetry; local conveniences cannot bypass production security; persistent business volumes are preserved during repair. |
| Performance and adoption measurement | Measure the applicable phase thresholds and independently reconcile SLO/adoption counters. | Measurements meet the stated gates; empty/insufficient samples are unverified, not healthy; fast-path categories do not double-count requests. |

### Measurement and Evidence Rules

* Measure **compiler**, **warehouse**, **API end-to-end**, and **browser interaction** latency separately; report cold/raw, warm/cache, and rollup runs separately.
* Record dataset size/generation, intent mix, concurrency, adapter, environment, warm-up policy, sample count, and p95 calculation. Use at least 50 measured requests per latency class after separately recorded warm-up; a single fast query does not establish p95.
* For the 50-request herd, begin with an empty relevant cache and verify the **actual warehouse execution count**, not just successful response count.
* For cancellation, record client-aborted requests, remaining shared waiters, actual warehouse interruptions, and obsolete response overwrites. Report both adapter interruption and end-to-end superseded-request behavior; a browser abort alone does not prove warehouse cancellation.
* Keep the existing thresholds: compilation p95 < 40 ms; local cohort-rollup p95 < 100 ms; interactive cache/rollup slice p95 <= 250 ms; standard live query p95 <= 3 s; fast-path ratio >= 75%; security canaries = 100%. The Phase 2 cancellation exit gate remains **> 95%**.
* Production-like release evidence also checks the [three SLO pillars](./01_complete_design_specifications.md#4-measurability-the-three-pillar-slo--adoption-health-framework): freshness compliance >= 99%, certified semantic coverage >= 90% (100% for executive decks), and 100% matched/explained reconciliation before cutover, plus the specified adoption warning thresholds.