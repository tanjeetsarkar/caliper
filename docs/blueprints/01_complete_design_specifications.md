# 01. Complete Concrete Design Specifications, Universal Terminology & Vision

> **Product:** **Caliper** — *BI without the drift.*
> **Architecture Pattern:** Five-Layer Modular Monolith with a Decoupled Git-Backed Semantic Core
> **Core Mandate:** Simple by default for Day-1 teams, strict by opt-in for regulated enterprises, mathematically measurable in production, and universally intelligible across executives, analysts, and engineers.

---

## 1. Vision, Brand Positioning, and General-Purpose Simplicity

**Caliper** is a self-hostable BI platform built on a Git-backed semantic core. It pairs engineering-grade metric governance with a fast, distraction-free interface—so dashboards, spreadsheets, and AI agents always report the exact same number.

Traditional Business Intelligence (BI) platforms trap organizations in a false choice:
*   **Heavy enterprise suites** provide strict governance, but bury users under slow dashboards, complex setup, and bloated infrastructure.
*   **Lightweight self-service tools** feel effortless on Day 1, but rapidly decay into **metric drift** (two dashboards displaying two different revenue or churn numbers), security leaks, and "data museums" full of stale charts nobody trusts.

### Target Audience Positioning
*   **For Enterprise Architects:** One canonical query contract across UI, CSVs, live spreadsheets, and MCP AI clients; zero data lock-in via warehouse pushdown; air-gapped VPC deployability; and clean, SLO-triggered scaling from a modular monolith.
*   **For Business Stakeholders:** Zero metric drift across decks and teams; one-click inline metric provenance ending reconciliation meetings; and progressive-disclosure layouts that surface variances and anomalies before raw detail.

### The Architectural North Star: "Simple by Default, Strict by Opt-In"
Caliper serves agile startups, mid-market SaaS/retail companies, and regulated institutions (banking, healthcare, insurance) from the **exact same clean codebase** by enforcing five non-negotiable invariants:

1.  **One Source of Business Truth:** Every business calculation, cohort rule, glossary definition, and security boundary lives in version-controlled declarative YAML—never buried inside UI click menus. Dashboards, live spreadsheets, CSV exports, alerts, and AI agents (via Model Context Protocol) all execute against this exact contract.
2.  **Opt-In Governance Tiers (Zero Premature Friction):** Every semantic model declares a lightweight tier (`sandbox`, `operational`, or `regulated`). An agile startup runs `operational` models with simple Git PR reviews; a bank flips a single line to `tier: regulated` to activate system-enforced Maker-Checker approvals, immutable period-end snapshots, and PII column masking—without rewriting application code.
3.  **Zero Proprietary Storage Lock-In:** Caliper never forces data duplication. Heavy aggregations push down to existing warehouses (DuckDB locally; Postgres, Snowflake, BigQuery, ClickHouse, or Trino in production).
4.  **Behavioral UX as a First-Class Engineering Spec:** Sub-second responsiveness, honest visual states, sample-size reliability warnings, and inline data provenance ("Explain This Number") are enforced directly in API contracts.
5.  **Contract-Stable Evolution:** Start with a single-container MVP (Stage 1) and scale to multi-tenant or air-gapped enterprise SaaS (Stage 3) by swapping internal adapters (e.g., In-Memory Cache $\rightarrow$ Redis) without changing a single business rule or chart component.

### High-Level Five-Layer Architecture

~~~text
+===========================================================================+
| LAYER 1: Progressive-Disclosure Client, Edge Slicer & Draft Studio        |
| React + TypeScript + ECharts + TanStack Query + Lazy DuckDB-WASM          |
| (Sub-100ms slicing, AbortController cancel, Inline Glossary & Provenance) |
+====================================|======================================+
                                     | HTTPS (JSON QueryIntent + JWT)
                                     v
+===========================================================================+
| LAYER 2: Security, Identity, Masking & Governance Gateway                 |
| Stateless JWT/OIDC -> Hierarchical Tenant/Role Claims -> Opt-In Approval  |
| Gate (Maker-Checker) -> Per-Tenant Quotas -> Immutable Audit Stream       |
+====================================|======================================+
                                     | Verified (QueryIntent, SecurityContext)
                                     v
+===========================================================================+
| LAYER 3: Git-Backed Semantic, Cohort & Metric Compiler                    |
| YAML Models + Glossary + Join/Grain Guards + Locked Ratios + Dual-Time    |
| Point-in-Time Snapshots + Mandatory RLS/Masking -> SQLGlot AST -> SQL     |
| (Exposed identically to UI, Exports, Live Spreadsheets & MCP AI Agents)   |
+====================================|======================================+
                                     | Compiled SQL + Security/Snapshot Hash
                                     v
+===========================================================================+
| LAYER 4: Hybrid Query Router, Freshness Cache & Rollup Orchestrator       |
| Freshness/As-Of Cache -> Single-Flight Coalescing -> Pre-Aggregated       |
| Additive Rollup Routing -> Fast/Slow Bulkheads & End-to-End Cancellation  |
+==========================|=============================|==================+
                           | SQL Pushdown                | Metadata & Audits
                           v                             v
+======================================+   +================================+
| LAYER 5A: External Analytical Engine |   | LAYER 5B: Thin Metadata Store  |
| DuckDB (Local) / Snowflake / BigQuery|   | PostgreSQL 16 (Layouts, Notes, |
| ClickHouse / Trino / Postgres        |   | Jobs, Approvals, Freeze Locks) |
+======================================+   +================================+
~~~

### Staged Evolution Model (Design for Today, Ready for Any Organization)

| Capability | Stage 1: Lean MVP ($< 100$ users) | Stage 2: Growth ($100 - 2,000$ users) | Stage 3: Enterprise / Regulated ($2,000+$ users) |
| :--- | :--- | :--- | :--- |
| **Deployment** | Single stateless FastAPI container | Horizontally scaled API replicas | Multi-region SaaS or Zero-Egress Air-Gapped VPC |
| **Query Cache** | In-process LRU + Asyncio Single-Flight | Shared Redis cluster + Single-Flight | Redis + Automated Additive Pre-Aggregation Rollups |
| **Async Jobs** | PostgreSQL `SKIP LOCKED` table | Dedicated worker pool on Postgres/Redis | Priority Bulkhead workers + Per-tenant quotas |
| **Governance** | Default-deny RLS + Git PR review | Visual Metric Draft PRs + Live Sheets API | System Maker-Checker + Immutable Frozen Snapshots |
| **Client Slicing** | Direct JSON rendering (ECharts) | Lazy DuckDB-WASM on Explorer views | Cohort Matrix + Calendar-Shock Diagonal Overlay |
| **AI Readiness** | Read-only MCP Semantic Catalog | Governed MCP `run_metric_query` tool | Root-cause narrative & reconciliation agents |

---

## 2. Universal Three-Audience Terminology Dictionary

A core cause of failed BI adoption is **vocabulary mismatch**: executives speak in business outcomes, analysts speak in cohorts and filters, and engineers speak in SQL ASTs and cache keys. Every concept below is defined simultaneously for all three audiences.

### Part A: System & Architecture Terminologies

| Term | Stakeholder / Business Meaning | End-User / Analyst Meaning | Developer / System Engineering Spec |
| :--- | :--- | :--- | :--- |
| **Semantic Layer (Metric Spine)** | The organization's single official rulebook for how KPIs like Revenue, Churn, or Delinquency are calculated. | The curated library of verified metrics and filters you pick from so you never write fragile formulas from scratch. | Layer 3 Git-tracked YAML compiler (`semantic/`) translating `QueryIntent` JSON into parameterized SQLGlot ASTs. |
| **Logical Boundary** | A business policy or access rule (e.g., "Europe managers only see Europe data" or "Paid Orders exclude cancelled orders"). | The filters, definitions, and role permissions active on your screen. | Declarative YAML policies (`rls_policies`, metric `filters`, `masked_columns`) compiled before execution. |
| **Physical Data Point** | The final trusted number plotted on a board deck or report (e.g., `$1.42M` or `2.4%`). | An exact bar height, line point, or table cell rendered in a chart. | Columnar JSON value mapped via pure frontend `transformProps` into ECharts Canvas coordinates. |
| **Metric Drift** | When two departments walk into a meeting with two different numbers for the same KPI. | Seeing different totals for "Active Customers" across two dashboards. | Uncontrolled formula duplication outside `semantic_models/`; prevented by banning raw SQL in `QueryIntent`. |
| **Default-Deny (Fail-Closed)** | Security policy where nobody sees sensitive data unless explicitly granted permission. | You only see the regions, branches, or accounts your role is approved for. | Compiler rejects startup or query execution (`403`) if a model lacks explicit `security` rules or claims. |
| **Row-Level Security (RLS) & Predicate Pushdown** | Automatic data fencing ensuring Company A or Branch A never sees Company B's records. | Your dashboard automatically scopes itself to your territory without manual filtering. | Parenthesized `AND (col = :ctx_claim)` predicates injected directly into the database `WHERE` clause. |
| **Column Masking** | Hiding sensitive personal details (names, emails, account IDs) while still allowing aggregate analysis. | Sensitive ID columns appear redacted (`***8421`) unless you hold special audit clearance. | SQLGlot rewrites `masked_columns` into masking expressions unless `SecurityContext.scopes` holds `pii:unmask`. |
| **Governance Tier** | How strict the sign-off process is for changing a business number (Experimental vs. Standard vs. Audited). | Visual badge on every chart showing *Sandbox*, *Certified*, or *Audited/Regulatory*. | Model YAML attribute `tier: sandbox \| operational \| regulated` controlling approval & snapshot rules. |
| **Maker-Checker (Four-Eyes Control)** | Requiring one person to propose a critical metric change and a *different* qualified person to approve it. | You see who authored and who approved an official KPI inside its info drawer. | Layer 2/3 workflow enforcing `checker_user_id != maker_user_id` before promoting `tier: regulated` rules. |
| **Data Provenance & Lineage** | Instant proof of where a number came from, who owns it, and how fresh it is. | The 1-click **"Explain This Number"** popover showing definition, formula, owner, and last update time. | Mandatory `QueryResult.provenance` JSON envelope carrying `semantic_version`, `freshness_at`, and `metric_definitions`. |
| **Dual-Timeline (Event Cohort vs. Snapshot Date)** | Tracking *when something started* separately from *when you measured its performance*. | Comparing groups that started in different months at the exact same age (e.g., Month 6 after signup or loan origination). | Separate `cohort_axis` (origin timestamp) and `as_of_column` (measurement snapshot) compiled into relative age (`age_periods`). |
| **Point-in-Time Reproducibility (`as_of_date`)** | Ability to replay last quarter's board report exactly as it looked on closing day, even if records changed later. | Picking a historical closing date ("As of March 31") to freeze the exact numbers reported then. | Optional `as_of_date` in `QueryIntent` constraining `snapshot_date <= :as_of_date` and hashed into cache keys. |
| **Locked Ratio Denominator** | Preventing percentages from becoming misleading when filtered or when accounts close over time. | Knowing whether a rate divides by *everyone who started* (static base) or *only those still active* (surviving base). | Metric `type: locked_ratio` with `denominator_scope` compiled via isolated CTEs so filters cannot distort the base. |
| **Grain & Fan-Out Guard** | Preventing accidental double-counting when combining summary tables with detailed line-item tables. | Automatic warning if you mix incompatible groups (e.g., annual vs. monthly plans, or 36m vs. 72m loans) on one curve. | Join cardinality checks (`many_to_one` safe; `one_to_many` blocked) plus YAML `mandatory_grain_guards` warnings. |
| **Single-Flight Coalescing** | Preventing 100 executives opening a Monday report from crashing or over-billing the database. | Dashboards stay fast even during peak company-wide reviews. | `asyncio.Future` (Stage 1) or Redis lock (Stage 2+) collapsing identical in-flight cache misses into 1 DB call. |
| **Stale-While-Revalidate (SWR)** | Showing yesterday's or last hour's snapshot instantly while quietly fetching live updates in the background. | No blank white loading screens—numbers appear immediately with a subtle *"Updating..."* badge. | Returning `cache_status: hit_stale` with `state_classification: syncing_stale` while triggering async refresh. |
| **End-to-End Cancellation** | Stopping wasted cloud database bills when users rapidly click through filters. | Switching filters feels crisp; old slow clicks never overwrite your latest selection. | Browser `AbortController` $\rightarrow$ FastAPI disconnect listener $\rightarrow$ warehouse `interrupt()` / `pg_cancel_backend()`. |
| **Pre-Aggregated Additive Rollup** | Pre-summarized building blocks (counts and sums) that make hundreds of millions of rows slice in milliseconds. | Giant multi-year cohort reports load as fast as tiny spreadsheets. | Layer 4 router transparently redirecting compatible `QueryIntent`s to rollup tables while preserving exact ratios. |
| **Model Context Protocol (MCP)** | Safe bridge letting AI assistants answer business questions using official company rules rather than guessing. | Asking an AI assistant about KPIs and getting answers that match your dashboards 100%. | Layer 3/API MCP server exposing `list_semantic_catalog`, `lookup_glossary_term`, and `run_metric_query`. |

---

### Part B: YAML Field-by-Field Reference Dictionary

Every field used inside `semantic_models/*.yaml` is documented below so business stakeholders can review Pull Requests alongside engineers without guessing what any key does.

| YAML Key | Required? | Plain-English Meaning (Stakeholders & Users) | Technical Behavior (Developers) |
| :--- | :--- | :--- | :--- |
| `model.name` | Yes | Unique system nickname for this business dataset (e.g., `orders`, `subscriptions`, `loan_vintages`). | Referenced by `QueryIntent.model`; must be `snake_case`. |
| `model.tier` | No (Default: `operational`) | Certification level: `sandbox` (draft), `operational` (standard verified), or `regulated` (four-eyes audited). | Controls UI badge, cache audit depth, and whether Maker-Checker approval is enforced. |
| `model.owner` | Yes | Named person or team accountable when someone questions a number. | Rendered inside the UI *"Explain This Number"* popover and alert payloads. |
| `model.grain` | Yes | Plain statement of what 1 row represents (e.g., `"one_row_per_order"`, `"one_row_per_account_month"`). | Displayed in catalog; used by stewards to verify safe join design. |
| `model.as_of_column` | No | Optional date column representing when a periodic snapshot was recorded (enables historical replay). | Activates `QueryIntent.as_of_date` filtering and point-in-time cache key scoping. |
| `freshness.max_staleness_minutes` | Yes | How old data is allowed to be before the dashboard flags a warning badge. | Compared against `MAX(timestamp_column)`; sets `freshness_status: fresh \| stale`. |
| `security.require_tenant_isolation` | Yes | Safety lock ensuring separate companies/tenants can never see each other's rows. | Fail-closed check: if `true`, requires `tenant_column` and injects `:ctx_tenant_id`. |
| `security.rls_policies` | Yes | List of access fences restricting rows by role or organizational hierarchy (region, branch, territory). | Compiled into parenthesized SQL `WHERE` predicates with parameterized binding. |
| `security.masked_columns` | No | Columns containing sensitive PII (emails, account IDs) hidden by default. | Compiler wraps listed columns in redaction SQL unless user holds `pii:unmask` scope. |
| `security.mandatory_grain_guards` | No | Guardrails warning users if they combine incompatible business segments (e.g., monthly vs. annual plans). | If guarded dimension is neither filtered nor grouped, returns a non-blocking `ux_warnings[]` item. |
| `cohorts.origin_dimension` | No | The "start date" that groups records into cohorts (signup month, loan origination month, batch date). | Paired with `as_of_column` to auto-compile relative cohort age (`age_periods`). |
| `cohorts.age_unit` | No | Time unit for measuring cohort age (`day`, `week`, `month`, `quarter`). | Drives `DATEDIFF(age_unit, origin_dimension, as_of_column)` and Cohort Matrix X-axis. |
| `cohorts.age_label` | No | Friendly business label for the age axis (e.g., `"Months Since Signup"`, `"Months on Book (MOB)"`). | Rendered directly as the chart axis label and glossary tooltip title. |
| `metrics[].type` | Yes | How the number is calculated: `sum`, `count_distinct`, `avg`, `derived`, or `locked_ratio`. | Determines SQLGlot aggregation template and whether isolated denominator CTEs are generated. |
| `metrics[].denominator_scope` | For `locked_ratio` | Whether a percentage divides by the original starting cohort (`origin_cohort_base`) or current active records (`active_period_base`). | Controls CTE join granularity so downstream period filters never distort static denominators. |
| `metrics[].min_sample_size_threshold` | No | Minimum count ($N$) needed before a percentage is statistically trustworthy (e.g., `100`). | UI flags or grays out points where `denominator_count < threshold` to prevent misleading small-$N$ spikes. |
| `metrics[].direction` | Yes | Tells the interface whether going up is good (`higher_is_better`), bad (`lower_is_better`), or neutral (`neutral`). | Drives pre-attentive green/red/neutral semantic coloring on variance pills automatically. |
| `metrics[].terminology` | Recommended | Built-in plain-English business guide, examples, and synonyms attached right to the metric. | Surfaced automatically in Provenance popovers, Global Glossary search, and MCP AI context. |

---

### Part C: Cross-Industry Translation Map (One Engine, Many Domains)

Caliper stays simple because industry-specific analytics are **pure YAML configuration**, never custom hard-coded forks:

| Generic Caliper Primitive | SaaS / Subscription Business | E-Commerce / Retail | Banking / Credit Risk | Operations / Healthcare |
| :--- | :--- | :--- | :--- | :--- |
| **`origin_dimension`** | Customer Signup Month | First-Purchase Month | Loan Origination Month (Loan Vintage) | Patient Admission / Production Batch Date |
| **`as_of_column`** | Monthly Billing Snapshot | Order Fulfillment Snapshot | Month-End Ledger Snapshot (Data Vintage) | Follow-Up / Inspection Date |
| **`age_label`** | Months Since Signup | Months Since First Order | Months on Book (MOB) | Days Post-Discharge / Weeks in Field |
| **`locked_ratio` (`origin_cohort_base`)** | Net Dollar Retention (NDR) | Repeat Purchase Rate | 30+ / 90+ DPD Vintage Delinquency Rate | 30-Day Readmission / Defect Rate |
| **`mandatory_grain_guards`** | `billing_cycle` (Monthly vs. Annual) | `channel` (D2C vs. B2B Wholesale) | `tenure_bucket` (36m vs. 72m loans) | `facility_tier` or `product_line` |
| **`hierarchy_claim` RLS** | `geo -> region -> account_exec` | `country -> district -> store_id` | `zone -> region -> branch -> rm_id` | `network -> hospital -> ward_id` |
| **`tier` Default** | `operational` | `operational` | `regulated` (Maker-Checker + Freeze) | `regulated` (HIPAA Masking + Audit) |

---

## 3. Concrete Data & Interface Contracts

### Contract A: Shared Business Glossary Schema (`semantic_models/glossary.yaml`)
Lives alongside model YAML files in Git so stakeholders, users, and AI agents share exact terminology definitions.

~~~yaml
# semantic_models/glossary.yaml
version: "1.0"
terms:
  - id: cohort_age
    label: "Cohort Age (Lifecycle Period)"
    synonyms: ["Months on Book", "MOB", "Tenure Period", "Months Since Signup"]
    owner: "Analytics Governance Council"
    audiences:
      stakeholder: "How long a group of customers, orders, or loans has been active since starting—allowing fair apples-to-apples comparisons."
      analyst: "Integer offset between origin_dimension and as_of_column. Use this X-axis instead of calendar date to eliminate growth-rate distortion."
      developer: "Compiled via DATEDIFF(cohorts.age_unit, origin_dimension, as_of_column) in semantic/compiler.py."

  - id: static_origin_base
    label: "Static Starting Base (Locked Denominator)"
    synonyms: ["Originated Cohort Base", "Starting Cohort Size"]
    owner: "Finance & Risk Analytics"
    audiences:
      stakeholder: "Always measures rates against the total starting group, even after some accounts close or cancel."
      analyst: "Prevents artificial inflation of percentages when healthy accounts leave early. Check the N count on hover."
      developer: "Metric type 'locked_ratio' with denominator_scope: origin_cohort_base compiled using an unfiltered cohort CTE."
~~~

### Contract B: Generalized Declarative Semantic Model Schema (`semantic_models/models/*.yaml`)
Simple models only need the basic blocks (`model`, `freshness`, `security`, `dimensions`, `metrics`). Advanced blocks (`cohorts`, `mandatory_grain_guards`, `masked_columns`, `locked_ratio`) are cleanly **opt-in**.

~~~yaml
# semantic_models/models/cohort_performance.yaml
# (Works identically for SaaS Retention, E-Commerce LTV, or Banking Loan Vintages!)
version: "1.1"
model:
  name: cohort_performance
  label: "Account Cohort Performance"
  description: "Tracks lifecycle retention, revenue, or delinquency across starting cohorts."
  tier: operational                         # Flip to 'regulated' for Maker-Checker + Freeze locks
  owner: "Revenue & Risk Analytics (analytics@company.com)"
  data_source: "primary_warehouse"
  sql_table: "gold.fct_account_monthly_snapshots"
  rollup_table: "gold.rollup_cohort_additive" # Optional Stage 3 additive rollup for sub-100ms slicing
  grain: "one_row_per_account_per_snapshot_month"
  primary_key: "account_snapshot_id"
  default_time_dimension: "snapshot_month"
  as_of_column: "snapshot_month"            # Enables point-in-time historical reproducibility

  freshness:
    timestamp_column: "loaded_at"
    max_staleness_minutes: 1440             # 24h SLA (e.g., daily/monthly batch)
    check_query: "SELECT MAX(loaded_at) FROM gold.fct_account_monthly_snapshots"

  security:
    require_tenant_isolation: true
    tenant_column: "tenant_id"
    masked_columns: ["customer_email", "account_number"] # Masked unless scope 'pii:unmask'
    rls_policies:
      - name: "tenant_boundary"
        applies_to_roles: ["*"]
        sql_predicate: "cohort_performance.tenant_id = :ctx_tenant_id"
      - name: "org_hierarchy_scope"
        applies_to_roles: ["regional_manager", "branch_manager"]
        sql_predicate: "cohort_performance.org_unit_id = ANY(:ctx_allowed_org_units)"
    mandatory_grain_guards:
      - dimension: "contract_term_bucket"
        warning: "Mixing different contract terms or loan tenures (e.g., 12m vs 36m) can distort lifecycle seasoning curves."

  # Optional Dual-Timeline Cohort Configuration
  cohorts:
    origin_dimension: "origin_month"
    age_unit: "month"
    age_label: "Months Since Start (Age)"   # In banking: "Months on Book (MOB)"

  dimensions:
    - name: origin_month
      label: "Starting Cohort Month"
      type: time
      sql: "cohort_performance.origin_month"
      granularities: ["month", "quarter"]
    - name: snapshot_month
      label: "Measurement Snapshot Month"
      type: time
      sql: "cohort_performance.snapshot_month"
      granularities: ["month", "quarter"]
    - name: contract_term_bucket
      label: "Contract / Term Bucket"
      type: string
      sql: "cohort_performance.contract_term_bucket"
    - name: segment
      label: "Customer / Risk Segment"
      type: string
      sql: "cohort_performance.segment"
    - name: org_unit_id
      label: "Region / Branch Unit"
      type: string
      sql: "cohort_performance.org_unit_id"

  metrics:
    - name: active_volume
      label: "Active Volume"
      type: sum
      sql: "cohort_performance.current_balance_usd"
      format: "currency_usd"
      direction: "higher_is_better"
      terminology:
        glossary_refs: ["cohort_age"]
        stakeholder: "Total active dollar value remaining in this cohort at the measured month."
        analyst: "Sum of end-of-month active balances; additive across segments."

    - name: cohort_loss_or_churn_rate
      label: "Cumulative Loss / Churn Rate (Static Base)"
      type: locked_ratio
      numerator_sql: "SUM(cohort_performance.impaired_or_churned_value)"
      denominator_sql: "SUM(cohort_performance.originated_value)"
      denominator_count_sql: "SUM(cohort_performance.originated_account_count)"
      denominator_scope: "origin_cohort_base" # Static denominator immune to active-base drift
      min_sample_size_threshold: 100          # Flags thin/pilot cohorts in UI
      format: "percent"
      direction: "lower_is_better"
      terminology:
        glossary_refs: ["cohort_age", "static_origin_base"]
        stakeholder: "Percentage of starting cohort value that churned or became delinquent by this age."
        analyst: "Uses static originated base. Hover any point to inspect exact numerator, denominator, and sample size N."
~~~

### Contract C: Canonical `QueryIntent` Request Payload (JSON)
Unified across dashboards, Cohort Matrices, CSV exports, Live Spreadsheet Connectors, and MCP AI clients.

~~~json
{
  "client_request_id": "req_9f82a10c-4b2e-4f1a-8c3d",
  "source_surface": "dashboard_tile",
  "model": "cohort_performance",
  "metrics": ["cohort_loss_or_churn_rate", "active_volume"],
  "dimensions": [
    { "name": "origin_month", "granularity": "month" },
    { "name": "__cohort_age__" }
  ],
  "time_range": {
    "dimension": "origin_month",
    "preset": "last_12_months",
    "timezone": "UTC"
  },
  "as_of_date": "2026-11-30",
  "comparison": {
    "enabled": false,
    "mode": "previous_period"
  },
  "filters": [
    {
      "dimension": "contract_term_bucket",
      "operator": "in",
      "values": ["36_months"]
    }
  ],
  "order_by": [
    { "field": "origin_month", "direction": "asc" },
    { "field": "__cohort_age__", "direction": "asc" }
  ],
  "limit": 2000,
  "execution_options": {
    "allow_stale_cache": true,
    "priority": "interactive",
    "timeout_ms": 15000
  }
}
~~~

### Contract D: Canonical `QueryResult`, Dual-Readout & Provenance Envelope (JSON)
Every response includes certification tier, dual-readout ratio components (numerator/denominator/sample size), non-blocking grain warnings, and multi-audience terminology for the UI popover.

~~~json
{
  "request_id": "req_9f82a10c-4b2e-4f1a-8c3d",
  "status": "completed",
  "state_classification": "data_present",
  "data": {
    "schema": [
      { "name": "origin_month", "type": "time", "format": "YYYY-MM" },
      { "name": "__cohort_age__", "type": "integer", "label": "Months Since Start (Age)" },
      {
        "name": "cohort_loss_or_churn_rate",
        "type": "number",
        "format": "percent",
        "direction": "lower_is_better",
        "ratio_parts": {
          "numerator_col": "__num_cohort_loss_or_churn_rate",
          "denominator_col": "__den_cohort_loss_or_churn_rate",
          "sample_size_col": "__n_cohort_loss_or_churn_rate",
          "min_sample_size_threshold": 100
        }
      }
    ],
    "columns": {
      "origin_month": ["2026-01", "2026-01", "2026-10"],
      "__cohort_age__": [1, 2, 1],
      "cohort_loss_or_churn_rate": [0.0082, 0.0154, 0.0410],
      "__num_cohort_loss_or_churn_rate": [8200.0, 15400.0, 1640.0],
      "__den_cohort_loss_or_churn_rate": [1000000.0, 1000000.0, 40000.0],
      "__n_cohort_loss_or_churn_rate": [420, 420, 48]
    },
    "row_count": 3,
    "truncated": false
  },
  "ux_warnings": [
    {
      "code": "LOW_SAMPLE_SIZE",
      "severity": "info",
      "message": "1 cohort point has fewer than 100 accounts (N = 48 in 2026-10 Age 1) and is dimmed for statistical caution."
    }
  ],
  "provenance": {
    "certification_tier": "operational",
    "semantic_version": "git:a84f91c",
    "model_owner": "Revenue & Risk Analytics (analytics@company.com)",
    "as_of_date_applied": "2026-11-30",
    "data_freshness_at": "2026-12-01T02:00:00Z",
    "freshness_status": "fresh",
    "cache_status": "hit_fresh",
    "served_via_rollup": true,
    "execution_ms": 22,
    "applied_security_policies": ["tenant_boundary", "org_hierarchy_scope"],
    "masked_columns_active": ["customer_email", "account_number"],
    "metric_definitions": [
      {
        "name": "cohort_loss_or_churn_rate",
        "label": "Cumulative Loss / Churn Rate (Static Base)",
        "stakeholder_summary": "Percentage of starting cohort value that churned or became delinquent by this age.",
        "analyst_guidance": "Uses static originated base. Hover any point to inspect exact numerator, denominator, and sample size N.",
        "formula_human": "SUM(impaired_or_churned_value) / SUM(originated_value) [Static Originated Base]"
      }
    ],
    "compiled_sql_hash": "sha256:4c1e9b0a..."
  }
}
~~~

### Contract E: Stateless `SecurityContext` & Hierarchical JWT Payload

~~~json
{
  "sub": "usr_7721",
  "tenant_id": "acme_corp",
  "roles": ["regional_manager"],
  "rls_attributes": {
    "allowed_org_units": ["ZONE_WEST", "BRANCH_401", "BRANCH_402"]
  },
  "scopes": ["query:execute", "dashboard:read", "annotation:write", "metric_draft:create"],
  "iat": 1796440000,
  "exp": 1796440900
}
~~~
*(Users requiring unmasked PII drill-down receive a short-lived, audited `pii:unmask` scope issued explicitly by the identity provider.)*

### Contract F: Thin Metadata Database Schema (PostgreSQL 16)
Adds lightweight opt-in tables for **Maker-Checker Approvals**, **Frozen Period Snapshots**, and **Shadow Dual-Run Reconciliation** while keeping zero analytical bulk data inside Postgres.

~~~sql
-- 1. Tenants, Dashboards & Contextual Annotations
CREATE TABLE tenants (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    max_concurrency INT NOT NULL DEFAULT 5,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE dashboards (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       TEXT NOT NULL REFERENCES tenants(id),
    slug            TEXT NOT NULL,
    title           TEXT NOT NULL,
    description     TEXT,
    certification   TEXT NOT NULL DEFAULT 'operational' CHECK (certification IN ('sandbox', 'operational', 'regulated')),
    layout_json     JSONB NOT NULL,
    created_by      TEXT NOT NULL,
    expires_at      TIMESTAMPTZ, -- Auto-expiry for 'sandbox' dashboards to prevent clutter
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, slug)
);

CREATE TABLE annotations (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       TEXT NOT NULL REFERENCES tenants(id),
    dashboard_id    UUID NOT NULL REFERENCES dashboards(id) ON DELETE CASCADE,
    metric_name     TEXT NOT NULL,
    point_timestamp TIMESTAMPTZ NOT NULL,
    note            TEXT NOT NULL,
    filter_context  JSONB NOT NULL DEFAULT '{}'::jsonb,
    author_id       TEXT NOT NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 2. Opt-In Maker-Checker Approvals (Activated for tier='regulated' models or KPI changes)
CREATE TABLE approval_requests (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           TEXT NOT NULL REFERENCES tenants(id),
    artifact_type       TEXT NOT NULL CHECK (artifact_type IN ('semantic_model', 'metric_draft', 'snapshot_freeze')),
    artifact_ref        TEXT NOT NULL, -- e.g., git commit SHA or PR URL
    maker_user_id       TEXT NOT NULL,
    checker_user_id     TEXT,
    status              TEXT NOT NULL CHECK (status IN ('pending', 'approved', 'rejected')),
    diff_summary_json   JSONB NOT NULL,
    decision_notes      TEXT,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    decided_at          TIMESTAMPTZ,
    CONSTRAINT chk_four_eyes CHECK (checker_user_id IS NULL OR checker_user_id <> maker_user_id)
);

-- 3. Immutable Period-End Frozen Snapshots (Regulatory & Board Reproducibility)
CREATE TABLE frozen_snapshots (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           TEXT NOT NULL REFERENCES tenants(id),
    model_name          TEXT NOT NULL,
    as_of_date          DATE NOT NULL,
    semantic_git_sha    TEXT NOT NULL,
    result_checksum     TEXT NOT NULL,
    approved_by_id      UUID NOT NULL REFERENCES approval_requests(id),
    locked_at           TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (tenant_id, model_name, as_of_date)
);

-- 4. Onboarding Shadow Dual-Run Reconciliation Log
CREATE TABLE reconciliation_runs (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id           TEXT NOT NULL REFERENCES tenants(id),
    model_name          TEXT NOT NULL,
    metric_name         TEXT NOT NULL,
    legacy_source_label TEXT NOT NULL, -- e.g., "Legacy PowerBI Pack" or "SAS Vintage Sheet"
    period_label        TEXT NOT NULL,
    legacy_value        NUMERIC(18, 6) NOT NULL,
    caliper_value       NUMERIC(18, 6) NOT NULL,
    variance_pct        NUMERIC(10, 6) NOT NULL,
    root_cause_note     TEXT,
    status              TEXT NOT NULL CHECK (status IN ('matched', 'explained_legacy_bug', 'open_discrepancy')),
    checked_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- 5. Stage 1 Async Job Queue & Structured Telemetry Audit Log
CREATE TABLE async_jobs (
    id              UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id       TEXT NOT NULL,
    request_id      TEXT NOT NULL UNIQUE,
    status          TEXT NOT NULL CHECK (status IN ('queued', 'running', 'completed', 'cancelled', 'failed')),
    priority        INT NOT NULL DEFAULT 10,
    payload_json    JSONB NOT NULL,
    result_json     JSONB,
    error_message   TEXT,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    started_at      TIMESTAMPTZ,
    completed_at    TIMESTAMPTZ
);
CREATE INDEX idx_async_jobs_poll ON async_jobs (status, priority, created_at) WHERE status = 'queued';

CREATE TABLE query_audit_logs (
    id                  BIGSERIAL PRIMARY KEY,
    trace_id            TEXT NOT NULL,
    tenant_id           TEXT NOT NULL,
    user_id             TEXT NOT NULL,
    source_surface      TEXT NOT NULL, -- dashboard_tile, explorer, csv_export, live_sheet, mcp_agent
    model_name          TEXT NOT NULL,
    semantic_version    TEXT NOT NULL,
    as_of_date          DATE,
    cache_status        TEXT NOT NULL, -- hit_fresh, hit_stale, miss, coalesced
    served_via_rollup   BOOLEAN NOT NULL DEFAULT FALSE,
    status              TEXT NOT NULL, -- completed, cancelled, failed, timeout
    compile_ms          INT NOT NULL,
    warehouse_ms        INT NOT NULL,
    total_ms            INT NOT NULL,
    rows_returned       INT NOT NULL DEFAULT 0,
    estimated_cost_usd  NUMERIC(10, 6) DEFAULT 0,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX idx_audit_tenant_time ON query_audit_logs (tenant_id, created_at DESC);
~~~

---

## 4. Measurability: The Three-Pillar SLO & Adoption Health Framework

Every telemetry event flows into `query_audit_logs` and `reconciliation_runs`, enabling Caliper to measure both **engineering performance** and **organizational adoption health**.

### Pillar 1: System & Cost Health (Engineering)
*   **Interactive Slice Latency (p95, Cache / Rollup / WASM Hit):** Target $\le 250\text{ ms}$.
*   **Live Warehouse Query Latency (p95, Standard Tile):** Target $\le 3,000\text{ ms}$.
*   **Cache & Rollup Hit Ratio ($R_{\text{fast}}$):** Target $\ge 75\%$ on recurring dashboards:
    $$R_{\text{fast}} = \frac{N_{\text{hit\_fresh}} + N_{\text{hit\_stale}} + N_{\text{coalesced}} + N_{\text{rollup}}}{N_{\text{total\_queries}}} \times 100\%$$
*   **Superseded Query Cancellation Efficiency ($R_{\text{cancel}}$):** Target $\ge 95\%$:
    $$R_{\text{cancel}} = \frac{N_{\text{warehouse\_cancelled}}}{N_{\text{client\_aborted}}} \times 100\%$$

### Pillar 2: Governance, Compliance & Trust Health (Data & Risk Teams)
*   **Semantic Coverage Ratio:** Percentage of active tiles backed by `operational` or `regulated` Git YAML (Target $\ge 90\%$; $100\%$ for executive decks).
*   **Freshness SLA Compliance:** Percentage of views where $(t_{\text{view}} - t_{\text{freshness}}) \le \text{max\_staleness\_minutes}$ (Target $\ge 99\%$).
*   **Reconciliation Match Rate (During Cutover):** Percentage of Shadow Dual-Run KPI checks matching legacy systems or closed with signed-off legacy bug explanations (Target $= 100\%$ before retiring legacy tools).
*   **Cross-Tenant & Masking Invariant Pass Rate:** Automated security canaries verifying zero tenant leakage and zero unapproved PII exposure (Mandatory $= 100\%$).

### Pillar 3: Behavioral & Adoption Health (Product & Leadership)
*   **Time to First Insight (TTFI):** Median seconds from dashboard open to meaningful dwell ($\ge 10\text{ s}$), drill-down, or annotation.
*   **CSV Export-to-View Ratio ($R_{\text{export}}$):** Alert threshold $> 15\%$ (signals a **trust gap** or spreadsheet-escape reflex):
    $$R_{\text{export}} = \frac{N_{\text{csv\_exports}}}{N_{\text{dashboard\_views}}} \times 100\%$$
*   **Spinner Abandonment Rate:** Sessions closed while any tile is still spinning (Target $< 2\%$).
*   **Dead-Tile Ratio:** Published tiles with $0$ views in 60 days (triggers automated archival review).
*   **Analyst Draft-to-Official Conversion Rate:** Percentage of Visual Metric Drafts promoted to official YAML within 5 business days (measures whether engineering is bottlenecking business analysts).

---

## 5. Future-Proofing: Swappable Adapter Interfaces

The backend codes strictly against five clean Python `Protocol` interfaces so upgrades require zero rewrites:

1.  **`CacheStore`:** `InMemoryLRUCache` (Stage 1) $\rightarrow$ `RedisCacheStore` (Stage 2/3).
2.  **`JobQueue`:** `PostgresSkipLockedQueue` (Stage 1) $\rightarrow$ `RedisStreamQueue` / Bulkhead Workers (Stage 2/3).
3.  **`WarehouseAdapter`:** `DuckDBAdapter` / `PostgresAdapter` (Stage 1) $\rightarrow$ `SnowflakeAdapter`, `BigQueryAdapter`, `ClickHouseAdapter`, `TrinoAdapter` (all supporting `execute_cancellable`).
4.  **`AuthProvider`:** Local JWT + Dev Persona Switcher (Stage 1) $\rightarrow$ Enterprise OIDC/SAML + Embedded Guest Tokens + Time-Bound PII Unmask Scopes (Stage 2/3).
5.  **`GitDraftProvider`:** Local YAML file export (Stage 1) $\rightarrow$ GitHub / GitLab / Bitbucket automated Pull Request API (Stage 2/3) powering the Visual Metric Draft Studio.