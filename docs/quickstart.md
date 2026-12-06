# Quickstart

Run Caliper with sample data on your own machine, then take a ten-minute tour.

## 1. Start it

You need [Docker](https://docs.docker.com/get-docker/) with Compose.

```bash
git clone <this repository> caliper
cd caliper
docker compose up --build        # or: make demo
```

The first start builds the image and creates a sample warehouse (about a minute). It is
ready when `http://localhost:8000/healthz` shows `"status":"ok"`.

Open **<http://localhost:8000>**.

What is running:

| Container | What it is |
| --- | --- |
| `caliper` | The web app and API on port 8000. In demo mode it also holds a sample DuckDB warehouse and a local Git repository with the metrics from [`semantic_models/`](../semantic_models). |
| `postgres` | Caliper's own database: charts, dashboards, drafts, approvals, audit log. |

## 2. Take the tour

The sign-in page offers demo people. Switch at any time from the user menu
(**Switch persona**).

1. **Vera Viewer**: open **Home** → *Business overview*. Change the **Region** filter,
   then **Copy share link**. Press **Explain** on a chart to see what the number means.
2. **Ana Analyst**: open **Explore**, choose *Orders* → *Revenue*, break down by
   *Channel*, choose a bar chart, **Save chart** and add it to *Business overview*.
   Open the dashboard, **Edit**, drag the new chart where you want it, **Done**.
3. Still as Ana: **Changes** → **Drafts** → **New metric draft**. Create
   *average_order_value* (average of *Revenue*), **Preview**, then **Submit**. Caliper
   commits it to the branch `caliper/drafts/average_order_value` in the demo Git
   repository.
4. **Sam Steward**: **Changes** → **Metric versions**. This is where merged commits
   appear, get approved if needed, and are made **Live**.
5. **Ada Admin**: **Admin** shows the setup checklist, Git status and data connections.
6. **Gil (Globex analyst)** belongs to a different organization: the same dashboards
   show only Globex's rows.

## 3. Make your first change through Git

The demo Git repository is inside the `caliper` container, at
`/data/semantic-demo.git`. To see the whole loop:

```bash
docker compose exec caliper sh -c '
  cd /tmp && git clone -q /data/semantic-demo.git m && cd m &&
  git config user.email you@example.com && git config user.name You &&
  sed -i "s/label: Revenue$/label: Net revenue/" semantic_models/models/orders.yaml &&
  git commit -qam "Rename revenue label" && git push -q origin main'
```

As Sam Steward: **Changes** → **Sync** → open the new version → **Make live**. Charts now
say *Net revenue*. **Roll back to this version** on the previous one undoes it.

## 4. Next steps

- Use your own data: [connect your warehouse](guides/connect-warehouse.md), then
  [connect your Git repository](guides/connect-git.md).
- Go live: [deploy to production](guides/deploy-production.md).
- Stop the demo with `docker compose down` (add `-v` to delete its data).
