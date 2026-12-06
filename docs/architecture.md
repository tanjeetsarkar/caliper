# Architecture

## Request and data flow

```text
Dashboard / REST / MCP / CSV / spreadsheet refresh
                     |
       JWT or short-lived one-use refresh code
                     |
       tenant + subject + roles + scopes + RLS
                     |
        tenant-pinned semantic bundle registry
                     |
      compiler -> policy checks -> query executor
                     |
       DuckDB warehouse + authoritative watermark
                     |
       result + semantic version + data generation
```

PostgreSQL stores metadata, dashboards, jobs, approvals, immutable semantic
release artifacts, events, and audit records. DuckDB holds the local analytical
facts and additive rollup. The frontend is React/Vite; FastAPI is the API
boundary. `QueryIntent` is the canonical contract rather than client-supplied
SQL.

All surfaces resolve the tenant's version before compilation and execution.
Security policies apply tenant and organizational row restrictions, mask
protected columns by default, and reject masked-column filters. The cache and
single-flight keys include the security context and semantic version.
Background jobs persist the verified context and version, reject expired
authorization, and fail if the tenant version changes before execution.
An access token is not stored with the job.

## Semantic releases

The shared baseline is under [semantic_models](../semantic_models). Each tenant
starts pinned to the baseline. Approved tenant files live under
`semantic_models/tenants/<sha256(tenant_id)>`; the version hashes exact
filenames, lengths, and bytes. Platform-owned security, sources, joins, and
other protected settings cannot be weakened by a tenant bundle.

A draft proposal captures the complete candidate bundle and its base version
in an immutable database artifact. A different qualified checker approves it.
The trusted GitHub workflow runs base-branch code, asks the application to
validate the PR and approval, and must be required by protected-branch
settings. Activation separately checks approval, exact PR content, latest
trusted successful check, branch protection, merged content, and locally
staged bytes. The tenant pointer changes only on activation.

Loaded versions are pinned in memory; mismatched on-disk bytes fail closed on
a new load or restart. This is not a distributed deployment protocol: see the
[staging constraint](operations.md#staging-and-activation) before operating it.
Direct GitHub, database, or infrastructure administrators are outside the
application's enforcement boundary.

## Freshness and execution

`caliper_ingestion_watermarks` in the warehouse is authoritative. A producer
must commit source tables, any matching rollup, and a new unique generation
watermark together. A rollup is used only when its generation matches the
source. Missing, invalid, future-dated, or changing watermarks fail explicitly.
An as-of date constrains business time but is not a historical snapshot.

Interactive execution has a 15-second maximum timeout. The PostgreSQL worker
uses `SKIP LOCKED`, bounded jobs, attempt fencing, recovery, and expiry.
Single-flight sharing and the cache are per API process, not distributed.
Cancellation evidence records a confirmed adapter interruption separately from
a client abort; a shared query is interrupted only when its final waiter leaves.

## Observability and trust

Query audits and product events feed tenant-scoped rolling SLOs. Saved
dashboard tile inventories determine semantic coverage; observed tile
viewport intersections and mature published inventories support
dead-tile calculations.
The on-demand synthetic security canary runs against a small in-memory
DuckDB/compiler fixture. Missing inventory, observations, or a current-version
canary produce unknown values, not success.

Code locations: [backend](../backend), [frontend](../frontend),
[integrations](../integrations), and [migrations](../backend/alembic/versions).
The older [blueprints](blueprints/) describe goals; current operating behavior
and unverified release gates are in [operations](operations.md).
