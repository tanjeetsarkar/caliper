# Configuration reference

Caliper is configured with environment variables (or a `.env` file next to the backend).
Names are case-insensitive. Outside `ENV=local`, Caliper refuses to start without
`OIDC_ISSUER`, `OIDC_AUDIENCE` and `SEMANTIC_REPO_URL`, and names whichever is missing.

Templates: [`.env.example`](../../.env.example) (local) and
[`deploy/.env.production.example`](../../deploy/.env.production.example) (production).

## Core

| Variable | Default | Description |
| --- | --- | --- |
| `ENV` | `local` | `local` enables demo sign-in and sample data. Use `production` otherwise |
| `PUBLIC_URL` | `http://localhost:8000` | Address people use to open Caliper (sign-in redirects, links) |
| `CORS_ORIGINS` | `http://localhost:5173` | Comma-separated browser origins allowed to call the API, needed only when the web app is hosted separately |
| `STATIC_DIR` | *(image: `/opt/caliper/static`)* | Built web app to serve. Unset in development, where Vite serves it |

## Metadata database

| Variable | Default | Description |
| --- | --- | --- |
| `METADATA_DB_URL` | `postgresql+asyncpg://caliper:localdevpassword@localhost:5432/caliper_meta` | PostgreSQL for charts, dashboards, drafts, approvals and the audit log. Must use the `postgresql+asyncpg://` scheme |

## Warehouse

| Variable | Default | Description |
| --- | --- | --- |
| `CALIPER_DS_<NAME>_URL` | — | Connection URL for the data source `<name>` in `project.yaml`, e.g. `CALIPER_DS_PRIMARY_WAREHOUSE_URL=postgresql://reader:pw@host:5432/analytics` or `duckdb:///data/warehouse.duckdb` |
| `DUCKDB_PATH` | `../data/local_warehouse.duckdb` (image: `/data/local_warehouse.duckdb`) | DuckDB file used by a `duckdb` source with no URL (the demo) |

## Git (metric definitions)

| Variable | Default | Description |
| --- | --- | --- |
| `SEMANTIC_REPO_URL` | *(empty)* | Repository URL, SSH (`git@host:org/metrics.git`) or HTTPS. Empty in local mode: a demo repository is created from `SEMANTIC_DIR` |
| `SEMANTIC_REPO_BRANCH` | `main` | Branch whose commits become metric versions |
| `SEMANTIC_ROOT` | `semantic_models` | Folder inside the repository holding `project.yaml` (`.` for the top level) |
| `GIT_SSH_KEY_PATH` | — | Private key file for SSH remotes |
| `GIT_HTTPS_USERNAME` | `oauth2` | User name for HTTPS remotes (most hosts accept any value with a token) |
| `GIT_HTTPS_TOKEN` | — | Access token for HTTPS remotes |
| `GIT_AUTHOR_NAME` / `GIT_AUTHOR_EMAIL` | `Caliper` / `caliper@localhost` | Author of draft commits created from the app |
| `SEMANTIC_SYNC_INTERVAL` | `0` | Fetch new commits every N seconds; `0` = only when someone presses **Sync** |
| `SEMANTIC_REPO_CACHE` | `../data/semantic-repo.git` (image: `/data/semantic-repo.git`) | Local cache of the repository; safe to delete |
| `SEMANTIC_DIR` | `../semantic_models` | Local folder used to seed the demo repository |

## Sign-in

| Variable | Default | Description |
| --- | --- | --- |
| `OIDC_ISSUER` | — | OpenID Connect issuer URL. Setting it turns on single sign-on |
| `OIDC_CLIENT_ID` | — | Public (PKCE) client id used by the web app |
| `OIDC_AUDIENCE` | — | Expected `aud` of access tokens |
| `OIDC_SCOPES` | `openid profile email` | Scopes requested at sign-in |
| `OIDC_ROLES_CLAIM` | `roles` | Claim with the person's roles (dots for nesting, e.g. `realm_access.roles`) |
| `OIDC_ROLE_PREFIX` | *(empty)* | Prefix to strip, e.g. `caliper-` so `caliper-analyst` → `analyst` |
| `OIDC_DEFAULT_ROLE` | `viewer` | Role for people with none of `viewer`, `analyst`, `steward`, `admin` |
| `OIDC_TENANT_CLAIM` | `tenant_id` | Claim with the person's organization |
| `OIDC_DEFAULT_TENANT` | `default` | Organization used when the claim is missing |
| `OIDC_NAME_CLAIM` | `name` | Display name, used in approvals and the audit log |
| `OIDC_ORG_UNITS_CLAIM` | `rls_attributes.allowed_org_units` | Optional list exposed to row-level rules as `:ctx_allowed_org_units` |
| `JWT_SECRET` | development placeholder | Signs demo sign-in tokens. Only used with `ENV=local` |
| `JWT_ALGORITHM` | `HS256` | Algorithm for demo tokens |

## Development only

| Variable | Default | Description |
| --- | --- | --- |
| `CHAOS_LATENCY_MS` | `0` | Adds artificial warehouse latency to try loading states |
