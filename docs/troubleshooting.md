# Troubleshooting

Start with **Admin** → **Setup checklist**. It checks each part of the setup and links to
the right guide. Container logs (`docker compose logs caliper`) give the details.

## Starting up

| Symptom | Cause and fix |
| --- | --- |
| `OIDC_ISSUER is required outside local development` (or `OIDC_AUDIENCE`, `SEMANTIC_REPO_URL`) | Production needs sign-in and Git configured. Set the variable, or use `ENV=local` only for a demo |
| `applying database migrations` then a connection error | `METADATA_DB_URL` is wrong or PostgreSQL isn't reachable. It must start with `postgresql+asyncpg://` |
| `branch 'main' was not found on the remote` | Set `SEMANTIC_REPO_BRANCH`, or push a first commit |
| `semantic model directory not found` / `glossary.yaml is required` | `SEMANTIC_ROOT` doesn't point at the folder with `project.yaml`, `glossary.yaml` and `models/` |
| `/healthz` doesn't answer | Check the logs; the container exits if the configuration is invalid |

## Sign-in

| Symptom | Cause and fix |
| --- | --- |
| Provider says the redirect URI is invalid | Register exactly `${PUBLIC_URL}/auth/callback` and check `PUBLIC_URL` (scheme, host, no trailing slash) |
| Signed in, then *401* or sent back to sign-in | The access token's `aud` isn't `OIDC_AUDIENCE`, the token isn't a JWT, or its `iss` isn't exactly `OIDC_ISSUER` (watch trailing slashes). Decode a token at a JWT debugger you trust and compare |
| Everyone is a viewer | `OIDC_ROLES_CLAIM` doesn't match where your provider puts roles, or `OIDC_ROLE_PREFIX` doesn't match their names |
| People see no data | Their tenant (`OIDC_TENANT_CLAIM`, else `OIDC_DEFAULT_TENANT`) doesn't match the values in your `tenant_column`, or a row-level rule filters everything out |
| Masked columns show `***` for an admin | Intended. Unmasking needs `pii:unmask` in a `scopes` token claim (see [sign-in](guides/sign-in.md)) |

## Git

| Symptom | Cause and fix |
| --- | --- |
| *Permission denied (publickey)* | The deploy key isn't registered on the repository, or `GIT_SSH_KEY_PATH` points at the wrong file. The file must be readable by the container user (uid 10001) |
| *Authentication failed* over HTTPS | Token expired or lacks repository read (and, for drafts, write) access. Some hosts need a specific `GIT_HTTPS_USERNAME` |
| **Sync** shows nothing new | The change isn't merged into `SEMANTIC_REPO_BRANCH` yet, or touched files outside `SEMANTIC_ROOT` |
| A version is marked *invalid* | Open it on **Changes** to read the error, fix it in Git; run [`validate`](reference/cli.md) in CI to catch this before merging |
| **Submit** offers *Download patch* instead of pushing | Caliper's Git credentials can't push. Grant write access, or apply the patch yourself (`git am`) |
| **Make live** is disabled with *Needs approval* | The version changes a regulated data set; a steward other than the author must **Approve** it |

## Data and charts

| Symptom | Cause and fix |
| --- | --- |
| **Test connection** fails | Set `CALIPER_DS_<NAME>_URL` for the data source in `project.yaml`, check network access and credentials (see [Connect a warehouse](guides/connect-warehouse.md)) |
| A chart says a metric or field is unknown | The live version removed or renamed it. Roll back on **Changes**, or edit the chart |
| *Showing cached data*, or **Explain** says *behind the freshness target* | The warehouse watermark is older than `max_staleness_minutes`, or the warehouse is briefly unavailable. Check your loading jobs |
| Queries are slow | Add a rollup table, narrow the time range, or check warehouse load. Interactive queries stop after 15 seconds and continue in the background |
| Numbers differ between people | Expected when row-level rules apply: each person sees only their rows |

## Still stuck?

Run with `CHAOS_LATENCY_MS=0` and the default log level, reproduce the problem, and
include the `request_id` from the error message (also in the query audit log) when you
ask for help.
