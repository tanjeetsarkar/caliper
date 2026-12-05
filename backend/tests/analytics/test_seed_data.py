import pytest

from app.scripts import seed_local_data


def test_seed_dataset_has_required_row_counts_and_planted_events(warehouse) -> None:
    assert warehouse.row_counts() == {
        "fct_orders": 1_000_000,
        "fct_account_monthly_snapshots": 480_000,
        "rollup_cohort_additive": 3_840,
    }
    anomalies = warehouse.execute(
        "SELECT order_id, amount FROM fct_orders WHERE order_id IN (1001, 500001, 999999)",
        {},
    )
    assert {row["order_id"] for row in anomalies} == {1001, 500001, 999999}
    shock = warehouse.execute(
        """
        SELECT COUNT(DISTINCT DATEDIFF('month', origin_month, snapshot_month)) AS ages
        FROM fct_account_monthly_snapshots
        WHERE snapshot_month = TIMESTAMP '2025-06-01'
        """,
        {},
    )
    assert shock[0]["ages"] > 1


def test_seed_publishes_source_and_rollup_watermarks(warehouse) -> None:
    rows = warehouse.execute(
        """
        SELECT source_table, generation, published_at, rollup_table, rollup_generation
        FROM caliper_ingestion_watermarks
        ORDER BY source_table
        """,
        {},
    )
    by_source = {row["source_table"]: row for row in rows}
    assert set(by_source) == {"fct_orders", "fct_account_monthly_snapshots"}
    assert all(row["generation"] and row["published_at"] for row in rows)
    cohort = by_source["fct_account_monthly_snapshots"]
    assert cohort["rollup_table"] == "rollup_cohort_additive"
    assert cohort["rollup_generation"] == cohort["generation"]
    assert by_source["fct_orders"]["rollup_generation"] is None


def test_failed_reseed_keeps_published_generation(tmp_path, monkeypatch) -> None:
    path = tmp_path / "warehouse.duckdb"
    seed_local_data.seed(path)
    original_connect = seed_local_data.duckdb.connect
    with original_connect(str(path), read_only=True) as connection:
        before = connection.execute(
            "SELECT source_table, generation FROM caliper_ingestion_watermarks "
            "ORDER BY source_table"
        ).fetchall()

    class FailingConnection:
        def __init__(self, path: str) -> None:
            self.connection = original_connect(path)

        def execute(self, sql, *args):
            if "CREATE OR REPLACE TABLE rollup_cohort_additive" in sql:
                raise RuntimeError("rollup publication failed")
            return self.connection.execute(sql, *args)

        def close(self):
            self.connection.close()

    monkeypatch.setattr(seed_local_data.duckdb, "connect", FailingConnection)
    with pytest.raises(RuntimeError, match="rollup publication failed"):
        seed_local_data.seed(path)
    with original_connect(str(path), read_only=True) as connection:
        after = connection.execute(
            "SELECT source_table, generation FROM caliper_ingestion_watermarks "
            "ORDER BY source_table"
        ).fetchall()
        assert connection.execute("SELECT COUNT(*) FROM fct_orders").fetchone()[0] == 1_000_000
    assert after == before
