# Deploy to production

Caliper ships as **one container image** (web app + API) and needs **one PostgreSQL
database** for its own data (charts, dashboards, drafts, approvals, audit log). Metric
definitions live in your Git repository, and your data stays in your warehouse.

```
 people ──HTTPS──► reverse proxy ──► caliper container ──► PostgreSQL (Caliper's own data)
                                          │        └──────► your warehouse (read-only)
                                          └── git fetch/push ──► your metrics repository
 identity provider ◄── sign-in (OpenID Connect) ──┘
```

## Before you start

| You need | Guide |
| --- | --- |
| A metrics Git repository and a deploy key or token | [Connect Git](connect-git.md) |
| A read-only warehouse user and its connection URL | [Connect a warehouse](connect-warehouse.md) |
| An OpenID Connect application (issuer, client id, audience) | [Set up sign-in](sign-in.md) |
| A host with Docker (2 vCPU / 4 GB RAM is plenty to start) and a DNS name | — |

## 1. Build or pull the image

```bash
git clone <this repository> caliper && cd caliper
docker build -t caliper:latest .
# optionally push it to your registry and set CALIPER_IMAGE=registry.example.com/caliper:1.0
```

## 2. Configure

```bash
cp deploy/.env.production.example deploy/.env
chmod 600 deploy/.env
$EDITOR deploy/.env
```

Fill in at least `POSTGRES_PASSWORD` (and the same password in `METADATA_DB_URL`),
`PUBLIC_URL`, the `CALIPER_DS_..._URL` for each data source, `SEMANTIC_REPO_URL` with its
credentials, `OIDC_ISSUER`, `OIDC_CLIENT_ID` and `OIDC_AUDIENCE`. Caliper refuses to start
in production without sign-in and Git configured, and says which setting is missing.
Every setting is described in the [configuration reference](../reference/configuration.md).

For an SSH Git remote, place the private deploy key at `deploy/git_deploy_key`
(`chmod 600`); the compose file mounts it read-only.

## 3. Start

```bash
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env up -d
docker compose -f deploy/docker-compose.prod.yml logs -f caliper
```

On every start the container applies database migrations, then serves on
`127.0.0.1:8000`. `GET /healthz` returns `{"status": "ok"}` when it is ready.

## 4. Put HTTPS in front

Caliper expects a TLS-terminating reverse proxy. With [Caddy](https://caddyserver.com):

```
caliper.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

With nginx, forward the usual headers:

```nginx
location / {
    proxy_pass http://127.0.0.1:8000;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_read_timeout 120s;
}
```

## 5. Finish setup in the app

Sign in as someone with the `admin` role and open **Admin**. The **Setup checklist**
walks through the remaining steps (warehouse, Git repository, single sign-on, first
metrics, first published dashboard), each with a status and a link to the right guide.
Then:

1. **Admin** → **Data connections** → **Test connection** for each data source.
2. **Changes** → **Sync**, then a steward presses **Make live** on the newest version.
3. Build the first dashboard ([guide](build-dashboards.md)) and **Publish** it.

## Using a managed PostgreSQL

Delete the `postgres` service from the compose file (and its `depends_on`) and point
`METADATA_DB_URL` at your database, e.g.
`postgresql+asyncpg://caliper:...@db.example.com:5432/caliper_meta?ssl=require`.
The user needs to create tables in its database (migrations run at start-up).

## Kubernetes and other platforms

The image is self-contained: run it with the same environment variables, a volume (or
`emptyDir`) at `/data` for the Git cache, port 8000, and `/healthz` for readiness and
liveness probes. Store secrets in your platform's secret manager.

## Backups

- **PostgreSQL** holds everything people create in Caliper. Back it up like any other
  database (`pg_dump`, managed snapshots).
- **Metric definitions** are in Git, so they are already versioned and backed up.
- **`/data`** is a cache and can be deleted; Caliper fetches again from Git.

## Upgrading

```bash
git pull && docker build -t caliper:latest .
docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env up -d
```

Migrations run automatically. Take a database backup first. Read the release notes for
any setting changes.

## Scaling and limits

- One container handles a team comfortably: query results are cached, and identical
  queries running at the same time are shared.
- You can run several replicas behind a load balancer. They share PostgreSQL, so they
  all serve the same live metric version within a few seconds of **Make live** (each
  fetches the commit from Git if it doesn't have it yet). The result cache and query
  sharing are **per container**, so more replicas mean more warehouse queries.
- Warehouse load is controlled by your warehouse user; give Caliper a read-only user
  with sensible resource limits.

## Security checklist

- [ ] `ENV=production` (the compose file sets it); demo sign-in is then disabled.
- [ ] HTTPS only; `PUBLIC_URL` uses `https://`.
- [ ] Warehouse users are read-only and limited to the schemas in your models.
- [ ] The Git deploy key or token can only reach the metrics repository. It needs write
      access only if analysts submit drafts from the app.
- [ ] Protect the main branch on your Git host so merges need review.
- [ ] `deploy/.env` and the deploy key are not committed and are readable only by the
      operator.
- [ ] SSH host keys are trusted on first connection (`accept-new`). Use HTTPS with a token
      if your policy requires pinned host keys.
