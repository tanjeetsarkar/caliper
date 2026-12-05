from pathlib import Path
from uuid import uuid4

import duckdb

from app.config import get_settings


def _count_rows(connection: duckdb.DuckDBPyConnection, table: str) -> int:
    row = connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
    if row is None:
        raise RuntimeError(f"count query returned no result for {table}")
    return int(row[0])


def seed(database_path: str | Path) -> dict[str, int]:
    path = Path(database_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = duckdb.connect(str(path))
    transaction_started = False
    try:
        connection.execute("BEGIN TRANSACTION")
        transaction_started = True
        connection.execute(
            """
            CREATE OR REPLACE TABLE fct_orders AS
            SELECT
                order_id,
                CASE WHEN order_id % 2 = 0 THEN 'acme_corp' ELSE 'globex_inc' END AS tenant_id,
                DATE '2024-01-01' + CAST((order_id * 17) % 900 AS INTEGER) AS order_date,
                CASE (order_id % 4)
                    WHEN 0 THEN 'north' WHEN 1 THEN 'south'
                    WHEN 2 THEN 'east' ELSE 'west'
                END AS region,
                'BRANCH_' || CAST(401 + (order_id % 8) AS VARCHAR) AS org_unit_id,
                CASE WHEN order_id % 3 = 0 THEN 'online' ELSE 'store' END AS channel,
                CASE order_id
                    WHEN 1001 THEN 500000.00
                    WHEN 500001 THEN -10000.00
                    WHEN 999999 THEN 0.01
                    ELSE ROUND(20 + ((order_id * 37) % 100000) / 100.0, 2)
                END AS amount,
                'customer' || CAST(order_id % 25000 AS VARCHAR) ||
                    '@example.test' AS customer_email,
                'ACCT-' || LPAD(CAST(order_id % 100000 AS VARCHAR), 6, '0') AS account_number
            FROM range(1, 1000001) AS ids(order_id)
            """
        )
        connection.execute(
            """
            CREATE OR REPLACE TABLE fct_account_monthly_snapshots AS
            WITH cohorts AS (
                SELECT
                    cohort_index,
                    CASE
                        WHEN cohort_index = 23 THEN 48
                        WHEN cohort_index < 9 THEN 1042
                        ELSE 1041
                    END AS account_count,
                    DATE '2024-01-01' + cohort_index * INTERVAL '1 month' AS origin_month
                FROM range(0, 24) AS c(cohort_index)
            )
            SELECT
                cohort_index * 2000000 + account_id * 20 + age AS account_snapshot_id,
                CASE WHEN cohort_index % 2 = 0 THEN 'acme_corp' ELSE 'globex_inc' END AS tenant_id,
                cohort_index,
                origin_month,
                origin_month + age * INTERVAL '1 month' AS snapshot_month,
                CAST(origin_month + age * INTERVAL '1 month' AS DATE) AS loaded_at,
                'BRANCH_' || CAST(
                    401 + ((cohort_index + account_id) % 8) AS VARCHAR
                ) AS org_unit_id,
                CASE WHEN cohort_index % 2 = 0
                    THEN '12_months' ELSE '36_months'
                END AS contract_term_bucket,
                CASE WHEN account_id % 2 = 0 THEN 'enterprise' ELSE 'SMB' END AS segment,
                1000 + (account_id % 5000) AS originated_value,
                CASE WHEN age = 0 THEN 1 ELSE 0 END AS originated_account_count,
                ROUND(
                    (1000 + (account_id % 5000)) * GREATEST(0.0, 1.0 - age * 0.02),
                    2
                ) AS current_balance_usd,
                ROUND(
                    (1000 + (account_id % 5000)) *
                    LEAST(
                        0.35,
                        age * 0.006 + CASE
                            WHEN origin_month + age * INTERVAL '1 month'
                                = TIMESTAMP '2025-06-01' THEN 0.03
                            ELSE 0
                        END
                    ),
                    2
                ) AS impaired_or_churned_value,
                'customer' || CAST(cohort_index * 2000 + account_id AS VARCHAR)
                    || '@example.test' AS customer_email,
                'ACCT-' || LPAD(CAST(cohort_index * 2000 + account_id AS VARCHAR), 8, '0')
                    AS account_number
            FROM cohorts
            CROSS JOIN range(0, 20) AS ages(age)
            CROSS JOIN LATERAL range(1, cohorts.account_count + 1) AS accounts(account_id)
            """
        )
        connection.execute(
            """
            CREATE OR REPLACE TABLE rollup_cohort_additive AS
            SELECT
                tenant_id, origin_month, snapshot_month, org_unit_id,
                contract_term_bucket, segment,
                SUM(current_balance_usd) AS current_balance_usd,
                SUM(originated_value) AS originated_value,
                SUM(originated_account_count) AS originated_account_count,
                SUM(impaired_or_churned_value) AS impaired_or_churned_value
            FROM fct_account_monthly_snapshots
            GROUP BY ALL
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS caliper_ingestion_watermarks (
                source_table VARCHAR PRIMARY KEY,
                generation VARCHAR NOT NULL,
                published_at TIMESTAMPTZ NOT NULL,
                rollup_table VARCHAR,
                rollup_generation VARCHAR
            )
            """
        )
        orders_generation = str(uuid4())
        cohort_generation = str(uuid4())
        connection.execute(
            """
            INSERT INTO caliper_ingestion_watermarks
                (source_table, generation, published_at, rollup_table, rollup_generation)
            VALUES
                ('fct_orders', $orders_generation, CURRENT_TIMESTAMP, NULL, NULL),
                ('fct_account_monthly_snapshots', $cohort_generation, CURRENT_TIMESTAMP,
                 'rollup_cohort_additive', $cohort_generation)
            ON CONFLICT (source_table) DO UPDATE SET
                generation = EXCLUDED.generation,
                published_at = EXCLUDED.published_at,
                rollup_table = EXCLUDED.rollup_table,
                rollup_generation = EXCLUDED.rollup_generation
            """,
            {
                "orders_generation": orders_generation,
                "cohort_generation": cohort_generation,
            },
        )
        counts = {
            "fct_orders": _count_rows(connection, "fct_orders"),
            "fct_account_monthly_snapshots": _count_rows(
                connection, "fct_account_monthly_snapshots"
            ),
            "rollup_cohort_additive": _count_rows(connection, "rollup_cohort_additive"),
        }
        connection.execute("COMMIT")
        transaction_started = False
        return counts
    finally:
        try:
            if transaction_started:
                connection.execute("ROLLBACK")
        finally:
            connection.close()


if __name__ == "__main__":
    counts = seed(get_settings().duckdb_path)
    print("Seeded local DuckDB:", counts)
