# Workflows by role

Each section is a complete list of what that role does day to day. The words in
**bold** are the exact buttons and page names in the app. New to the vocabulary? Read
[concepts](concepts.md) first.

## Viewer

*Stakeholders, managers, anyone who reads numbers.*

| I want to… | Do this |
| --- | --- |
| Find a dashboard | **Home** lists published dashboards; **Dashboards** lists all of them. |
| Narrow it down | Use the filters at the top of the dashboard (date range, region, …). Your choice is kept in the page address. |
| Share exactly what I see | **Copy share link**. The link includes the filters and tab. |
| Understand a number | Press **Explain** on the chart to see the definition in plain words, the data set, the live version, and when the data was last loaded. |
| Look up a term | **Metrics** → **Glossary**. |
| See the numbers as a table | **View as table** on any chart (also useful with a screen reader or for copying). |

You only ever see your own organization's data, and only the rows your sign-in allows.

## Analyst

*Builds charts and dashboards; proposes metrics.* Includes everything a viewer can do.

**Build a chart**: **Explore** (or **Charts** → **New chart**).

1. Choose a **Data set**, then one or more **Metrics**.
2. Optionally **Break down by** a field and add filters.
3. Pick a **Chart type**. Caliper suggests one; the preview updates as you go.
4. **Save chart**. In the same dialog you can **Add to dashboard** directly.

**Build a dashboard**: **Dashboards** → **New dashboard**, then **Edit**.

1. **Add item** → **Add chart** (saved charts), **Add text**, **Add header** or **Add tab**.
2. Drag to move and drag corners to resize; the grid is 12 columns wide. With a
   keyboard, focus an item and use the arrow keys (Shift + arrows to resize).
3. Add **Filters**: a date range or a field. By default a filter applies to every chart
   that has that field; **Applies to** limits it to some charts.
4. **Done**, then **Publish** from the **⋯** menu. Until then only you can see it.

More: **Duplicate** a dashboard to start from a copy; **Export YAML** / **Import YAML**
to move a dashboard between environments or keep it in Git. **Download CSV** on any
chart. See the [dashboard guide](guides/build-dashboards.md) for details.

**Propose a metric**: **Changes** → **Drafts** → **New metric draft**.

1. Build it from existing metrics: a sum, an average, or a ratio of two metrics. Write
   one sentence for stakeholders and one for analysts.
2. **Preview** shows it on real data, privately.
3. **Submit** creates a Git commit on the branch `caliper/drafts/<name>` and pushes it.
   Open a pull/merge request in your Git host as usual. If Caliper cannot push, use
   **Download patch** and apply it yourself (`git am <file>.patch`).

Metrics that need new SQL (a new column or table) are written in YAML directly; see
[define metrics](guides/define-metrics.md).

## Steward

*Owns metric definitions; decides what is live.* Includes everything an analyst can do.

All of this happens on **Changes** → **Metric versions**.

1. **Sync** fetches the latest commits from Git. (Admins can make this automatic.)
2. Each version shows its state: **Live**, **Available** (newer and valid), **Previous**
   (older), or **Invalid** (with the error to fix in Git).
3. Open a version to see what changed: metrics added, changed and removed, and the
   file diff.
4. If it changes a **regulated** data set, it shows **Needs approval**. A steward who is
   not the author presses **Approve**. Caliper recognizes authors by Git author name,
   email and the `Caliper-Subject` line it writes on draft commits.
5. **Make live**. Everyone's charts use the new definitions on their next query.
6. Something wrong? Open the previous version and **Roll back to this version**. Rules
   about approvals apply the same way.

## Admin

*Platform team.* Includes everything a steward can do.

The **Admin** page has three sections:

- **Setup checklist** shows whether the warehouse, Git, sign-in, metrics and dashboards
  are set up, with a "How to fix" link to the right guide for anything missing.
- **Metric repository (Git)**: remote, branch, live version, last sync.
- **Data connections**: every data source in `project.yaml`, the environment variable
  that holds its connection string, and **Test connection**.

Setting Caliper up is done with configuration rather than in the app, so it can be
repeated and reviewed:

1. [Connect your warehouse](guides/connect-warehouse.md)
2. [Connect your Git repository](guides/connect-git.md)
3. [Set up sign-in](guides/sign-in.md)
4. [Deploy to production](guides/deploy-production.md)

## Architects and evaluators

Read [architecture](architecture.md) for components, data flow, security boundaries and
scaling limits, and [configuration](reference/configuration.md) for every setting.
