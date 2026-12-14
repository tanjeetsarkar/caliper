# Technical Specification: Caliper Auto-Ontology Compiler

**Repository:** `tanjeetsarkar/caliper`  
**Status:** Proposed Architecture Specification  
**Target Package:** `backend/app/ontology/`  
**Design Paradigm:** Shared Python Compiler Core + Dual Surface (CLI for CI/Drift + In-App Async Job for Onboarding)

---

## 1. Executive Summary & Architectural Goals

Caliper is a Git-backed, zero-copy semantic layer that compiles governed metric intents into safe SQL for PostgreSQL and DuckDB without copying warehouse data or permitting free-form user SQL. Its primary enterprise adoption bottleneck is the **cold-start modeling tax**: manually authoring `semantic_models/models/*.yaml` and `semantic_models/glossary.yaml` across hundreds of legacy tables with cryptic names and unenforced foreign keys.

This specification defines an optional **Auto-Ontology Compiler** (`backend/app/ontology/`) that executes a 5-stage **Profile → Cluster → Draft → Probe → Certify** pipeline directly against Caliper's existing read-only warehouse adapters (`postgres_adapter.py`, `duckdb_adapter.py`), SQLGlot compiler (`semantic/compiler.py`), validator (`semantic/validation.py`), PostgreSQL `SKIP LOCKED` job queue (`router/job_queue.py`), and Git draft workflow (`gitrepo/repo.py`).

### Core Architectural Constraints

1. **Zero New Infrastructure:** Do not introduce Neo4j, Neptune, or a standalone vector database. Reuse existing warehouse adapters, metadata PostgreSQL, and Git. Any future semantic embeddings live in `pgvector` inside Caliper's existing metadata PostgreSQL database.
2. **Zero-Egress Guarantee:** Stages 1, 2, and 4 are 100% deterministic with zero external network calls. Stage 3 communicates exclusively with a user-configured OpenAI-compatible local or VPC LLM endpoint (`CALIPER_LLM_BASE_URL`) and transmits only structural metadata profiles—never raw PII rows. When no LLM endpoint is configured, the compiler degrades gracefully to emitting a deterministic structural YAML skeleton.
3. **No Uncertified Auto-Publish (Guardrail 1):** All emitted models carry `tier: draft` and empirical provenance metadata. Draft models can be previewed by authorized `analyst`/`steward` roles but can never serve published dashboards, bypass `require_tenant_isolation`, or answer `mcp_server.py` queries until explicitly promoted via Git and Steward approval.
4. **Bounded Domain Scope (Guardrail 2):** Every discovery run must target a single bounded schema, table prefix, or explicit table list (target cluster size: 5–15 tables). Full-warehouse unfiltered scans are rejected at invocation time.

---

## 2. Package Architecture (`backend/app/ontology/`)

All discovery, profiling, clustering, drafting, probing, and drift logic resides in one pure Python package with no FastAPI or React coupling, enabling identical execution from `backend/app/cli.py` (Phase 1) and `backend/app/router/job_queue.py` (Phase 2).

| Module | Pipeline Stage | Responsibility | Key Existing Caliper Dependencies |
| :--- | :--- | :--- | :--- |
| `models.py` | Shared Types | Pydantic schemas for `TableProfile`, `DomainCluster`, `CandidateJoin`, `ProbeReport`, `DiscoveryConfig`, and `DiscoveryResult`. | `pydantic` |
| `profiler.py` | Stage 1 (Profile) | Extracts DDL metadata, column comments, optional dbt `schema.yml` descriptions, query-log join/aggregation patterns, uniqueness ratios, null rates, enum values, time/snapshot columns, and regex PII hints. | `adapters/postgres_adapter.py`, `adapters/duckdb_adapter.py`, `sqlglot` |
| `clusterer.py` | Stage 2 (Cluster) | Builds an undirected weighted table graph from declared FKs, query-log co-occurrence, and inclusion dependencies, partitioning into cohesive 5–15 table domain clusters. | `models.py` |
| `llm_client.py` | Stage 3 Helper | Thin async HTTP client for OpenAI-compatible local/VPC endpoints (`CALIPER_LLM_BASE_URL`, `CALIPER_LLM_MODEL`, `CALIPER_LLM_API_KEY`) with strict JSON schema enforcement and retry/timeout bounds. | `httpx` |
| `drafter.py` | Stage 3 (Draft) | Converts each bounded `DomainCluster` + `TableProfile` + top SQL snippets into candidate Caliper `models/*.yaml` and `glossary.yaml` structures (including all three required `audiences`: `stakeholder`, `analyst`, `developer`). | `llm_client.py`, `models.py` |
| `prober.py` | Stage 4 (Probe) | Runs deterministic read-only SQL probes against the warehouse: `COUNT(*)` fan-out chasm-trap checks, foreign-key join coverage rates, and `SemanticCompiler` + `validate_bundle()` dry-runs. | `adapters/*`, `semantic/compiler.py`, `semantic/validation.py` |
| `emitter.py` | Stage 5 (Certify) | Serializes verified drafts into formatted YAML with `tier: draft` and `auto_ontology` provenance tags; creates a Git branch (`caliper/drafts/ontology-<domain>`) or `.patch` file via `gitrepo/repo.py`. | `gitrepo/repo.py`, `semantic/loader.py` |
| `drift.py` | Stage 5 (Loop) | Compares live `semantic_models/` against current warehouse schemas, join cardinalities, and logged unmapped `mcp_server.py` queries to emit focused delta PRs. | `profiler.py`, `prober.py`, `emitter.py` |
| `pipeline.py` | Orchestrator | Wires Stages 1–5 with structured progress callbacks (consumed by CLI progress output and Phase 2 `async_jobs` status updates). | All modules above |

---

## 3. Stage-by-Stage Technical Design

### Stage 1: Deterministic Structural & Behavioral Profiling (`profiler.py`)

Before invoking any LLM, Stage 1 gathers empirical ground truth through Caliper's read-only warehouse adapters. All queries run with strict statement timeouts (`statement_timeout` / cancellable execution) and row sampling limits so profiling never degrades production workloads.

#### 3.1 Catalog & DDL Introspection

- **PostgreSQL (`postgres_adapter.py`):**
  - Tables and table comments via `information_schema.tables` joined with `pg_catalog.pg_class` and `pg_catalog.obj_description(c.oid, 'pg_class')`.
  - Columns, data types, nullability, and column comments via `information_schema.columns` joined with `pg_catalog.col_description(c.oid, ordinal_position)`.
  - Declared primary and foreign keys via `information_schema.table_constraints`, `key_column_usage`, and `constraint_column_usage`.
- **DuckDB (`duckdb_adapter.py`):**
  - Tables and comments via `duckdb_tables()` filtered by `schema_name`.
  - Columns and types via `duckdb_columns()`.
  - Declared constraints via `duckdb_constraints()`.
- **Optional External Context:** If a `--dbt-manifest` or `--dbt-schema-dir` path is supplied (CLI) or configured, parse dbt `schema.yml` descriptions and attach them to matching `TableProfile` and `ColumnProfile` objects.

#### 3.2 Warehouse Query-Log Mining (Graceful Degradation)

Query logs expose real join keys and business metrics even when physical foreign keys do not exist. Because query logs are not always available (e.g., DuckDB has no server-wide query history, and restricted PostgreSQL replicas may lack `pg_stat_statements` privileges), Stage 1 treats query-log mining as an **optional enrichment** with graceful fallback:

- **PostgreSQL:** Check `SELECT 1 FROM pg_extension WHERE extname = 'pg_stat_statements'` and read access. If permitted, fetch top 500 `SELECT` statements touching the scoped schema ordered by `calls DESC`.
- **Parsing with SQLGlot:** Parse each statement using `sqlglot.parse(sql, read=dialect)` and extract:
  - Co-occurring table pairs and exact `JOIN ... ON a.col = b.col` predicates.
  - Common `GROUP BY` dimension columns and `WHERE` filter columns.
  - Aggregation expressions (`SUM`, `COUNT`, `COUNT(DISTINCT ...)`, ratios `SUM(a)/NULLIF(SUM(b), 0)`).
- **Fallback Mode:** If `pg_stat_statements` is unavailable or the adapter is DuckDB, skip query-log extraction, record `query_log_available: false` in the provenance report, and rely on DDL metadata plus statistical inclusion-dependency profiling.

#### 3.3 Statistical Key, Grain, Timeline & PII Profiling

For each scoped table, run bounded sampling queries (capped at `SAMPLE_LIMIT = 50_000` rows via `TABLESAMPLE SYSTEM` on Postgres or `USING SAMPLE` on DuckDB):

- **Primary Key & Grain Detection:** Compute `COUNT(DISTINCT col) / NULLIF(COUNT(*), 0)` and null percentage. Columns with `uniqueness >= 0.999` and `null_rate == 0` are flagged as primary key candidates.
- **Enum / Low-Cardinality Dimension Detection:** String columns with `distinct_count <= 25` and non-PII names capture up to 15 sample values (e.g., `['pending', 'settled', 'cancelled']`) to ground business descriptions.
- **Dual-Timeline Detection:** Date/timestamp columns are classified by naming and distribution patterns into `origination_date` candidates (e.g., `created_at`, `originated_date`, `order_date`) vs. `as_of_column` snapshot candidates (e.g., `as_of_date`, `snapshot_date`, `loaded_at`).
- **Tenant & Security Hints:** Flag columns matching `tenant_id`, `org_unit_id`, `branch_id`, or `region_id` as candidate `tenant_column` / RLS columns.
- **PII Pattern Detection:** Flag columns for `security.masked_columns` using both column-name heuristics (`email`, `ssn`, `pan`, `aadhaar`, `phone`, `account_number`, `iban`, `dob`) and sampled regex hit-rates (`>= 20%` match against email/SSN/card/phone patterns). Sampled PII values are **never** forwarded to Stage 3.

---

### Stage 2: Bounded Domain Clustering (`clusterer.py`)

To prevent LLM context overflow and review fatigue, Stage 2 partitions profiled tables into cohesive sub-graphs of **5–15 tables** per cluster:

1. Construct an undirected weighted graph `G = (V, E)` where vertices `V` are scoped tables.
2. Assign edge weights between tables `(u, v)`:
   - Declared foreign key: `+1.0`
   - SQLGlot query-log `JOIN` co-occurrence: `+0.8 * log1p(join_frequency)`
   - Statistical inclusion dependency (matching column name/type with `>= 80%` sampled key overlap): `+0.6`
   - Shared table prefix (e.g., `fct_loan_*`, `dim_loan_*`): `+0.2`
3. Partition `G` using connected components followed by greedy modularity / Louvain-style splitting (implemented in pure Python with zero heavy graph dependencies) whenever a component exceeds `max_cluster_tables = 15`.
4. Tables with zero edges are grouped into a separate `unlinked_tables` diagnostic bucket rather than forced into arbitrary clusters.

---

### Stage 3: Neuro-Symbolic YAML Drafting (`drafter.py`)

Stage 3 processes one `DomainCluster` at a time so prompts stay compact, predictable, and auditable.

- **Prompt Input (Metadata Only):**
  - Cluster table list, column names/types, null/uniqueness stats, DDL/dbt comments, non-PII enum values, detected primary keys, candidate joins from Stage 1, and anonymized top SQL aggregation patterns.
  - Explicit target schema matching Caliper's `models/*.yaml` (`version: "1.1"`) and `glossary.yaml` (`version: "1.0"`).
- **Structured Output Requirements:**
  - Model metadata: `name`, `label`, `description`, `grain`, `primary_key`, `default_time_dimension`, `as_of_column`.
  - Security defaults: `require_tenant_isolation: true` (when tenant column detected or by default-deny policy), `tenant_column`, proposed `rls_policies`, and `masked_columns` (union of deterministic Stage 1 PII flags + LLM flags; LLM cannot remove a deterministic PII flag).
  - Dimensions and candidate metrics (`sum`, `count`, `count_distinct`, `avg`, `derived`, `locked_ratio`) with `terminology` and `glossary_refs`.
  - Candidate `joins` with explicit cardinality (`many_to_one`, `one_to_one`).
  - Matching `glossary.yaml` entries containing all three required audience fields (`stakeholder`, `analyst`, `developer`) validated by `SemanticLoader`.
- **Deterministic No-LLM Fallback:** If `CALIPER_LLM_BASE_URL` is unset (or `--no-llm` is passed), `drafter.py` deterministically synthesizes valid `tier: draft` YAML using table/column comments, detected primary keys, Stage 1 joins, numeric `sum` metrics, and placeholder stakeholder descriptions tagged `[REVIEW REQUIRED]`.

---

### Stage 4: Empirical SQL Verification — The Anti-Hallucination Gate (`prober.py`)

No draft reaches Git or a human reviewer without passing three deterministic checks against the live read-only warehouse:

#### 4.1 Fan-Out / Chasm Trap Test (100% Mandatory)

For every proposed join `base_table LEFT JOIN target_table ON base_table.fk = target_table.pk` declared as `many_to_one` or `one_to_one`:

```sql
WITH base_cnt AS (
  SELECT COUNT(*) AS n_base FROM <base_table>
),
joined_cnt AS (
  SELECT COUNT(*) AS n_joined
  FROM <base_table> b
  LEFT JOIN <target_table> t
    ON b.<fk_col> = t.<pk_col>
)
SELECT
  n_base,
  n_joined,
  CASE WHEN n_base = 0 THEN 0.0 ELSE (n_joined - n_base)::DOUBLE PRECISION / n_base END AS fanout_ratio
FROM base_cnt, joined_cnt;
```

*(For tables exceeding `PROBE_ROW_THRESHOLD = 1_000_000`, run the check on a deterministic time-bounded slice—e.g., the latest 30 days on `default_time_dimension`—or check target uniqueness directly via `SELECT COUNT(*) - COUNT(DISTINCT <pk_col>) FROM <target_table>`.)*

- **Decision Rule:** If `n_joined > n_base` (`fanout_ratio > 0`), the join **fails** the chasm-trap gate. It is stripped from the active model `joins` list and recorded in `auto_ontology.rejected_joins` with the exact `fanout_ratio` and diagnostic reason so reviewers see why it was blocked.

#### 4.2 Join Coverage Check

Measure foreign-key match rate against non-null keys:

```sql
SELECT
  COUNT(*) FILTER (WHERE b.<fk_col> IS NOT NULL) AS non_null_keys,
  COUNT(*) FILTER (WHERE t.<pk_col> IS NOT NULL) AS matched_keys
FROM <base_table> b
LEFT JOIN (SELECT DISTINCT <pk_col> FROM <target_table>) t
  ON b.<fk_col> = t.<pk_col>;
```

- **Decision Rule:** Compute `match_rate = matched_keys / NULLIF(non_null_keys, 0)`. Joins with `match_rate < 0.80` are flagged with `warning: low_join_coverage` (and below `0.20` are rejected automatically).

#### 4.3 SQLGlot Compilation & `validate_bundle()` Dry-Run

Construct an in-memory `files: dict[str, bytes]` bundle merging the existing `semantic_models/` with the drafted model and glossary entries, then run `load_and_validate(files)` from `backend/app/semantic/validation.py`:

- Verifies every metric compiles cleanly via `SemanticCompiler` under `_CONTEXT`.
- Verifies every dimension compiles cleanly with the model's metrics.
- Verifies `ctx_tenant_id` binding when `require_tenant_isolation` is enabled.
- Any individual metric failing compilation is dropped from the draft and logged in `auto_ontology.rejected_metrics` (with the exact `ModelValidationError` message) rather than crashing the whole discovery run.

---

### Stage 5: Git PR Certification & Weekly Drift Loop (`emitter.py`, `drift.py`)

#### 5.1 Draft Emission (`emitter.py`)

- Writes formatted YAML files (`models/<model_name>.yaml` and merged `glossary.yaml` additions) stamped with:
  - `tier: draft`
  - `auto_ontology` provenance block (run ID, timestamp, generator version, `empirical_join_match`, `fanout_checked: true`, `pii_candidates`, `rejected_joins`, `query_log_used`).
- Uses `gitrepo/repo.py` to commit to branch `caliper/drafts/ontology-<domain>-<short_id>` and push when a remote is configured, or generates a downloadable unified `.patch` file (mirroring `api/v1/drafts.py`).

#### 5.2 Continuous Drift & MCP Demand Loop (`drift.py`)

Run weekly via CI (`caliper drift`) or scheduled job:

1. **Schema Drift:** Re-runs Stage 1 catalog introspection for all live `models/*.yaml` tables and detects newly added columns, dropped/renamed columns, or data type changes.
2. **Cardinality Drift:** Re-runs Stage 4 fan-out checks on existing joins to catch upstream ETL changes that broke 1-to-many uniqueness before dashboards silently double-count.
3. **MCP / Glossary Gap Signals:** Queries `mcp_unmapped_queries` (logged whenever `mcp_server.py` or `MetricsPage` fails to resolve a user term at least `N >= 3` times in 7 days) and passes those terms as hints to Stage 3 so delta PRs prioritize real business demand.
4. **Focused Delta PR:** Opens a PR only when actionable diffs exist; never regenerates unmodified models.

---

## 4. Security & Governance Enforcement

| Control Area | Enforcement Mechanism |
| :--- | :--- |
| **No Uncertified Live Serving** | `SemanticLoader` and `QueryExecutor` reject `tier: draft` models on published dashboards, REST export endpoints, and `mcp_server.py`. Only explicit preview requests carrying `drafts:write` + `query:execute` scopes may query `tier: draft` models. |
| **Default-Deny Tenant Isolation** | Emitted models default to `require_tenant_isolation: true` if a tenant column is detected; if no tenant column is found, `emitter.py` emits an explicit `needs_security_review: true` flag that blocks `Make live` promotion until a Steward confirms single-tenant or configures `rls_policies`. |
| **PII Non-Leakage to LLM** | Stage 1 redacts all sampled values for any column flagged by PII name or regex heuristics before constructing Stage 3 prompts. Only column names, types, null rates, and non-PII low-cardinality enum values are sent to `CALIPER_LLM_BASE_URL`. |
| **Read-Only Warehouse Safety** | All Stage 1 and Stage 4 queries run exclusively through Caliper's existing read-only warehouse credentials (`CALIPER_DS_<NAME>_URL`) with bounded `LIMIT`/sampling and per-probe timeouts (`15s` default). |
