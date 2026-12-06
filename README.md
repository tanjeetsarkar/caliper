# Caliper

**Caliper gives everyone in a company the same answer to "what is our revenue?"**

Metrics such as *Revenue* or *Churn rate* are defined once, in plain YAML files kept in a
Git repository. Caliper turns those definitions into safe SQL for your warehouse, and
people build charts and dashboards from them without writing SQL. Changing a definition
is an ordinary Git change, so it can be reviewed, tracked and rolled back.

```text
 Git repository                Caliper                          Your warehouse
 (metric definitions)  ──►  metrics → charts → dashboards  ──►  (PostgreSQL, DuckDB)
                            with sign-in, row-level security
                            and one "live" version at a time
```

## Try it in two minutes

You need Docker.

```bash
git clone <this repository> caliper && cd caliper
docker compose up --build
```

Open <http://localhost:8000> and choose a demo person (Viewer, Analyst, Steward or Admin).
The demo includes sample data, sample metrics and a ready-made dashboard. Read the
[quickstart](docs/quickstart.md) for a short guided tour.

## Who does what

| You are… | You use Caliper to… | Start here |
| --- | --- | --- |
| **Viewer** (stakeholder, manager) | Open dashboards, filter them, look up what a number means | [Viewer workflow](docs/workflows.md#viewer) |
| **Analyst** | Build charts and dashboards; propose new metrics | [Analyst workflow](docs/workflows.md#analyst) |
| **Steward** (metric owner) | Review metric changes and choose which version is live | [Steward workflow](docs/workflows.md#steward) |
| **Admin** (platform team) | Connect the warehouse, Git and sign-in; deploy and run Caliper | [Admin workflow](docs/workflows.md#admin) |
| **Architect / evaluator** | Understand how it fits together and what it guarantees | [Architecture](docs/architecture.md) |

## Documentation

1. [Concepts](docs/concepts.md): the handful of words Caliper uses, in plain language.
2. [Quickstart](docs/quickstart.md): run the demo and take the tour.
3. [Workflows by role](docs/workflows.md).
4. Set up your own data, end to end:
   1. [Connect your warehouse](docs/guides/connect-warehouse.md)
   2. [Connect your Git repository](docs/guides/connect-git.md)
   3. [Define metrics](docs/guides/define-metrics.md)
   4. [Set up sign-in](docs/guides/sign-in.md)
   5. [Build dashboards](docs/guides/build-dashboards.md)
   6. [Deploy to production](docs/guides/deploy-production.md)
5. Reference: [configuration](docs/reference/configuration.md),
   [metric YAML](docs/reference/metric-yaml.md), [API and AI tools](docs/reference/api.md),
   [command line](docs/reference/cli.md).
6. [Architecture](docs/architecture.md) and [troubleshooting](docs/troubleshooting.md).
7. [Developer guide](development.md) and [UX guidelines](docs/ux-guidelines.md).

## What Caliper deliberately does not do

- **It does not depend on a particular Git host.** Caliper uses plain Git (SSH or HTTPS),
  so GitHub, GitLab, Bitbucket, Gitea, Azure Repos or a bare repository on a server all
  work. Pull requests, required reviews and CI checks stay in your Git host, configured
  the way your team already works.
- **It does not copy your data.** Queries run in your warehouse; Caliper stores only
  dashboards, charts, drafts, approvals and an audit log in its own small PostgreSQL
  database.
- **It does not accept free-form SQL from users.** Every question is expressed as
  metrics, groupings and filters, and compiled with your security rules applied.
