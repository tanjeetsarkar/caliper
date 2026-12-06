# Command line and CI

## Validate metric definitions

```bash
python -m app.cli validate [FOLDER]     # default FOLDER: semantic_models
```

It runs the same checks Caliper runs before a version can go live and prints
`ok: 2 model(s), 4 metric(s) are valid`, or `invalid: <reason>` with exit code 1. It needs
no database, warehouse or network.

Run it from the Caliper image, so nothing needs installing:

```bash
docker run --rm -v "$PWD:/repo:ro" caliper:latest python -m app.cli validate /repo/semantic_models
```

or from a Caliper checkout with `make validate`.

### Check every change in your metrics repository's CI

Use whichever CI your Git host provides; Caliper doesn't depend on any of them.

**GitHub Actions** (`.github/workflows/caliper.yml`):

```yaml
on: [pull_request]
jobs:
  validate:
    runs-on: ubuntu-latest
    container: registry.example.com/caliper:latest
    steps:
      - uses: actions/checkout@v4
      - run: cd /opt/caliper/backend && python -m app.cli validate "$GITHUB_WORKSPACE/semantic_models"
```

**GitLab CI** (`.gitlab-ci.yml`):

```yaml
validate-metrics:
  image: registry.example.com/caliper:latest
  script:
    - cd /opt/caliper/backend && python -m app.cli validate "$CI_PROJECT_DIR/semantic_models"
```

**Anything else** (Jenkins, Bitbucket, a pre-push hook):

```bash
docker run --rm -v "$PWD:/repo:ro" registry.example.com/caliper:latest \
  python -m app.cli validate /repo/semantic_models
```

The image's working directory is `/opt/caliper/backend`; CI systems that override it need
the `cd` shown above. Use the same image version as your Caliper server so the checks match.

## Make targets (Caliper checkout)

| Command | What it does |
| --- | --- |
| `make demo` | Build and start the demo (Caliper + PostgreSQL) on http://localhost:8000 |
| `make down` / `make logs` | Stop the demo / follow its logs |
| `make dev-db`, `make dev-backend`, `make dev-frontend` | Run each part locally with hot reload |
| `make seed` | Recreate the demo DuckDB warehouse |
| `make validate` | Validate `semantic_models/` |
| `make types` | Regenerate the frontend's API types from the backend |
| `make test`, `make test-integration`, `make test-frontend`, `make test-e2e` | Test suites (`test-e2e` needs `CALIPER_E2E_BASE_URL`) |
| `make check` | Lint, type-check and build everything |
