# Caliper Auto-Ontology: YAML Schema, Database & API/CLI Contracts

**Repository:** `tanjeetsarkar/caliper`  
**Scope:** Exact schema extensions for `semantic_models/`, PostgreSQL metadata migrations, REST API (`/api/v1/discovery`), and CLI (`caliper discover` / `caliper drift`).

---

## 1. Semantic Model YAML Schema Extensions

Caliper currently validates `semantic_models/models/*.yaml` (`version: "1.1"`) and `semantic_models/glossary.yaml` (`version: "1.0"`) inside `backend/app/semantic/loader.py` and `backend/app/semantic/validation.py`.

### 1.1 Tier Allowlist & Guardrail 1 (`backend/app/semantic/loader.py`)

Currently, `loader.py` does not enforce an explicit allowlist for `model.tier` (observed values are `"operational"` and `"regulated"`). Extend `_validate_model()` with:

- `ALLOWED_TIERS = {"draft", "operational", "regulated"}`
- Default remains `"operational"` from `project.yaml` (`defaults.tier`) for human-authored models.
- Auto-ontology emitted models **must** set `tier: draft`.
- Add helper `SemanticLoader.draft_models() -> list[str]` alongside `SemanticLoader.regulated_models()`.
- Enforce in `QueryExecutor.execute()` and `mcp_server.py`:
  - If `model["model"].get("tier") == "draft"` and the request is **not** an authorized draft preview (`preview_mode=True` with `drafts:write` scope), fail closed with `PermissionError("Draft models cannot serve production queries or MCP requests until certified.")`.

### 1.2 Model YAML Example with `joins` and `auto_ontology` Provenance

```yaml
version: "1.1"
model:
  name: loan_portfolio
  label: Loan Portfolio
  description: Daily loan-level exposure and delinquency facts linked to borrower and branch dimensions.
  tier: draft
  owner: Credit Risk Analytics
  data_source: risk_warehouse
  sql_table: analytics.fct_loans
  grain: one_row_per_loan_per_day
  primary_key: loan_snapshot_id
  default_time_dimension: as_of_date
  as_of_column: as_of_date

  # Optional provenance block emitted by Stage 5 (ignored by SQL compiler, preserved for Steward UI)
  auto_ontology:
    generated_by: caliper_auto_ontology
    generator_version: "1.0.0"
    run_id: "8b3c1f2e-9a41-4d7c-b812-0c5e2a1f94d0"
    generated_at: "2026-12-14T02:00:00Z"
    llm_model: "local/qwen2.5-coder-32b"
    query_log_used: true
    fanout_checked: true
    needs_security_review: false
    pii_candidates:
      - borrower_email
      - tax_id
    rejected_joins:
      - target_table: analytics.fct_loan_payments
        join_predicate: "loan_portfolio.loan_id = fct_loan_payments.loan_id"
        reason: "fanout_chasm_trap"
        fanout_ratio: 4.18
        detected_at: "2026-12-14T02:00:12Z"
    rejected_metrics: []

  joins:
    - name: dim_branch
      sql_table: analytics.dim_branches
      type: left
      cardinality: many_to_one
      on: "loan_portfolio.branch_id = dim_branch.branch_id"
      empirical_join_match: 0.994
      fanout_ratio: 0.0

  freshness:
    timestamp_column: loaded_at
    max_staleness_minutes: 1440

  security:
    require_tenant_isolation: true
    tenant_column: tenant_id
    masked_columns:
      - borrower_email
      - tax_id
    rls_policies:
      - name: tenant_boundary
        applies_to_roles: ["*"]
        sql_predicate: "loan_portfolio.tenant_id = :ctx_tenant_id"

  dimensions:
    - name: as_of_date
      type: time
      sql: loan_portfolio.as_of_date
      granularity: day
    - name: branch_region
      type: string
      sql: dim_branch.region_name
    - name: product_code
      type: string
      sql: loan_portfolio.product_code
    - name: borrower_email
      type: string
      sql: loan_portfolio.borrower_email

  metrics:
    - name: total_principal_balance
      label: Total Principal Balance
      type: sum
      sql: loan_portfolio.principal_balance_usd
      direction: higher_is_better
      terminology:
        glossary_refs: [principal_balance]
        stakeholder: "Total outstanding loan principal across active accounts."
        analyst: "SUM(principal_balance_usd) at loan_snapshot_id grain; filter by as_of_date."
```

### 1.3 Glossary YAML Contract (`semantic_models/glossary.yaml`)

Every auto-generated glossary term **must** populate all three audience keys required by `SemanticLoader`:

```yaml
version: "1.0"
terms:
  - id: principal_balance
    label: Principal Balance
    synonyms: [outstanding_principal, loan_balance, ead_principal]
    owner: Credit Risk Analytics
    audiences:
      stakeholder: "The remaining unpaid loan amount owed by borrowers as of the reporting date."
      analyst: "Additive daily snapshot balance from analytics.fct_loans.principal_balance_usd."
      developer: "Compiled as SUM(loan_portfolio.principal_balance_usd); requires single as_of_date filter."
```

---

## 2. Metadata PostgreSQL Database Migrations

All new tables live in Caliper's existing metadata PostgreSQL database (no external graph or vector DB).

### 2.1 Backward-Compatible `async_jobs` Extension (`job_queue.py`)

```sql
-- Migration 001: Support non-query async jobs on the existing SKIP LOCKED queue
ALTER TABLE async_jobs
  ADD COLUMN IF NOT EXISTS job_type TEXT NOT NULL DEFAULT 'query';

CREATE INDEX IF NOT EXISTS idx_async_jobs_type_status_priority
  ON async_jobs (job_type, status, priority, created_at)
  WHERE status = 'queued';
```

- `run_worker()` in `backend/app/router/job_queue.py` inspects `job["job_type"]`:
  - `'query'` → existing `QueryExecutor.execute(...)` path (100% unchanged).
  - `'ontology_discovery'` → dispatches to `OntologyPipeline.run(...)` with a longer configurable timeout (default `300s` vs. `15s` for interactive queries).

### 2.2 Discovery Runs & MCP Unmapped Query Telemetry

```sql
-- Migration 002: Track Auto-Ontology discovery runs and probe summaries
CREATE TABLE IF NOT EXISTS ontology_discovery_runs (
  id                UUID        PRIMARY KEY,
  tenant_id         TEXT        NOT NULL,
  owner_id          TEXT        NOT NULL,
  data_source       TEXT        NOT NULL,
  schema_name       TEXT        NOT NULL,
  table_filter      JSONB       NOT NULL DEFAULT '[]'::jsonb,
  domain_hint       TEXT,
  status            TEXT        NOT NULL, -- queued | profiling | clustering | drafting | probing | completed | submitted | failed
  stage_progress    JSONB       NOT NULL DEFAULT '{}'::jsonb,
  job_id            UUID        REFERENCES async_jobs(id),
  summary           JSONB,      -- counts: tables_profiled, models_drafted, joins_verified, joins_rejected, pii_flagged
  bundle_files      JSONB,      -- {relative_path: yaml_text}
  diagnostics       JSONB,      -- rejected_joins, rejected_metrics, warnings
  branch            TEXT,
  commit_sha        TEXT,
  error_message     TEXT,
  created_at        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  completed_at      TIMESTAMPTZ,
  submitted_at      TIMESTAMPTZ
);

CREATE INDEX IF NOT EXISTS idx_discovery_runs_tenant_created
  ON ontology_discovery_runs (tenant_id, created_at DESC);

-- Migration 003: Capture unmapped business terms from MCP and Glossary search for Stage 5 drift
CREATE TABLE IF NOT EXISTS mcp_unmapped_queries (
  id                UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
  tenant_id         TEXT        NOT NULL,
  surface           TEXT        NOT NULL, -- mcp | glossary_search
  raw_term          TEXT        NOT NULL,
  normalized_term   TEXT        NOT NULL,
  subject_id        TEXT        NOT NULL,
  occurred_at       TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_mcp_unmapped_tenant_term
  ON mcp_unmapped_queries (tenant_id, normalized_term, occurred_at DESC);
```

### 2.3 Optional Phase 3 `pgvector` Table (Guardrail 3)

Only enabled when `CALIPER_ENABLE_PGVECTOR=true` for large ontologies (>50 models) needing semantic routing in `mcp_server.py`:

```sql
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS ontology_embeddings (
  semantic_version  TEXT        NOT NULL,
  entity_type       TEXT        NOT NULL, -- model | metric | dimension | glossary_term
  entity_id         TEXT        NOT NULL,
  content_text      TEXT        NOT NULL,
  embedding         vector(768) NOT NULL,
  PRIMARY KEY (semantic_version, entity_type, entity_id)
);
```

---

## 3. REST API Contract (`backend/app/api/v1/discovery.py`)

Follows the exact conventions of `backend/app/api/v1/drafts.py`: OIDC `security_context_dependency`, explicit `require_scope()`, author-only mutation guards, and `.patch` download fallback.

**Router:** `APIRouter(prefix="/api/v1/discovery", tags=["discovery"])`

| Method & Path | Required Scopes | Purpose | Status |
| :--- | :--- | :--- | :--- |
| `GET /api/v1/discovery/sources/{source_name}/schemas` | `drafts:write` | Lists available schemas and table counts for the scoped Domain Picker on `AdminPage`. | `200` |
| `POST /api/v1/discovery/runs` | `drafts:write` | Validates bounded scope (1–15 tables or single schema), creates `ontology_discovery_runs` row, and enqueues an `ontology_discovery` job. | `202` |
| `GET /api/v1/discovery/runs` | `drafts:write` | Lists recent discovery runs for the authenticated tenant. | `200` |
| `GET /api/v1/discovery/runs/{run_id}` | `drafts:write` | Returns live stage progress, generated YAML bundle, empirical probe badges, and rejected joins/metrics. | `200` |
| `PATCH /api/v1/discovery/runs/{run_id}` | `drafts:write` (author-only) | Allows the Analyst to exclude tables, edit descriptions/masking, and re-run `validate_bundle()` before submission. | `200` |
| `POST /api/v1/discovery/runs/{run_id}/preview` | `drafts:write`, `query:execute` | Executes a sandboxed `QueryIntent` against the run's `tier: draft` bundle (never touches live SHA or published dashboards). | `200` |
| `POST /api/v1/discovery/runs/{run_id}/submit` | `drafts:write` (author-only) | Commits verified bundle to `caliper/drafts/ontology-<domain>-<id>` via `gitrepo/repo.py` and attempts `repo.push()`. | `200` |
| `GET /api/v1/discovery/runs/{run_id}/patch` | `drafts:write` | Downloads a unified Git `.patch` (`text/x-patch`) when Git push credentials are not configured. | `200` |

### Key Pydantic Request & Response Models

```python
class DiscoveryRunCreate(BaseModel):
    data_source: str = Field(..., min_length=1, max_length=64)
    schema_name: str = Field(..., min_length=1, max_length=128)
    tables: list[str] = Field(default_factory=list, max_length=15)
    domain_hint: str | None = Field(default=None, max_length=120)
    use_llm: bool = True

class DiscoveryProbeSummary(BaseModel):
    tables_profiled: int
    clusters_formed: int
    models_drafted: int
    joins_verified: int
    joins_rejected_fanout: int
    joins_warned_low_coverage: int
    pii_columns_flagged: int
    metrics_compiled: int
    metrics_rejected: int

class DiscoveryRunResponse(BaseModel):
    id: uuid.UUID
    data_source: str
    schema_name: str
    domain_hint: str | None
    status: Literal[
        "queued", "profiling", "clustering", "drafting",
        "probing", "completed", "submitted", "failed"
    ]
    summary: DiscoveryProbeSummary | None
    bundle_files: dict[str, str] | None
    diagnostics: dict[str, Any] | None
    branch: str | None
    commit_sha: str | None
    created_by: str
    created_at: datetime
    completed_at: datetime | None
```

---

## 4. CLI Contract (`backend/app/cli.py`)

Extends the existing `argparse` CLI (`python -m app.cli validate [DIR]`) with two new subcommands for Phase 1 onboarding and weekly CI drift jobs.

### 4.1 `caliper discover`

```bash
python -m app.cli discover \
  --source risk_warehouse \
  --schema analytics \
  --tables fct_loans,dim_branches,dim_borrowers \
  --domain "Retail Lending" \
  --project-dir semantic_models \
  --out-dir semantic_models \
  --max-cluster-tables 15 \
  --git-branch caliper/drafts/ontology-retail-lending
```

| Flag | Required | Default | Description |
| :--- | :--- | :--- | :--- |
| `--source` | Yes | — | Data source key declared in `project.yaml` (`CALIPER_DS_<UPPER>_URL`). |
| `--schema` | Yes | — | Single warehouse schema to scope discovery (enforces Guardrail 2). |
| `--tables` | No | All in schema (fails if >15 without `--cluster`) | Comma-separated table allowlist or prefix glob (e.g., `fct_loan_*`). |
| `--domain` | No | Schema name | Plain-English domain hint passed to Stage 3 drafting. |
| `--dbt-dir` | No | `None` | Optional path to dbt `schema.yml` files to enrich cryptic column descriptions. |
| `--no-llm` | No | `false` | Runs Stages 1, 2, and 4 deterministically and emits a structural YAML skeleton without calling an LLM. |
| `--dry-run` | No | `false` | Prints probe report and validation summary to stdout without writing files or creating a Git branch. |
| `--git-branch` | No | `None` | If set, writes output onto a new Git branch via `gitrepo/repo.py`. |

### 4.2 `caliper drift`

```bash
python -m app.cli drift \
  --project-dir semantic_models \
  --source risk_warehouse \
  --fail-on-breaking \
  --emit-patch drift_delta.patch
```

### 4.3 Environment Variables & Exit Codes

| Variable | Required | Purpose |
| :--- | :--- | :--- |
| `CALIPER_DS_<NAME>_URL` | Yes | Existing read-only warehouse connection URL. |
| `CALIPER_LLM_BASE_URL` | Optional | Local or VPC OpenAI-compatible endpoint (e.g., `http://vllm.internal:8000/v1`). |
| `CALIPER_LLM_MODEL` | Optional | Model identifier served by the private endpoint. |
| `CALIPER_LLM_API_KEY` | Optional | Bearer token for private LLM endpoint (if required). |
| `CALIPER_ONTOLOGY_SAMPLE_ROWS` | Optional | Sampling cap for Stage 1 profiling (default: `50000`). |

- **Exit Code `0`:** Discovery/drift completed cleanly (all emitted YAML passed `load_and_validate()`).
- **Exit Code `1`:** Validation or probe error (or breaking drift detected when `--fail-on-breaking` is set).
- **Exit Code `2`:** Configuration/scope violation (e.g., invalid `--source`, missing `--schema`, or unbounded table count >15 without clustering).
