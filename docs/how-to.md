# How-to guide

The local demo has Acme analyst, Acme executive, Globex analyst, and Acme
compliance personas. The compliance persona cannot edit dashboards, but can
review and activate semantic releases, run the security canary, and unmask
permitted PII. Sign out before switching identities.

## Draft and release a metric

1. As an analyst, select the desired dashboard filters and open **Governance >
   Metric drafts**. Enter a unique metric name, display label, source,
   owner, stakeholder summary, analyst guidance, and glossary reference.
   Sum and average use an existing sum/average source; a ratio uses two
   eligible existing sum, average, count, or distinct-count metrics. A zero
   denominator produces null. Arbitrary SQL is not accepted by the builder.
2. Choose **Create draft**, then **Preview** or **Download YAML**. Preview is
   private to the draft owner and uses the selected query context; it does not
   publish the metric.
3. Select **Propose GitHub PR** to request independent approval. Sign out.
   A different Acme compliance persona opens **Governance > Approvals**, reviews
   the approval summary and **Review exact files**, enters a decision note, and
   approves or rejects. A maker cannot approve their own artifact.
4. After approval, the maker selects the same draft and **Propose GitHub PR**
   again. Provider failures are reported; retrying the same draft reuses its
   persisted idempotency key.
5. Once the trusted GitHub check passes, required branch protection is in
   place, and the PR is merged, an operator stages the exact approved files.
   A semantic steward selects **Activate release**. Only successful activation
   makes the new version official. See [operations](operations.md) before
   staging: the current on-disk layout requires coordinated maintenance.

The GitHub workflow, credentials, protected branch, reachable HTTPS endpoint,
and staging process must be configured first; they are not supplied by the
local demo.

## Freeze a result

Select the desired dashboard query and filters, choose an **as-of date** under
**Governance > Metric drafts**, and request a frozen result. The query must be
bounded to at most 2,000 rows. A different qualified checker approves it
under **Approvals**. The resulting data and provenance are fixed; access is
restricted to the original tenant, owner, and compatible security context.
An as-of date alone does not freeze warehouse contents.

## Reconcile a legacy number

Under **Governance > Reconciliation**, enter the legacy value for the first
selected metric. The UI compares one aggregate without dimensions using exact
represented decimal values; it does not apply a tolerance. For a discrepancy,
a separately authorized reviewer with compatible effective row-level and
masking access can record a substantive explanation.
The API also accepts source, period, and timezone labels. Reconciliation is
evidence for investigation, not automatic detection of every root cause.

## Export CSV

Under **Governance > Health & adoption**, select a row limit and **Export
CSV**. Interactive exports are limited to 5,000 rows; the 10,000-row option
uses the background worker and remains subject to token/job expiry. Results
use the caller's row-level and masking rules. Formula-like text cells are
escaped. Truncated results are rejected, not silently exported.

## Refresh a spreadsheet

This is a user-initiated refresh, not an unattended connector. Before using
real clients, the operator must deploy a reachable HTTPS Caliper origin and
verify the target Office/Google environment and organizational policy.

1. Select the dashboard query and filters. In **Governance > Health &
   adoption**, choose **Generate spreadsheet refresh code**. The issuing
   identity needs both `spreadsheet:refresh` and `query:execute`.
2. Treat the displayed code as a temporary bearer credential. Enter it only in
   the trusted script, once within 60 seconds; do not save it in the workbook,
   script, chat, logs, or source control. On an error or expiry, generate a
   new code. A code is consumed before query execution, even if execution
   fails, and is invalid if its semantic version changed.
3. For Excel, paste [CaliperRefresh.ts](../integrations/excel/CaliperRefresh.ts)
   into an Office Script and run it from Excel with the HTTPS origin and code
   as parameters. It replaces the contents of the **Caliper Data** worksheet
   without a confirmation prompt. Microsoft documents that external calls
   normally do not work through Power Automate or scripts stored on a
   SharePoint site; see its
   [Office Scripts external-call guidance](https://learn.microsoft.com/en-us/office/dev/scripts/develop/external-calls).
4. For Google Sheets, paste [Code.gs](../integrations/google/Code.gs) into a
   bound Apps Script project, set `CALIPER_ORIGIN` to the trusted HTTPS
   origin, authorize the requested permissions, reopen the sheet, and choose
   **Caliper > Refresh data**. The script asks before replacing an existing
   **Caliper Data** sheet.

Back up any existing sheet contents first. Refresh is capped at 5,000 rows and
5 MB; formula-like strings are escaped. The origin-wide CORS exception applies
only to the anonymous one-use refresh endpoint, not to token issuance or
other APIs. Actual Office and Google host behavior remains unverified.

## Use MCP

Connect a Streamable HTTP MCP client to the deployment's `/mcp` endpoint
with a valid bearer JWT containing `mcp:connect` and the relevant
`catalog:read` or `query:execute` scope. The tools are
`list_semantic_catalog`, `lookup_glossary_term`, and `run_metric_query`.
They use the same tenant-pinned semantic definitions, row-level security,
masking, and executor as REST. A real local MCP client is covered by the
integration tests; production identity and transport still require validation.

## Read SLOs

**Health & adoption** labels each metric measured, breached, or unknown.
Inspect its numerator, denominator or sample size, source, and window rather
than treating an unknown as healthy. A steward can run the synthetic security
canary; it checks the current bundle against synthetic compiler/DuckDB data,
not the production identity provider, warehouse, or network. See
[operations](operations.md) for measurement details.
