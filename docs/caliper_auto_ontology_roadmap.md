# Caliper Auto-Ontology: Implementation Roadmap & SLO Verification Plan

**Repository:** `tanjeetsarkar/caliper`  
**Delivery Strategy:** Phased Hybrid (CLI Core MVP → In-App Async UX → Closed-Loop Drift & `pgvector` → Multi-Domain Enterprise Scale)

---

## 1. Strategic Sequencing Rationale

Building the shared compiler core (`backend/app/ontology/`) behind the CLI first (Phase 1) de-risks the hardest technical problem—**empirical accuracy on real legacy warehouses**—before investing in frontend UI or queue migrations. Phase 2 UI investment is explicitly gated on Phase 1 hitting its target Service-Level Objectives (SLOs).

| Phase | Target Horizon | Primary Deliverable | Go / No-Go Exit Gate |
| :--- | :--- | :--- | :--- |
| **Phase 1: CLI Compiler MVP** | Weeks 1–4 | `backend/app/ontology/` (Stages 1–5) + `caliper discover` CLI + `tier: draft` guardrails in `loader.py` / `validation.py`. | **100%** fan-out join catch rate on test suite; **>70%** PR acceptance rate on 2 pilot domains; **<2 days** cold-start time. |
| **Phase 2: In-App Discovery UX** | Weeks 5–8 | `async_jobs.job_type`, `/api/v1/discovery` endpoints, `AdminPage` domain picker, `ChangesPage` probe review & `Explore` preview. | End-to-end UI flow tested across all 4 roles (`Admin`, `Analyst`, `Steward`, `Viewer`) with zero `tier: draft` leakage to live dashboards or MCP. |
| **Phase 3: Drift & Demand Loop** | Weeks 9–12 | `caliper drift` CI job, `mcp_unmapped_queries` telemetry, automated weekly delta PRs, and optional `pgvector` MCP routing. | Weekly drift catches synthetic schema & join-cardinality breaks with zero false-positive full-repo regenerations. |
| **Phase 4: Enterprise Evolution** | Quarter 2+ | Domain-scoped release trains (decoupling single live SHA), Snowflake/BigQuery/Databricks adapters, and permissioned kinetic write-back layer. | Multi-domain promotion/rollback works independently without reverting sibling domains. |

---

## 2. Detailed Engineering Work Breakdown

### Phase 1: Shared Compiler Core & CLI MVP (Weeks 1–4)

#### Milestone 1.1: Schema Guardrails & Loader Updates (Week 1)
- **Modify `backend/app/semantic/loader.py`:**
  - Enforce `ALLOWED_TIERS = {"draft", "operational", "regulated"}`.
  - Allow optional `joins` and `auto_ontology` provenance blocks on `models/*.yaml`.
  - Add `SemanticLoader.draft_models()`.
- **Modify `backend/app/semantic/validation.py` & `backend/app/router/executor.py` & `backend/app/api/mcp_server.py`:**
  - Block `tier: draft` models from production queries, published dashboards, and MCP tools unless invoked in explicit `preview_mode` with `drafts:write` scope.
- **Acceptance Criteria:** Unit tests prove `caliper validate` accepts valid `tier: draft` bundles with `auto_ontology` metadata, rejects invalid tiers, and `QueryExecutor` / `mcp_server` fail closed on `tier: draft`.

#### Milestone 1.2: Stage 1 Profiler & Stage 2 Clusterer (Week 2)
- **Create `backend/app/ontology/models.py`, `profiler.py`, `clusterer.py`:**
  - Implement Postgres (`information_schema`, `pg_description`, optional `pg_stat_statements`) and DuckDB (`duckdb_tables()`, `duckdb_columns()`, `duckdb_constraints()`) catalog readers.
  - Implement bounded statistical sampling (uniqueness, nulls, low-cardinality enums, timeline classification, PII name + regex hints).
  - Implement SQLGlot query-log join/aggregation extractor with graceful fallback when logs are unavailable.
  - Implement weighted table-graph clustering capped at 15 tables per cluster.
- **Acceptance Criteria:** Profiling a 50-table synthetic DuckDB/Postgres schema completes in <15 seconds, masks PII sample values before leaving Stage 1, and partitions tables into accurate domain clusters.

#### Milestone 1.3: Stage 3 Drafter & Stage 4 Empirical Probe Gate (Week 3)
- **Create `backend/app/ontology/llm_client.py`, `drafter.py`, `prober.py`:**
  - Implement OpenAI-compatible local/VPC LLM client with structured JSON/YAML output and `--no-llm` deterministic skeleton fallback.
  - Ensure Stage 3 generates all three `glossary.yaml` audience entries (`stakeholder`, `analyst`, `developer`) and preserves all Stage 1 deterministic PII flags.
  - Implement Stage 4 `COUNT(*)` fan-out chasm-trap probes, `>= 80%` foreign-key coverage checks, and `load_and_validate()` compilation dry-runs.
- **Acceptance Criteria:** 100% of planted 1-to-many fan-out joins in test fixtures are automatically rejected and moved to `auto_ontology.rejected_joins`.

#### Milestone 1.4: Stage 5 Emitter & CLI Integration (Week 4)
- **Create `backend/app/ontology/emitter.py`, `pipeline.py` and modify `backend/app/cli.py`:**
  - Emit clean, deterministic YAML diffs and Git branches (`caliper/drafts/ontology-<domain>`) via `gitrepo/repo.py`.
  - Add `caliper discover` subcommand to `backend/app/cli.py` with `--dry-run`, `--no-llm`, and `--dbt-dir`.
- **Acceptance Criteria:** End-to-end CLI run against a real pilot Postgres/DuckDB schema produces a valid Git PR that passes `caliper validate` with zero manual syntax fixes.

---

### Phase 2: In-App Async Discovery & Behavioral UX (Weeks 5–8)

- **Week 5 (Queue & Migrations):** Apply `async_jobs.job_type` and `ontology_discovery_runs` migrations; extend `PostgresJobQueue` and `run_worker()` in `backend/app/router/job_queue.py` to dispatch `ontology_discovery` jobs with stage-by-stage progress updates.
- **Week 6 (Discovery API):** Implement `backend/app/api/v1/discovery.py` (schema listing, run creation, polling, draft editing, sandboxed preview, Git submit, `.patch` download) reusing `drafts:write` and `query:execute` scopes.
- **Week 7 (`AdminPage` & `ChangesPage` UI):** Add **Discover models** scoped domain picker next to verified connections on `AdminPage.tsx`; add **Ontology Draft Review** panel on `ChangesPage.tsx` with empirical probe badges (`99.4% match`, `0% fan-out`, `PII flagged`) and collapsed excluded-joins drawer.
- **Week 8 (`ExplorePage` Preview & QA):** Enable safe sandboxed preview of `tier: draft` bundles inside `ExplorePage.tsx` with a clear non-production banner; execute full 4-role RBAC and behavioral usability testing.

---

### Phase 3: Continuous Drift Loop & Demand-Driven AI (Weeks 9–12)

- **Week 9–10 (`drift.py` & `caliper drift`):** Implement weekly schema diffing (new/dropped/retyped columns) and join-cardinality regression probing; publish GitHub Actions / GitLab CI reference workflow templates in `docs/guides/`.
- **Week 11 (MCP & Glossary Telemetry):** Log unmapped terms from `mcp_server.py` and `MetricsPage` into `mcp_unmapped_queries`; feed recurring terms (`>= 3` hits/week) into `caliper drift` to prioritize delta PRs.
- **Week 12 (Optional `pgvector` Retrieval):** Add optional `ontology_embeddings` indexing on `Make live` promotion so `mcp_server.py` can retrieve relevant models/glossary terms cleanly when an enterprise ontology exceeds 50+ models.

---

### Phase 4: Enterprise Platform Evolution (Quarter 2+)

1. **Domain-Scoped Release Trains:** Decouple the single live Git SHA so independent business units (e.g., Retail Merchandising vs. Banking Credit Risk) can promote and roll back domain folders without blast-radius coupling.
2. **Cloud Data Warehouse Adapters:** Add read-only adapters for Snowflake, BigQuery, and Databricks under `backend/app/adapters/` (unlocking native `INFORMATION_SCHEMA.QUERY_HISTORY` mining at cloud scale).
3. **Governed Kinetic Layer (Separate Permissioned Module):** Following the semantic-vs-kinetic separation principle, introduce optional, explicitly permissioned operational write-back actions (e.g., case flagging, alert triggers) strictly isolated from read-only BI compilation.

---

## 3. SLO Measurement & Risk Register

### Measurable SLOs

| SLO Metric | Target | Measurement Method |
| :--- | :--- | :--- |
| **PR Acceptance Rate** | `> 70%` unmodified or minor edits | Track merged vs. closed `caliper/drafts/ontology-*` PRs and diff edit distance in Git history. |
| **Empirical Probe Catch Rate** | `100%` of fan-out joins flagged | Automated CI regression suite with planted 1-to-many chasm-trap joins + production drift audits. |
| **Domain Cold-Start Time** | `< 2 days` (connect → live Metric Spine) | Timestamp delta from `AdminPage` connection test to first Steward `Make live` promotion for a new domain. |

### Key Risks & Mitigations

| Risk | Likelihood | Impact | Mitigation |
| :--- | :--- | :--- | :--- |
| **Missing query logs on DuckDB or restricted Postgres replicas** | High | Medium | Stage 1 degrades cleanly to DDL + statistical uniqueness/inclusion-dependency profiling and flags `query_log_used: false`. |
| **Probe queries overloading production warehouse** | Medium | High | Enforce read-only replica connection, `50,000`-row sampling cap, time-sliced fan-out probes on >1M-row tables, and `15s` per-probe statement timeout. |
| **Steward review fatigue on large schemas** | Medium | High | Hard 15-table cluster cap (Guardrail 2), compact empirical badges, and automatic exclusion of failed fan-out joins before human review. |
| **LLM hallucinating business rules or removing PII masks** | High | High | Stage 4 empirical SQL gate blocks bad joins/SQL; deterministic Stage 1 PII flags are immutable (LLM can only add, never remove). |
| **Accidental exposure of `tier: draft` to executives/AI** | Low | Critical | Fail-closed enforcement in `QueryExecutor` and `mcp_server.py` blocking `tier: draft` outside authorized preview sessions. |
