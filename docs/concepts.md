# Concepts

Caliper uses a small set of words. Each one appears in the app exactly as written here.

| Word | What it means | Example |
| --- | --- | --- |
| **Metric** | A number the business agrees on, with one definition. | *Revenue* = sum of order amounts |
| **Data set** | A table in your warehouse described for Caliper: its metrics, the fields you can group or filter by, and who can see which rows. (In YAML this is a `model`.) | *Orders* |
| **Field** | Something you can group or filter by. (In YAML: a `dimension`.) | *Region*, *Order date* |
| **Chart** | A saved question (metrics, grouped by fields, with filters) plus how to draw it. | *Revenue by month*, as a line chart |
| **Dashboard** | A page of charts, text and headers arranged on a grid, with filters at the top that apply to the charts. | *Business overview* |
| **Draft** | A proposed new metric that is not official yet. An analyst can preview it on real data, then send it to Git. | *Average order value (draft)* |
| **Version** | One commit in the metrics Git repository. Every version is a complete set of definitions. | `9b30884b Add churn rate` |
| **Live version** | The one version everybody's charts use right now. A steward chooses it. | |
| **Regulated data set** | A data set marked `tier: regulated`. A change to it needs a second steward's approval before it can go live. | |
| **Glossary** | Plain-language explanations of business terms for stakeholders, analysts and developers. | *Cohort age* |

## Roles

Every person has one role. Each role can do everything the role before it can.

| Role | Can… |
| --- | --- |
| **Viewer** | Open published dashboards and charts, filter them, explore metric definitions and the glossary. |
| **Analyst** | Also build charts and dashboards, add notes, download CSV files, and create metric drafts. |
| **Steward** | Also approve changes to regulated data sets and make a version live (or roll back). |
| **Admin** | Also open the Admin page: data connections, Git status, sign-in and setup checks. |

Roles come from your sign-in provider (see [sign-in](guides/sign-in.md)).

## How a metric gets from an idea to a dashboard

```text
 Analyst                Git host (yours)              Steward                 Everyone
 ───────                ─────────────────             ───────                 ────────
 New metric draft  ──►  branch caliper/drafts/…  ──►  Changes page:      ──►  Charts and
 Preview on real data   review & merge as usual       check the diff,         dashboards use
 "Submit"               (pull/merge request, CI)      approve if regulated,   the new metric
                                                      "Make live"
```

1. Merging into the main branch does **not** change what people see. It only makes a new
   version *available*.
2. A steward makes it **live** with one click. Rolling back is the same action on an
   older version.
3. Metric experts can skip the draft step and edit the YAML directly in Git: Caliper
   only cares about what is on the main branch.

## Tenants

A *tenant* is one organization whose data is kept separate from the others, for example
one customer in a multi-customer deployment. Every person belongs to exactly one tenant,
and every query is limited to that tenant's rows. A single-company deployment simply has
one tenant.
