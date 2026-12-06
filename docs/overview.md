# Caliper overview

Caliper is a governed analytics application. A semantic model gives business
metrics, dimensions, glossary terms, and security rules a shared definition;
the dashboard, REST API, exports, spreadsheets, and MCP tools use the same
query executor. Every result is scoped to an authenticated tenant and carries
semantic and data-generation provenance.

## What stakeholders can do

| Need | Current capability |
| --- | --- |
| Explore trusted data | Filter dashboards and use Explorer and the glossary. |
| Propose a metric | Create a bounded sum, average, or ratio draft, preview it privately, and request independent review. |
| Preserve a result | Request an independently approved frozen result; it preserves the actual returned data, not a reconstruction of past warehouse state. |
| Compare reports | Record exact-decimal legacy comparisons and independently explain genuine discrepancies. |
| Work in spreadsheets | Export CSV or manually refresh Excel/Google Sheets with a one-use code. |
| Use an AI client | An authenticated MCP client can list the catalog, look up glossary terms, and execute governed metric queries. |
| Monitor adoption | Inspect measured SLOs and their evidence; missing evidence is shown as unknown. |

See the [quickstart](quickstart.md) for a local demonstration and the
[how-to guide](how-to.md) for workflows and limitations.

## Governance in plain language

An analyst's draft is not an official metric. A different qualified person
reviews an immutable full semantic bundle. After approval, a GitHub pull
request must pass a trusted check and the protected-branch requirements. A
steward must then activate the exact merged and locally staged bundle. A
webhook or merge by itself does not activate a metric.

Each tenant is pinned to its own approved semantic version, initially the
shared baseline. The platform retains control of tenant isolation, row-level
security, masking, source tables, joins, and other protected configuration.
The application cannot protect against an administrator who can change the
database, GitHub protection, trusted workflow, or deployment directly.

## Status and boundaries

Phase 4 capabilities are implemented and covered by local automated tests,
including an actual MCP protocol client. GitHub provider tests use a mock;
Office Scripts and Apps Script tests use simulated hosts. A real protected
GitHub repository, target deployment, identity integration, and actual Excel
and Google Sheets clients still need end-to-end verification.

**This is not a production launch approval.** In particular, the local demo
identity issuer and Compose stack are not a production identity or deployment
solution; the synthetic security canary is not a production penetration test.
See [operations](operations.md) for the concrete release gates and known
operating constraints.
