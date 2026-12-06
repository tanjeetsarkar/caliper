# Define metrics

Metrics are YAML files in your [metrics Git repository](connect-git.md). This guide
builds one data set step by step. Every field is listed in the
[metric YAML reference](../reference/metric-yaml.md).

## 1. Describe a table as a data set

One file per table, in `models/`:

```yaml
# models/orders.yaml
version: "1.1"
model:
  name: orders                      # used in URLs and the API; lowercase_with_underscores
  label: Orders                     # shown to people
  description: One row per customer order.
  owner: Sales Operations           # who to ask about it
  tier: operational                 # or "regulated": changes then need a second steward
  data_source: primary_warehouse    # from project.yaml
  sql_table: analytics.fct_orders   # schema.table in the warehouse
  grain: one_row_per_order
  primary_key: order_id
  default_time_dimension: order_date

  security:
    require_tenant_isolation: true  # set false for a single-organization deployment
    tenant_column: tenant_id
    rls_policies:
      - name: tenant_boundary
        applies_to_roles: ["*"]
        sql_predicate: "orders.tenant_id = :ctx_tenant_id"
    masked_columns: [customer_email]

  dimensions:                       # "fields" in the app
    - name: order_date
      type: time
      sql: orders.order_date
      granularity: month
    - name: region
      type: string
      sql: orders.region

  metrics:
    - name: revenue
      label: Revenue
      type: sum
      sql: orders.amount
      direction: higher_is_better
      terminology:
        stakeholder: "Total value of orders in the selected period."
        analyst: "Sum of order amounts at order grain."
```

In SQL snippets, refer to the table by the model `name` (`orders.amount`), not the
warehouse table name.

## 2. Pick the right metric type

| `type` | Use it for | Needs |
| --- | --- | --- |
| `sum` | Totals: revenue, units | `sql` (a column or expression) |
| `count` | Counting rows | `sql` (usually the primary key) |
| `count_distinct` | Unique customers, accounts | `sql` |
| `avg` | Averages at row grain | `sql` |
| `derived` | Any formula, e.g. average order value | `sql` with its own aggregates: `1.0 * SUM(orders.amount) / NULLIF(COUNT(orders.order_id), 0)` |
| `locked_ratio` | Rates over a fixed starting group (cohort churn, delinquency) | `numerator_sql`, `denominator_sql`, `denominator_count_sql`, `denominator_scope` |

Analysts can create `sum`, `avg` and ratio metrics from existing ones without YAML,
using **Changes** → **New metric draft**.

## 3. Explain it in plain words

`terminology.stakeholder` is the sentence people see when they press **Explain**. Keep
it free of jargon. Add longer definitions and synonyms to `glossary.yaml` and link them
with `terminology.glossary_refs: [revenue]`.

## 4. Keep people to their own rows

- **Tenant isolation**: with `require_tenant_isolation: true`, every query is limited to
  the signed-in person's tenant. Caliper refuses to run a model where this cannot be
  enforced.
- **Row-level rules**: `rls_policies` add SQL conditions for certain roles. Values from
  the sign-in token are available as `:ctx_tenant_id` and `:ctx_allowed_org_units`.
- **Masked columns**: listed columns are never returned or used as filters, except by
  people allowed to unmask them.

## 5. Check it before you commit

```bash
docker run --rm -v "$PWD:/repo" caliper:latest python -m app.cli validate /repo/semantic_models
# or, from a Caliper checkout:
make validate
```

Commit, push, open a pull/merge request as usual. Once it is merged, a steward makes it
live on **Changes** → **Sync** → **Make live**.

## Tips

- Changing a metric's `name` breaks saved charts that use it; change the `label` instead.
- Removing a metric that charts use makes those charts show an error after the version
  goes live; the **Changes** diff lists *Metrics removed* so stewards can check first.
- Comments in YAML are kept when you edit files in Git. Drafts submitted from the app
  rewrite the model file, so comments in that file may be lost; keep important notes in
  `description` fields.
