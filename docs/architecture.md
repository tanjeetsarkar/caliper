# Architecture

For architects and evaluators: what Caliper is made of, how a number gets to a
screen, and what it guarantees.

## Principles

1. **Git is the source of truth for meaning.** Metric definitions are YAML files in an
   ordinary Git repository. Caliper uses plain `git` (fetch, read, push a branch), so any
   Git host works. Reviews, pull/merge requests and CI stay on your Git host.
2. **One live version.** People always see numbers from exactly one commit, chosen by a
   steward. Merging to `main` doesn't change anything until someone presses **Make live**,
   and **Roll back** is one click.
3. **People ask for metrics, not SQL.** Every surface (web app, API, CSV, AI assistants)
   sends a *query intent* (data set, metrics, fields, filters). Caliper writes the SQL,
   so security rules can't be bypassed.
4. **Few moving parts.** One container, one PostgreSQL database, your warehouse, your
   Git repository and your identity provider.

## Components

```
                ┌───────────────────────── caliper container ─────────────────────────┐
 browser ──────►│ web app (React, served as static files)                               │
 scripts ──────►│ API (FastAPI)  ─► sign-in check ─► semantic layer ─► SQL compiler    │
 AI tools ─────►│ MCP server     ─┘   (OIDC JWT)     (live Git commit)  + security rules│
                │                                                       │              │
                │                     result cache + query sharing ◄────┤              │
                └───────┬─────────────────────┬────────────────────────┼──────────────┘
                        │                     │                        │
              PostgreSQL (metadata)   Git repository (metrics)   warehouse (read-only)
              charts, dashboards,     YAML models, glossary;     DuckDB or PostgreSQL;
              drafts, approvals,      bare clone cached in /data  one URL per data source
              live version, audit
```

| Part | Technology | Holds |
| --- | --- | --- |
| Web app | React, TypeScript, Vite, ECharts | Nothing; everything comes from the API |
| API | Python, FastAPI, SQLGlot | Nothing persistent; caches are rebuildable |
| Metadata database | PostgreSQL | Charts, dashboards, notes, drafts, approvals, the live version pointer, query audit log, background jobs |
| Metrics repository | Any Git host | Every metric definition and its history |
| Warehouse | DuckDB, PostgreSQL (adapters are small and pluggable) | Your data. Caliper only reads |

## How a number reaches the screen

1. The web app sends a query intent with the person's access token.
2. The token is verified against the identity provider (signature, issuer, audience,
   expiry). Claims become a *security context*: tenant, role, raw roles, org units.
3. Caliper reads the **live commit SHA** from PostgreSQL and loads that commit's YAML
   (cached in memory per commit).
4. The compiler checks that the metrics and fields exist, then builds SQL with:
   - the tenant filter (models with `require_tenant_isolation` fail closed if it can't
     be applied),
   - row-level rules for the person's roles,
   - masked columns replaced, and filters on them rejected.
5. If the data source has a watermark table and a matching pre-aggregated rollup is
   fresh, the rollup is used; otherwise the base table is.
6. The result is cached. The cache key includes the security context, the metric version
   and the data generation, so no one sees another person's rows. Identical concurrent
   queries share one warehouse call.
7. The response includes the rows, the metric version, data freshness and warnings. The
   query is written to the audit log.

Slow queries continue as background jobs (PostgreSQL `SKIP LOCKED` queue). A job keeps the
verified security context and metric version, not the access token, and fails if the
live version changes before it runs.

## How a metric changes

```
analyst: Changes → New metric draft ─► Preview (runs against real data)
                                       └► Submit ─► pushes branch caliper/drafts/<metric>
                                                    (or Download patch if Caliper can't push)
your Git host: review, CI runs `caliper validate`, merge to main
steward: Changes → Sync → (Approve, for regulated data sets) → Make live
anyone with the steward role: Roll back to this version
```

- **Sync** fetches the branch and lists new commits with their validation status and a
  readable diff (metrics added, changed, removed).
- Invalid commits can't go live.
- If a change touches a `regulated` data set, someone other than its author must approve
  it before it goes live. Rolling back across such a change needs approval too.
- The live pointer is a single row in PostgreSQL, so all replicas switch together.

## Security boundaries

| Boundary | Enforced by |
| --- | --- |
| Who someone is | Your identity provider; Caliper only accepts its signed JWTs (demo tokens only with `ENV=local`) |
| What they may do | Role → scopes on every API call (see [API reference](reference/api.md)) |
| Which rows they see | Tenant isolation and row-level rules compiled into every query |
| Which columns | Masked columns are never returned or filterable without the PII permission |
| What can go live | Validation, regulated-change approvals, and stewards; review of the YAML happens on your Git host |
| Warehouse access | A read-only database user that you control |

Outside Caliper's boundary: people with direct access to the Git host, the database or
the infrastructure. Protect `main` and the deploy credentials accordingly.

## Freshness

If `project.yaml` names a `watermark_table`, your loading jobs record a *generation* and
time for each source table there. Caliper shows how fresh the data is, warns when it is
older than `max_staleness_minutes`, and uses a rollup only when its generation matches
the source table's.

## Scaling

One container serves a team comfortably. Several replicas can run behind a load balancer
because they share PostgreSQL and Git. Caches and query sharing are per container. See
[Deploy to production](guides/deploy-production.md#scaling-and-limits).

## Code map

| Folder | Contents |
| --- | --- |
| [backend/app/api](../backend/app/api) | HTTP routes and the MCP server |
| [backend/app/semantic](../backend/app/semantic) | YAML loading, validation, SQL compiler, row-level security |
| [backend/app/gitrepo](../backend/app/gitrepo) | Plain-`git` access to the metrics repository |
| [backend/app/router](../backend/app/router) | Query execution, caching, rollups, background jobs |
| [backend/app/adapters](../backend/app/adapters) | Warehouse adapters and connection registry |
| [backend/alembic](../backend/alembic) | Database migrations |
| [frontend/src](../frontend/src) | Web app: pages, dashboard grid, chart plugins |
| [semantic_models](../semantic_models) | Demo metric definitions |
| [deploy](../deploy) | Production compose file, entrypoint, env template |

The [blueprints](blueprints/) are the original design notes, kept for history.
