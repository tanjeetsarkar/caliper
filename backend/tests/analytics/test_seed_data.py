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
