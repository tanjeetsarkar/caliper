# Connect your warehouse

Caliper runs queries in your warehouse and never copies data out of it. Connecting
one takes two steps:

1. **Name the data source in Git**, in `project.yaml` of your metrics repository. This
   says *that* a warehouse exists and which kind it is. No passwords.
2. **Give Caliper the connection string** as an environment variable. This is the secret.

Supported today: **PostgreSQL** (and PostgreSQL-compatible warehouses that speak the
PostgreSQL protocol) and **DuckDB** files.

## 1. Declare the data source

```yaml
# project.yaml
version: "1.0"
timezone: UTC
data_sources:
  primary_warehouse:
    adapter: postgres
    description: Analytics warehouse (read-only replica)
    # Optional, see "Freshness" below.
    watermark_table: caliper_ingestion_watermarks
defaults:
  tier: operational
```

Each data set (model) then says which source it reads from with
`data_source: primary_warehouse`. You can declare several sources.

## 2. Provide the connection string

The variable name is `CALIPER_DS_` + the source name in capitals + `_URL`:

```bash
CALIPER_DS_PRIMARY_WAREHOUSE_URL=postgresql://caliper_readonly:secret@warehouse.internal:5432/analytics
```

For DuckDB use `duckdb:///absolute/path/to/file.duckdb`. A DuckDB source without a
variable falls back to `DUCKDB_PATH`, which is how the demo works.

## 3. Use a read-only account

Caliper only reads, so give it an account that can only read:

```sql
CREATE ROLE caliper_readonly LOGIN PASSWORD '…';
GRANT CONNECT ON DATABASE analytics TO caliper_readonly;
GRANT USAGE ON SCHEMA public TO caliper_readonly;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO caliper_readonly;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT ON TABLES TO caliper_readonly;
ALTER ROLE caliper_readonly SET statement_timeout = '30s';
```

Caliper also applies its own limits: interactive queries stop after 15 seconds, and
every query is compiled from metric definitions (users cannot send SQL).

## 4. Check it

As an admin, open **Admin** → **Data connections** → **Test connection**. The setup
checklist at the top turns green when every source is configured.

From the command line:

```bash
curl -s http://localhost:8000/healthz
```

## Freshness (optional, recommended)

If your loading jobs record when each table was last loaded, Caliper shows "data as of"
on every chart and can safely use pre-aggregated rollup tables. Create this table in
the warehouse and have your loader insert a row each time it publishes a table:

```sql
CREATE TABLE caliper_ingestion_watermarks (
    source_table      TEXT        NOT NULL,  -- e.g. 'fct_orders'
    generation        TEXT        NOT NULL,  -- unique per load, e.g. a run id
    published_at      TIMESTAMPTZ NOT NULL,  -- when the load finished (UTC)
    rollup_table      TEXT,                  -- optional rollup refreshed in the same load
    rollup_generation TEXT                   -- equals generation when the rollup is current
);
```

Write the data and the watermark row in the same transaction. Without this table,
everything still works; charts just don't show freshness, and rollups are not used.
