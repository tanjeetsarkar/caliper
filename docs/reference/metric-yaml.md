# Metric YAML reference

A metrics repository holds one folder (the *semantic root*, `SEMANTIC_ROOT`, default
`semantic_models/`) with this layout:

```
semantic_models/
├── project.yaml        # data sources and defaults
├── glossary.yaml       # business terms (required)
└── models/
    ├── orders.yaml     # one data set per file
    └── ...
```

Check any change with [`caliper validate`](cli.md). The same checks run before a version
can go live.

## project.yaml

```yaml
version: "1.0"
timezone: UTC
data_sources:
  primary_warehouse:            # name used by models' data_source
    adapter: postgres           # postgres | duckdb
    watermark_table: caliper_ingestion_watermarks   # optional, see "Freshness"
defaults:
  tier: operational
```

Connection strings are **never** stored in Git. Each data source reads
`CALIPER_DS_<NAME>_URL` (name upper-cased, non-alphanumerics → `_`). See
[Connect a warehouse](../guides/connect-warehouse.md).

## models/*.yaml

Each file holds `version` and one `model`.

### Model keys

| Key | Required | Description |
| --- | --- | --- |
| `name` | yes | Unique id, used in SQL snippets (`orders.amount`), URLs and the API |
| `label` | | Name shown to people |
| `description` | | Shown in **Metrics** |
| `owner` | yes | Team or person responsible |
| `grain` | yes | What one row means, e.g. `one_row_per_order` |
| `sql_table` | yes | Warehouse table: `table` or `schema.table` (identifiers only) |
| `data_source` | | A name from `project.yaml` (needed when there are several) |
| `tier` | | `operational` (default) or `regulated`; regulated changes need a second steward's approval |
| `primary_key` | | Column used for counts and documentation |
| `default_time_dimension` | | Time field used for time filters by default |
| `as_of_column` | | Snapshot date column (cohort models) |
| `freshness` | | `timestamp_column`, `max_staleness_minutes` (default 1440) |
| `security` | yes | See below |
| `dimensions` | | Fields to break down and filter by |
| `metrics` | | Numbers people can chart |
| `cohorts` | | `origin_dimension`, `age_unit` (`month`), `age_label`: enables cohort matrices |
| `rollup_table`, `rollup_dimensions`, `rollup_grouping_columns`, `rollup_additive_columns`, `rollup_metrics` | | Optional pre-aggregated table used when it is fresh and can answer the query |

### security

| Key | Required | Description |
| --- | --- | --- |
| `require_tenant_isolation` | yes | `true`: every query is limited to the person's tenant |
| `tenant_column` | when isolation is on | Column holding the tenant id |
| `rls_policies` | | List of `{name, applies_to_roles, sql_predicate}`. `applies_to_roles: ["*"]` means everyone |
| `masked_columns` | | Columns never returned or filtered on (unless the person may unmask PII) |
| `mandatory_grain_guards` | | List of `{dimension, warning}`: warns when a breakdown mixes groups that should not be mixed |

Predicates can use `:ctx_tenant_id` and `:ctx_allowed_org_units` (from the sign-in
token, see [Set up sign-in](../guides/sign-in.md)).

### Dimensions

| Key | Required | Description |
| --- | --- | --- |
| `name` | yes | Unique within the model |
| `sql` | yes | Column or expression, e.g. `orders.region` |
| `type` | | `string`, `number`, `boolean` or `time` |
| `granularity` | | Default for time fields: `day`, `week`, `month`, `quarter`, `year` |
| `label`, `description` | | Shown to people |

### Metrics

| Key | Required | Description |
| --- | --- | --- |
| `name` | yes | Unique within the model. Don't rename once used; change `label` instead |
| `type` | yes | `sum`, `count`, `count_distinct`, `avg`, `derived`, `locked_ratio` |
| `sql` | yes, except `locked_ratio` | Column or expression to aggregate; for `derived`, a complete aggregate expression such as `SUM(orders.amount) / NULLIF(COUNT(orders.order_id), 0)` |
| `label`, `description` | | Shown to people |
| `direction` | | `higher_is_better` or `lower_is_better` (colours changes green/red) |
| `terminology.stakeholder` | | Plain-language definition shown by **Explain** |
| `terminology.analyst` | | Technical definition |
| `terminology.glossary_refs` | | Glossary term ids (must exist) |
| `min_sample_size_threshold` | | Warn when fewer underlying rows than this |

`locked_ratio` (rates over a fixed starting group) also needs `numerator_sql`,
`denominator_sql`, `denominator_count_sql` and `denominator_scope`
(`origin_cohort_base` or `active_period_base`).

## glossary.yaml

```yaml
version: "1.0"
terms:
  - id: revenue                    # referenced by terminology.glossary_refs
    label: Revenue
    synonyms: ["Order Revenue"]
    owner: Finance
    audiences:                     # all three are required
      stakeholder: "Total value of orders in the period."
      analyst: "Sum of order amounts at order grain."
      developer: "SUM(orders.amount) after security filters."
```

An empty glossary is fine: `terms: []`.
