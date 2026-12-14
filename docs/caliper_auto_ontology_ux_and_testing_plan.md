# Caliper Auto-Ontology: User Behavioral Flow, Frontend Spec & Test Plan

**Repository:** `tanjeetsarkar/caliper`  
**Frontend Scope:** `frontend/src/pages/AdminPage.tsx`, `ChangesPage.tsx`, `ExplorePage.tsx`, `MetricsPage.tsx`  
**Backend Test Scope:** `backend/tests/ontology/`

---

## 1. Behavioral Design Principles

Automated ontology tools commonly fail at the human boundary—either overwhelming Stewards with unreadable 1,500-line YAML dumps (causing rubber-stamping) or locking Analysts out of testing drafted metrics (driving Shadow BI). Caliper's UX is engineered around four behavioral guardrails:

1. **Bounded Intent at Entry:** Never offer a single-click "Scan Entire Warehouse" button. Guide Admins/Engineers to pick one concrete schema or 5–15 table domain right after verifying a data connection.
2. **Evidence-First Review:** Surface Stage 4 empirical probe results as scannable badges (`99.4% key match`, `0% fan-out`, `2 PII columns masked`) and isolate rejected chasm-trap joins in a dedicated diagnostics drawer so Stewards focus on policy, not syntax.
3. **Safe Live Preview Before Certification:** Reuse Caliper's familiar `Changes -> Preview` mental model so Analysts can query `tier: draft` models in `ExplorePage` against real warehouse data without ever touching published dashboards or Viewer/MCP views.
4. **Closed-Loop Demand Discovery:** Capture real unanswered searches from `MetricsPage` and `mcp_server.py` so weekly ontology updates solve actual user questions rather than modeling unused tables.

---

## 2. Role-by-Role Behavioral Flows & UI Specifications

### 2.1 Admin / Data Engineer — `AdminPage.tsx` (Data Connections)

**Trigger Point:** Inside the existing **Data connections** card next to the **Test connection** button.

- **New Action:** `Discover models` button (enabled only after connection health check passes; requires `drafts:write` scope).
- **Modal: Scoped Domain Discovery Picker:**
  - **Step 1 — Select Schema:** Dropdown populated via `GET /api/v1/discovery/sources/{source}/schemas` showing schema name and table count.
  - **Step 2 — Scope Tables (Guardrail 2):** Multi-select table checklist or prefix filter (e.g., `fct_loan_*`). Displays live counter (`Selected: 8 / 15 max`). If >15 tables are selected, prompts the user to narrow selection or confirm automatic sub-domain clustering.
  - **Step 3 — Domain Context:** Optional plain-English domain hint (e.g., *"Retail Lending"*) and toggle `Use private LLM for plain-English descriptions` (auto-disabled with an informative note if `CALIPER_LLM_BASE_URL` is not configured).
  - **Submit:** Calls `POST /api/v1/discovery/runs`, shows a live stage progress bar (`Profiling → Clustering → Drafting → Probing`), and links directly to `ChangesPage` once complete.

### 2.2 Analyst — `ChangesPage.tsx` & `ExplorePage.tsx` (Review & Preview)

**Landing Point:** New **Ontology drafts** sub-tab alongside existing **Drafts** and **Metric versions** on `ChangesPage.tsx`.

- **Summary Header Strip:** Shows `Tables Profiled`, `Models Drafted`, `Verified Joins`, `Blocked Fan-Out Joins`, and `PII Columns Flagged`.
- **Per-Model Review Card:**
  - **Empirical Evidence Badges:**
    - Green badge: `Fan-out checked: 0%`
    - Blue badge: `Join match: 99.4%` (Amber if `< 80%`)
    - Shield badge: `PII masked: borrower_email, tax_id` (immutable deterministic flags clearly marked)
    - Info badge: `Query log mined` or `Schema + statistical profile only`
  - **Inline Editing Controls:** Toggle individual tables/metrics on or off, edit plain-English `label`/`description` and `glossary.yaml` audience texts, and trigger instant server-side validation (`PATCH /api/v1/discovery/runs/{run_id}`).
  - **Excluded / Rejected Diagnostics Drawer (Collapsed by Default):** Lists every join blocked by Stage 4 (e.g., `fct_loan_payments — rejected: 4.18x row fan-out chasm trap`) and any metric that failed SQLGlot compilation, educating Analysts on why unsafe joins were excluded.
  - **Safe Preview Action:** Clicking **Preview in Explore** opens `ExplorePage.tsx` in draft-preview mode with a persistent top banner: *"Draft Preview Mode — Uncertified ontology bundle. Not visible to Viewers, Dashboards, or AI/MCP."*
  - **Submit / Export Action:** Clicking **Submit PR** calls `POST /api/v1/discovery/runs/{run_id}/submit` (creating branch `caliper/drafts/ontology-<domain>`). If Git push is disabled, displays the **Download `.patch`** button (`GET .../patch`), matching `drafts.py`.

### 2.3 Steward — `ChangesPage.tsx` (Metric Versions Certification)

**Existing Workflow Preserved:** No new approval mechanism is invented. Once the Git PR is reviewed and merged to `main`:

1. Steward clicks **Changes → Sync** to pull the new commit SHA.
2. Models still marked `tier: draft` appear with a `Draft (Uncertified)` pill and a **Certify & Promote** checklist verifying:
   - `require_tenant_isolation` and `rls_policies` reviewed (`needs_security_review == false`).
   - `masked_columns` confirmed for all flagged PII columns.
   - Target tier selected (`operational` or `regulated`).
3. Steward clicks **Approve** (Maker-Checker enforced for `regulated` tier) and **Make live**.

### 2.4 Viewer & AI/MCP Consumers — `MetricsPage.tsx` & `mcp_server.py`

- **Zero Exposure to Uncertified Drafts:** Viewers and MCP clients only ever see models promoted to `operational` or `regulated` on the live SHA.
- **Unmapped Query Capture:** When a Glossary search on `MetricsPage` returns zero results or an MCP tool call fails to match a requested metric/entity name, the backend asynchronously records `(tenant_id, surface, normalized_term)` in `mcp_unmapped_queries` to feed Stage 5's weekly drift loop.

---

## 3. Automated Testing & Verification Strategy (`backend/tests/ontology/`)

Every stage and guardrail must be verified automatically in CI using deterministic DuckDB fixtures (fast, zero external network dependencies) plus mocked OpenAI-compatible LLM responses.

| Test Suite File | Target Module | Critical Test Cases |
| :--- | :--- | :--- |
| `test_profiler.py` | `profiler.py` | DuckDB & Postgres catalog extraction; primary key uniqueness detection; dual-timeline (`as_of_date` vs `order_date`) classification; PII regex detection & redaction (assert zero PII sample values appear in serialized prompt payload); graceful fallback when `pg_stat_statements` is absent. |
| `test_clusterer.py` | `clusterer.py` | Connected component grouping on 30-table synthetic warehouse; hard cap enforcement (`len(cluster.tables) <= 15`); separation of zero-edge orphan tables into `unlinked_tables`. |
| `test_prober_chasm_trap.py` | `prober.py` | **SLO Gate (100% Catch Rate):** Synthetic DuckDB dataset with 5 valid `many_to_one` joins and 5 planted 1-to-many fan-out joins (e.g., orders → multiple shipments). Assert 5/5 valid joins pass with `fanout_ratio == 0.0` and 5/5 fan-out joins are rejected into `rejected_joins`. Also verify `< 80%` key-overlap warning and SQLGlot dry-run rejection of broken metrics. |
| `test_drafter_and_fallback.py` | `drafter.py`, `llm_client.py` | Mocked LLM JSON response compiles cleanly through `load_and_validate()`; verify all 3 `glossary.yaml` audience keys (`stakeholder`, `analyst`, `developer`) are populated; verify LLM cannot drop a Stage 1 deterministic PII flag; verify `--no-llm` deterministic skeleton mode passes `caliper validate`. |
| `test_guardrail_draft_isolation.py` | `loader.py`, `executor.py`, `mcp_server.py` | **Guardrail 1 Gate:** Load a bundle containing a `tier: draft` model. Assert `QueryExecutor` rejects standard queries, `mcp_server` omits the model from catalog and rejects execution, and `preview_mode=True` succeeds **only** when `drafts:write` + `query:execute` scopes are present. |
| `test_discovery_api_and_queue.py` | `api/v1/discovery.py`, `job_queue.py` | Enqueue `ontology_discovery` job alongside regular `query` jobs on `PostgresJobQueue`; verify worker dispatches both cleanly; verify author-only `403` on `PATCH`/`submit`; verify `.patch` download format; verify scope rejection when `len(tables) > 15`. |
| `test_drift_loop.py` | `drift.py` | Mutate synthetic DuckDB schema (add column, drop column, introduce duplicate key breaking an existing `many_to_one` join) and seed `mcp_unmapped_queries` (`>= 3` hits). Assert `caliper drift` detects all 3 changes and generates a focused delta patch without touching healthy models. |

---

## 4. Pilot Rollout Acceptance Checklist

Before promoting Auto-Ontology from Phase 1 CLI pilot to Phase 2 UI rollout:

- [ ] Run `caliper discover` on 2 representative domains (e.g., 1 Banking Credit Risk schema + 1 Retail Orders/Inventory schema).
- [ ] Confirm **100%** of planted and real fan-out joins are flagged/rejected by Stage 4 before PR review.
- [ ] Confirm Steward PR acceptance rate exceeds **70%** (merged unmodified or with minor description/policy edits).
- [ ] Confirm zero raw PII values appear in LLM request logs (verified via network/log inspection on `llm_client.py`).
- [ ] Confirm end-to-end onboarding time from warehouse connection to first live certified Metric Spine is **under 2 days**.
