# 03. Caliper Elaborate Component Lifecycles & Behavioral UX Architecture

> **How to Read This Document:** Every technical lifecycle begins with a **plain-language explanation** usable by executives, analysts, and new developers alike—followed by its **exact engineering specification**, **failure guardrails**, and **behavioral significance**.

---

## 1. Behavioral Psychology: Why Human Decision-Making Dictates Our Design

BI tools rarely fail because of weak SQL engines; they fail when the interface fights human cognitive limits and organizational trust dynamics. Five behavioral principles govern every line of code in **Caliper**:

1.  **Working Memory Holds 3–5 Chunks (Progressive Disclosure):**
    *   *Human Reality:* Dropping 16 charts and 12 filters onto one screen induces decision paralysis.
    *   *Engineering Rule:* Enforce a **3-Tier Layout**—Tier 1 shows 3–5 headline KPI cards; Tier 2 shows 2–4 primary visuals; Tier 3 (granular breakdowns, cohort triangles, raw tables) opens smoothly inside an on-demand slide-over drawer.
2.  **Latency Breaks Analytical Flow:**
    *   *Human Reality:* Response under **100 ms** feels physical and instantaneous; **100 ms – 1 s** preserves flow; over **5–10 s** causes users to stop asking follow-up questions or abandon the tab.
    *   *Engineering Rule:* Combine **Freshness-Hashed SWR Caching**, **Single-Flight Coalescing**, **Additive Rollup Routing**, **End-to-End Cancellation**, and **Lazy DuckDB-WASM**.
3.  **Eyes Process Visual Cues Before Brains Do Math (Pre-Attentive Design):**
    *   *Human Reality:* A bare number like `$1.42M` or `3.1%` forces mental comparison.
    *   *Engineering Rule:* Every metric declares `direction` in YAML (`higher_is_better` / `lower_is_better`). The backend computes period-over-period variance automatically; the UI renders neutral grays for baseline data and reserves saturated semantic color strictly for meaningful deltas, anomalies, and threshold breaches.
4.  **One Unexplained Number Triggers Permanent Spreadsheet Escape:**
    *   *Human Reality:* Once a leader catches one unexplained discrepancy or silent `$0` error, they stop trusting the platform and flee back to manual Excel exports.
    *   *Engineering Rule:* Every tile enforces **4 Explicit Health States**, displays a **Certification Shield** (*Sandbox* vs. *Certified* vs. *Audited*), embeds an inline **"Explain This Number"** popover backed by the 3-audience Glossary, and shows **Dual-Readout Ratios** (rate + exact numerator/denominator + sample size $N$).
5.  **Adoption Requires Meeting People Where They Work:**
    *   *Human Reality:* Business analysts shouldn't need to master Git CLI just to propose a metric, and Finance teams shouldn't be forced to abandon spreadsheets for what-if modeling.
    *   *Engineering Rule:* Provide **Visual Metric Draft Mode** (generating clean YAML PRs automatically) and a **Governed Live Spreadsheet Connector** routed through the exact same security and semantic pipeline.

---

## 2. Detailed Component Lifecycles

---

### Lifecycle 1: Identity, Hierarchical Security & Opt-In Maker-Checker Gate

#### Plain-Language Explanation
Think of Layer 2 like a bank vault's entry lobby with two doors. First, **passport control** checks every user's tamper-proof digital ID (a **JWT**), identifies their company (**tenant**), their place in the org chart (e.g., *West Zone* $\rightarrow$ *Branch 401*), and whether they are cleared to see sensitive personal details. Second, if someone tries to change an official audited rule (`tier: regulated`), a **four-eyes lock (Maker-Checker)** prevents the author from approving their own work—a second qualified reviewer must sign off before the change goes live.

#### Step-by-Step Lifecycle & Spec

~~~text
[Browser / Live Spreadsheet / MCP AI Client]
   │  Authorization: Bearer <signed_jwt>
   v
[1. Stateless Signature & Expiry Validation (< 15 ms)] ──(invalid)──> HTTP 401
   v
[2. Fail-Closed Claim Extraction]
   │  Requires: sub, tenant_id, roles[], rls_attributes{}
   │  Missing tenant_id? ──> HTTP 403 Forbidden
   v
[3. Frozen SecurityContext + Scope Inspection]
   │  Checks 'pii:unmask' scope (default: FALSE -> PII columns remain masked)
   v
[4. Per-Tenant Concurrency Semaphore]
   │  Active queries >= tenant.max_concurrency? ──> HTTP 429 Too Many Requests
   v
[5. Opt-In Governance Gate (Write/Promote endpoints only)]
   │  If target model tier == 'regulated':
   │    Insert into approval_requests (status='pending')
   │    Block promotion until checker_user_id != maker_user_id signs off
   v
[6. Forward to Layer 3 (Semantic Compiler)]
~~~

*   **Behavioral Significance:** Everyday startups using `tier: operational` experience zero approval friction, while regulated teams get audit-ready four-eyes governance out of the box simply by changing one line in YAML.

---

### Lifecycle 2: Semantic Compilation (Dual-Timeline, Locked Ratios, Masking & Grain Guards)

#### Plain-Language Explanation
Users never send raw database SQL to Caliper—they send a structured menu order (**`QueryIntent`**) like *"Show Cumulative Churn Rate by Starting Cohort Month as of November 30."*

The **Semantic Compiler** acts as an expert chef with strict safety checklists:
1.  **Recipe Lookup:** Finds the official formula in Git YAML (`models/*.yaml`) and pulls matching plain-English explanations from `glossary.yaml`.
2.  **Security Fencing & Redaction:** Locks rows to the user's tenant and territory, and masks sensitive personal columns (`***8421`) unless cleared.
3.  **Math Protection:** Prevents double-counting across joins (**Fan-Out Guard**), locks percentage denominators so filters cannot artificially skew rates (**Locked Ratio**), and computes exact cohort age across dual timelines (**Origin Date vs. Snapshot Date**).
4.  **Advisory Warnings:** Checks if the user accidentally mixed incompatible groups (like 12-month and 36-month contracts) and attaches a helpful, plain-English warning banner rather than silently displaying a misleading chart.

#### Concrete Compilation Example (`locked_ratio` + `as_of_date` + Column Masking)

When compiling `cohort_loss_or_churn_rate` with `as_of_date: "2026-11-30"` for a `regional_manager`:

~~~sql
WITH cohort_base AS (
    -- Static denominator isolated so downstream activity filters never shrink the starting base
    SELECT
        DATE_TRUNC('month', origin_month) AS origin_month,
        SUM(originated_value) AS __den_val,
        SUM(originated_account_count) AS __n_count
    FROM gold.rollup_cohort_additive
    WHERE (tenant_id = :ctx_tenant_id)
      AND (org_unit_id = ANY(:ctx_allowed_org_units))
      AND (snapshot_month = origin_month) -- Starting cohort snapshot
      AND (contract_term_bucket = ANY(:p_filter_0))
    GROUP BY 1
),
period_perf AS (
    -- Performance constrained strictly to Point-in-Time snapshot boundary
    SELECT
        DATE_TRUNC('month', origin_month) AS origin_month,
        DATEDIFF('month', origin_month, snapshot_month) AS __cohort_age__,
        SUM(impaired_or_churned_value) AS __num_val
    FROM gold.rollup_cohort_additive
    WHERE (tenant_id = :ctx_tenant_id)
      AND (org_unit_id = ANY(:ctx_allowed_org_units))
      AND (snapshot_month <= :p_as_of_date) -- Point-in-Time Reproducibility
      AND (contract_term_bucket = ANY(:p_filter_0))
    GROUP BY 1, 2
)
SELECT
    p.origin_month,
    p.__cohort_age__,
    p.__num_val / NULLIF(b.__den_val, 0) AS cohort_loss_or_churn_rate,
    p.__num_val AS __num_cohort_loss_or_churn_rate,
    b.__den_val AS __den_cohort_loss_or_churn_rate,
    b.__n_count AS __n_cohort_loss_or_churn_rate
FROM period_perf p
JOIN cohort_base b ON p.origin_month = b.origin_month
ORDER BY 1 ASC, 2 ASC
LIMIT 2000;
~~~

*   **Grain Guard Check:** If `contract_term_bucket` had *not* been filtered or grouped, `semantic/guards.py` appends `{code: "GRAIN_MIX_WARNING", message: "Mixing different contract terms..."}` to `ux_warnings[]`.
*   **Sample-Size Check:** After execution, any row where `__n_count < min_sample_size_threshold` (`100`) appends a `LOW_SAMPLE_SIZE` advisory so the UI visually flags thin pilot cohorts.

---

### Lifecycle 3: Freshness & Snapshot-Aware Caching, Rollup Routing & Single-Flight

#### Plain-Language Explanation
Suppose 100 people open the quarterly performance dashboard at 9:00 AM Monday. Three smart shortcuts keep the app feeling instantaneous while keeping database bills tiny:
1.  **Additive Rollup Shortcut (`rollup_matcher.py`):** Instead of scanning 500 million individual customer-month rows, the router checks if the requested dimensions and additive sums exist in the model's pre-summarized `rollup_table` (~500K rows). If so, it routes there automatically—shrinking query time from 12 seconds to 40 milliseconds with **zero** math approximation.
2.  **Tamper-Proof Fingerprint (Cache Key):** Every cached result is tagged with the exact SQL, tenant ID, RLS rules, semantic Git commit, data freshness timestamp, **and** `as_of_date`. Company B can never read Company A's cache, and new data invalidates stale keys automatically.
3.  **Carpooling (Single-Flight Coalescing):** If 100 people request the exact same uncached report simultaneously, only **1** query hits the warehouse while the other 99 share the result milliseconds later.

#### Exact Cache Key Formula

~~~text
cache_key = "qres:" + SHA256(
    canonical_json({
        "dialect": adapter.dialect_name,
        "semantic_version": semantic_loader.git_sha,
        "tenant_id": security_ctx.tenant_id,
        "pii_unmasked": "pii:unmask" in security_ctx.scopes,
        "rls_fingerprint": SHA256(sorted_rls_clauses + sorted_rls_params),
        "as_of_date": query_intent.as_of_date or "latest",
        "compiled_sql": compiled_sql,
        "query_params": sorted_user_params,
        "data_freshness_bucket": latest_freshness_timestamp_iso
    })
)
~~~

*   **Stale-While-Revalidate (SWR):** When data refreshes, returning the previous warm snapshot instantly (`state_classification: "syncing_stale"`) while quietly warming the new key eliminates blank white spinners completely.

---

### Lifecycle 4: Bulkhead Execution & End-to-End Query Cancellation

#### Plain-Language Explanation
When someone rapidly clicks five filters in two seconds, poorly built dashboards pile up five slow database queries—wasting money and occasionally displaying an *older* click on top of the newest one. Caliper cancels abandoned clicks all the way down to the database engine itself, while routing giant downloads to a separate slow lane (**Bulkhead Isolation**) so heavy exports never freeze executive screens.

#### Step-by-Step Spec
1.  **Browser Abort:** TanStack Query fires `AbortController.abort()` the instant a filter changes.
2.  **Waiter-Safe DB Kill:** FastAPI detects client disconnect and decrements `waiter_count` on the in-flight single-flight future. **Only when `waiter_count == 0`** does `CancellationRegistry` kill the warehouse query (`conn.interrupt()` in DuckDB, `pg_cancel_backend()` in Postgres, `SYSTEM$CANCEL_QUERY()` in Snowflake), recording `status='cancelled'` in `query_audit_logs`.
3.  **Bulkhead Lanes:** Interactive dashboard tiles (`priority: "interactive"`) run synchronously with a 15-second hard cap; CSV exports, scheduled alerts, and massive scans (`priority: "background"`) queue into PostgreSQL `async_jobs` claimed safely via `FOR UPDATE SKIP LOCKED`.

---

### Lifecycle 5: Client Rendering, Cohort Matrix UX & Lazy Edge Slicing

#### Plain-Language Explanation
Once numbers arrive in the browser, Caliper adapts the visual behavior to the type of question being asked:
*   **Executive Summary:** Clean KPI cards with directional variance pills and minimalist sparklines.
*   **Cohort / Vintage Analysis (`CohortMatrixTile.tsx`):** Displays cohorts as either an interactive multi-line **Seasoning Curve** or a heat-shaded **Cohort Triangle**. Includes two specialized behavioral tools:
    1.  **Calendar-Shock Diagonal Highlight:** Hovering any specific calendar month (e.g., *"Nov 2026"*) highlights the matching diagonal across all cohorts simultaneously (Age 12 of Nov 2025, Age 6 of May 2026, Age 1 of Oct 2026). This lets leaders spot in **2 seconds** whether a spike was caused by one bad starting cohort (horizontal/curve bend) or a company-wide external shock (diagonal band).
    2.  **Dual-Readout & Low-$N$ Caution:** Hovering any ratio point always reads `"2.40% (18 / 750 accounts)"`, and any point where $N < \text{min\_sample\_size\_threshold}$ renders dimmed with a dotted marker so executives never overreact to tiny pilot samples.
*   **Lazy Local Turbo Mode (`useEdgeSlice.ts`):** Opening the Explorer Drawer dynamically loads `@duckdb/duckdb-wasm` for sub-50ms local re-sorting and filtering on complete datasets ($\le 50,000$ rows, `truncated == false`).

---

### Lifecycle 6: Four Mandatory Tile States, Provenance & Anti-Bottleneck UX

Every `KpiCard`, `ChartTile`, and `CohortMatrixTile` must implement all four states honestly:

| State | Trigger | Visual Treatment | Behavioral Goal |
| :--- | :--- | :--- | :--- |
| **1. Fresh Data** | `data_present` + `fresh` | Crisp chart, muted neutrals, semantic delta pills, certification shield (*Certified* / *Audited*), subtle freshness timestamp. | Immediate 3-second executive scan. |
| **2. Syncing / Stale** | `syncing_stale` or `stale` | Full readable cached data + calm amber pill (*"Updating..."* or *"Data behind SLA"*). Never blanks out the screen. | Preserves analytical flow without hiding lag. |
| **3. True Zero / Empty** | `true_zero_empty` | Explicit message: *"No matching records for these filters."* Lists active filters with a 1-click **Reset Filters** button. | Prevents mistaking zero activity for a broken app. |
| **4. Error / Timeout** | Network / `5xx` / timeout | Honest error card explaining the fault, 1-click **Retry**, and `trace_id` for support. Never fakes `$0`. | Protects long-term platform credibility. |

#### Inline "Explain This Number" & 3-Audience Glossary
Clicking any metric's `?` icon opens `ProvenancePopover.tsx` displaying:
*   **Certification Badge:** *Audited (`regulated`)*, *Certified (`operational`)*, or *Unverified Sandbox (`sandbox` — expires in 30 days)*.
*   **Plain-English Meaning:** Stakeholder summary + clickable glossary chips (pulling from `glossary.yaml`).
*   **Exact Formula & Scope:** Human-readable formula, active RLS territory, applied `as_of_date`, and masked PII notice.
*   **Accountability:** Named metric owner, Git commit SHA, and exact data freshness timestamp.

#### Visual Metric Draft Mode (Eliminating "Git Anxiety")
Analysts who do not use Git CLI can click **"+ Draft New Metric"** inside the Explorer Drawer (`MetricDraftModal.tsx`):
1.  Build a formula or ratio visually using existing verified dimensions/metrics and preview it immediately inside their private session (badged *Sandbox*).
2.  Click **"Propose as Official Metric"**, filling in the Stakeholder Summary and Owner.
3.  Backend `api/v1/drafts.py` formats valid semantic YAML and opens a clean Git Pull Request (or Approval Request if `tier: regulated`) for data stewards to review and merge—bridging business agility and engineering governance cleanly.

---

### Lifecycle 7: Governed AI (MCP) & Live Spreadsheet Connector

#### Plain-Language Explanation
Two real-world habits normally shatter BI governance: **Finance exporting everything into Excel** and **teams pointing AI chatbots at raw databases**. Caliper channels *both* through the exact same governed pipe:
*   **Governed Live Spreadsheet Connector (`api/v1/sheets.py`):** Finance teams can refresh certified semantic tables directly inside Excel or Google Sheets via an authenticated, RLS-enforced URL—eliminating manual copy-paste while preserving live lineage and logging every pull.
*   **Governed MCP AI Server (`api/mcp/server.py`):** Exposes three safe tools—`list_semantic_catalog`, `lookup_glossary_term`, and `run_metric_query`. AI assistants read the exact same 3-audience glossary and execute `QueryIntent`s under the calling user's `SecurityContext`, guaranteeing AI answers match dashboards **100%** with zero hallucinations or data leaks.

---

### Lifecycle 8: Organizational Operating Contracts (Post-Launch Behavior)

Technology alone does not drive adoption—clear human habits around the tool do. Every role follows one lightweight operating rule:

| Role | Core Habit Inside Caliper | Anti-Pattern to Eliminate |
| :--- | :--- | :--- |
| **Data / Analytics Engineers** (*Semantic Stewards*) | Maintain `models/*.yaml` and `glossary.yaml` via Git PRs; review Analyst Metric Drafts within 5 business days; keep CI security tests at 100%. | Building one-off hardcoded SQL charts outside the semantic layer. |
| **Business / Risk Analysts** (*Explorers*) | Slice certified metrics in Explorer; annotate inflection points directly on charts; use Visual Metric Draft Mode when a KPI is missing. | Silently exporting CSVs every week to compute shadow KPIs offline. |
| **Executives & Leaders** (*Decision Makers*) | Enforce the **"Provenance-First Meeting Rule"**: when someone challenges a number, click *"Explain This Number"* live in the meeting rather than pausing for a 3-day email loop. | Demanding 20-chart mega-dashboards or accepting uncertified spreadsheet screenshots in board decks. |
| **Security & Compliance** (*Governors*) | Maintain default-deny role/hierarchy mappings; sign off `tier: regulated` Maker-Checker approvals; lock period-end frozen snapshots. | Relying on manual email sign-offs or after-the-fact spreadsheet audits. |

---

## 3. Developer Behavioral & Architectural PR Checklist

Verify every applicable item before merging any feature PR:

*   [ ] **No UI-Only Business Math:** Are all metric formulas and locked ratios defined in `semantic_models/` YAML?
*   [ ] **3-Audience Clarity:** Does every new metric or cohort include a plain-English stakeholder description and glossary links?
*   [ ] **Fail-Closed Security & Masking:** Are RLS policies and `masked_columns` declared, and do `make test-security` and `make test-analytics` pass 100%?
*   [ ] **Cancellation Wired:** Does every frontend query hook pass `AbortSignal` so rapid clicks kill obsolete warehouse work?
*   [ ] **All 4 Tile States + Dual-Readout:** Does the tile handle Fresh, Syncing/Stale, True Zero, and Error honestly, and show `(numerator / denominator, N)` on ratios?
*   [ ] **Grain & Sample Guardrails Surfaced:** Are `ux_warnings[]` (mixed tenures/terms or low $N$) rendered clearly without breaking the layout?
*   [ ] **Audit Telemetry Emitted:** Does the endpoint log `compile_ms`, `warehouse_ms`, `cache_status`, `served_via_rollup`, and `source_surface` into `query_audit_logs`?