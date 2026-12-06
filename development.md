# Developer guide

For people changing Caliper itself. To *use* or *deploy* it, start with the
[README](README.md).

## Set up

You need Docker, GNU Make, Python 3.12+ and Node.js 22+.

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -e './backend[dev]'
(cd frontend && npm ci)
cp -n .env.example backend/.env      # optional; defaults work for local development
```

Run each part with hot reload, in three terminals:

```bash
make dev-db         # PostgreSQL on 127.0.0.1:5432
make dev-backend    # migrations, demo warehouse, API on :8000
make dev-frontend   # web app on http://localhost:5173 (proxies /api to :8000)
```

With `SEMANTIC_REPO_URL` empty, the backend creates a local demo Git repository from
[semantic_models](semantic_models) at `data/semantic-demo.git` on first start. To try a
metric change, use it like any remote: `git clone data/semantic-demo.git /tmp/metrics`,
edit, commit, `git push`, then **Changes** → **Sync** → **Make live** in the app.

## Project map

| Area | Location |
| --- | --- |
| HTTP API and MCP server | [backend/app/api](backend/app/api) |
| Sign-in and roles | [backend/app/gateway](backend/app/gateway) |
| Metric YAML, compiler, security rules | [backend/app/semantic](backend/app/semantic) |
| Git access (plain `git` subprocesses) | [backend/app/gitrepo](backend/app/gitrepo) |
| Query execution, cache, jobs | [backend/app/router](backend/app/router) |
| Warehouse adapters | [backend/app/adapters](backend/app/adapters) |
| Database migrations | [backend/alembic/versions](backend/alembic/versions) |
| Web app pages | [frontend/src/pages](frontend/src/pages) |
| Dashboard grid, filters, editing | [frontend/src/dashboard](frontend/src/dashboard) |
| Chart types (one plugin each) | [frontend/src/viz/plugins](frontend/src/viz/plugins) |
| Packaging | [Dockerfile](Dockerfile), [deploy](deploy) |

Module boundaries are enforced by `lint-imports` (see `backend/pyproject.toml`).

## Common changes

- **API change**: update the route and its Pydantic models, then, with the backend
  running, `make types` to regenerate `frontend/src/api/generated.ts`. Review the diff.
- **Database change**: add an Alembic migration in `backend/alembic/versions` and a test
  in `backend/tests/integration/test_migrations.py`.
- **New chart type**: add a plugin in `frontend/src/viz/plugins`, register it in
  `frontend/src/viz/registry.ts`, and add the type to `VizType` in
  `backend/app/api/v1/charts.py`.
- **New warehouse**: implement the adapter interface in `backend/app/adapters` and add it
  to the registry.
- **UI**: follow the [UX guidelines](docs/ux-guidelines.md): plain words, one dialog
  pattern, keyboard access for everything.

## Tests

```bash
make test             # backend unit tests; integration tests skip without a database
make test-frontend    # web app unit and accessibility tests
make check            # ruff, mypy, import-linter, ESLint, TypeScript build
```

Integration tests need a **disposable** PostgreSQL database whose user may create and
drop schemas:

```bash
export CALIPER_TEST_DATABASE_URL=postgresql+asyncpg://test:test@localhost:55432/caliper_test
make test-integration
```

Browser tests run against a running Caliper (for example `make demo`):

```bash
(cd frontend && npx playwright install chromium)
CALIPER_E2E_BASE_URL=http://127.0.0.1:8000 make test-e2e
```

Skipped integration tests are not a pass. Vite's chunk-size warning is expected.

## Safety

- `make seed` replaces the demo warehouse tables; only use it on a disposable warehouse.
- Demo sign-in only works with `ENV=local`. Never expose a local-mode instance.
- Don't commit `.env` files, deploy keys or tokens.
