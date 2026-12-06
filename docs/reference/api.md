# API reference

Everything the web app does goes through a JSON API, so scripts and other tools can do
the same. The full, always-current schema is served by every Caliper at **`/docs`**
(interactive) and **`/openapi.json`**.

## Authentication

Send the same access token the web app uses:

```bash
curl -H "Authorization: Bearer $TOKEN" https://caliper.example.com/api/v1/catalog
```

With single sign-on, get a token from your identity provider (for scripts, a
client-credentials or device-code flow whose token has the Caliper audience). In local
demo mode, `POST /api/v1/auth/local-token` with `{"persona": "analyst"}` returns one.

## What each role may call

| Scope | viewer | analyst | steward | admin | Used by |
| --- | :-: | :-: | :-: | :-: | --- |
| `catalog:read`, `query:execute`, `charts:read`, `dashboards:read`, `mcp:connect` | ✓ | ✓ | ✓ | ✓ | Reading metrics, running queries, viewing charts and dashboards, AI tools |
| `charts:write`, `dashboards:write`, `annotations:write`, `drafts:write`, `exports:csv` | | ✓ | ✓ | ✓ | Building, drafting metrics, CSV download |
| `versions:approve`, `versions:activate` | | | ✓ | ✓ | Approving and making metric versions live |
| `admin:read` | | | | ✓ | Setup checklist and data connections |

People can edit charts and dashboards they own; stewards and admins can edit any in
their organization. Every result is limited to the caller's tenant and row-level rules.

## Endpoints

| Area | Endpoints |
| --- | --- |
| Sign-in | `GET /api/v1/auth/config`, `GET /api/v1/auth/capabilities`, `POST /api/v1/auth/local-token` (demo only) |
| Metrics | `GET /api/v1/catalog` (data sets, fields, metrics, glossary, live version) |
| Queries | `POST /api/v1/query/execute`, `GET /api/v1/query/jobs/{job_id}` |
| Export | `POST /api/v1/exports/csv` (same body as a query) |
| Charts | `GET/POST /api/v1/charts`, `GET/PUT/DELETE /api/v1/charts/{id}` |
| Dashboards | `GET/POST /api/v1/dashboards`, `GET/PUT/DELETE /api/v1/dashboards/{id}`, `POST …/{id}/duplicate`, `GET …/{id}/export`, `POST /api/v1/dashboards/import` |
| Notes on charts | `GET /api/v1/dashboards/{id}/annotations`, `POST /api/v1/annotations` |
| Metric drafts | `GET/POST /api/v1/drafts`, `DELETE /api/v1/drafts/{id}`, `POST …/{id}/preview`, `POST …/{id}/submit`, `GET …/{id}/patch` |
| Metric versions | `GET /api/v1/versions`, `POST /api/v1/versions/sync`, `GET /api/v1/versions/{sha}/diff`, `POST …/{sha}/approve`, `POST …/{sha}/make-live` |
| Admin | `GET /api/v1/admin/setup`, `GET /api/v1/admin/connections`, `POST /api/v1/admin/connections/{name}/test` |
| Health | `GET /healthz` (no sign-in) |

## Running a query

```bash
curl -s -X POST https://caliper.example.com/api/v1/query/execute \
  -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
  -d '{
        "model": "orders",
        "metrics": ["revenue"],
        "dimensions": [{"name": "order_date", "granularity": "month"}],
        "time_range": {"dimension": "order_date", "preset": "last_12_months"},
        "filters": [{"dimension": "region", "operator": "in", "values": ["EMEA", "APAC"]}]
      }'
```

- Presets: `last_7_days`, `last_30_days`, `last_12_months`, `this_month`, `last_month`, or
  `start_date` + `end_date`.
- Filter operators: `eq`, `ne`, `gt`, `gte`, `lt`, `lte`, `in`.
- `"comparison": {"enabled": true}` adds the previous period (needs a `time_range`).
- If the warehouse is slow, the response contains a `job_id`; poll
  `GET /api/v1/query/jobs/{job_id}`.

The response includes the rows, the metric version used, data freshness and any
warnings (for example a small sample size).

## AI assistants (MCP)

Caliper is a [Model Context Protocol](https://modelcontextprotocol.io) server at
**`/mcp/`** (streamable HTTP), using the same bearer tokens and the `mcp:connect` scope.
Tools:

| Tool | What it does |
| --- | --- |
| `list_semantic_catalog` | Lists data sets, metrics and fields the person may see |
| `lookup_glossary_term` | Explains a business term |
| `run_metric_query` | Runs a governed metric query (same rules as the app) |

Assistants never see raw SQL access, and the same tenant and row rules apply.
