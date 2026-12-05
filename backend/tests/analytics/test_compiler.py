from copy import deepcopy
from datetime import date
from time import perf_counter

import pytest

from app.core.contracts import QueryFilter, QueryIntent, SecurityContext
from app.router.rollup_matcher import route_to_rollup
from app.semantic.compiler import SemanticCompiler


def test_locked_ratio_denominator_is_stable_under_snapshot_filter(
    semantic_loader, warehouse
) -> None:
    model = semantic_loader.get_model("cohort_performance")
    context = SecurityContext(subject="u1", tenant_id="acme_corp")
    compiler = SemanticCompiler()
    intent = QueryIntent(
        model="cohort_performance",
        metrics=["cohort_loss_or_churn_rate"],
        dimensions=[{"name": "origin_month"}, {"name": "__cohort_age__"}],
        as_of_date=date(2025, 11, 30),
    )
    selected_snapshot = intent.model_copy(
        update={
            "filters": [
                QueryFilter(
                    dimension="snapshot_month",
                    operator="eq",
                    values=[date(2025, 3, 1)],
                )
            ]
        }
    )
    baseline = compiler.compile(model, intent, context)
    filtered = compiler.compile(model, selected_snapshot, context)
    assert "snapshot_month <= $p_as_of_date" in baseline.sql
    baseline_rows = warehouse.execute(baseline.sql, baseline.parameters)
    filtered_rows = warehouse.execute(filtered.sql, filtered.parameters)
    base_by_origin = {
        row["origin_month"]: row["__den_cohort_loss_or_churn_rate"] for row in baseline_rows
    }
    filtered_by_origin = {
        row["origin_month"]: row["__den_cohort_loss_or_churn_rate"] for row in filtered_rows
    }
    assert filtered_by_origin
    for origin, denominator in filtered_by_origin.items():
        assert denominator == base_by_origin[origin]


def test_as_of_date_limits_snapshot_age(semantic_loader, warehouse) -> None:
    model = semantic_loader.get_model("cohort_performance")
    context = SecurityContext(subject="u1", tenant_id="acme_corp")
    compiler = SemanticCompiler()
    intent = QueryIntent(
        model="cohort_performance",
        metrics=["cohort_loss_or_churn_rate"],
        dimensions=[{"name": "origin_month"}, {"name": "__cohort_age__"}],
        as_of_date=date(2025, 2, 1),
    )
    compiled = compiler.compile(model, intent, context)
    rows = warehouse.execute(compiled.sql, compiled.parameters)
    assert rows
    assert max(row["__cohort_age__"] for row in rows) <= 13
    assert compiled.parameters["p_as_of_date"] == date(2025, 2, 1)


def test_previous_period_compiles_two_bound_ctes(semantic_loader, warehouse) -> None:
    model = semantic_loader.get_model("orders")
    intent = QueryIntent(
        model="orders",
        metrics=["revenue"],
        time_range={
            "dimension": "order_date",
            "start_date": date(2025, 1, 1),
            "end_date": date(2025, 2, 1),
        },
        comparison={"enabled": True, "mode": "previous_period"},
        order_by=[{"field": "__delta_revenue", "direction": "desc"}],
    )
    compiled = SemanticCompiler().compile(
        model,
        intent,
        SecurityContext(subject="u1", tenant_id="acme_corp"),
    )
    assert "WITH current_period AS" in compiled.sql
    assert "previous_period AS" in compiled.sql
    assert compiled.parameters["p_previous_start"] == date(2024, 12, 1)
    rows = warehouse.execute(compiled.sql, compiled.parameters)
    assert rows
    assert rows[0]["__previous_revenue"] > 0
    assert rows[0]["__delta_revenue"] == (rows[0]["revenue"] - rows[0]["__previous_revenue"])
    assert rows[0]["__change_pct_revenue"] == pytest.approx(
        rows[0]["__delta_revenue"] / rows[0]["__previous_revenue"]
    )


def test_previous_period_with_no_prior_data_preserves_current_value(
    semantic_loader, warehouse
) -> None:
    intent = QueryIntent(
        model="orders",
        metrics=["revenue"],
        time_range={
            "dimension": "order_date",
            "start_date": date(2024, 1, 1),
            "end_date": date(2024, 2, 1),
        },
        comparison={"enabled": True, "mode": "previous_period"},
    )
    compiled = SemanticCompiler().compile(
        semantic_loader.get_model("orders"),
        intent,
        SecurityContext(subject="u1", tenant_id="acme_corp"),
    )
    rows = warehouse.execute(compiled.sql, compiled.parameters)
    assert len(rows) == 1
    assert rows[0]["revenue"] > 0
    assert rows[0]["__previous_revenue"] is None
    assert rows[0]["__delta_revenue"] is None
    assert rows[0]["__change_pct_revenue"] is None


def test_count_distinct_counts_unique_values(semantic_loader, warehouse) -> None:
    model = deepcopy(semantic_loader.get_model("orders"))
    metric = next(item for item in model["metrics"] if item["name"] == "order_count")
    metric.update(type="count_distinct", sql="orders.region")
    compiled = SemanticCompiler().compile(
        model,
        QueryIntent(model="orders", metrics=["order_count"]),
        SecurityContext(subject="u1", tenant_id="acme_corp"),
    )
    assert warehouse.execute(compiled.sql, compiled.parameters) == [{"order_count": 2}]


def test_aggregate_retains_real_zero_when_matching_rows_exist(semantic_loader, warehouse) -> None:
    model = deepcopy(semantic_loader.get_model("orders"))
    metric = next(item for item in model["metrics"] if item["name"] == "order_count")
    metric["sql"] = "NULLIF(orders.order_id, orders.order_id)"
    intent = QueryIntent(model="orders", metrics=["order_count"])
    compiled = SemanticCompiler().compile(
        model, intent, SecurityContext(subject="u1", tenant_id="acme_corp")
    )
    assert warehouse.execute(compiled.sql, compiled.parameters) == [{"order_count": 0}]


def test_active_period_base_denominator_groups_by_cohort_age(semantic_loader, warehouse) -> None:
    model = deepcopy(semantic_loader.get_model("cohort_performance"))
    metric = model["metrics"][1]
    metric["denominator_scope"] = "active_period_base"
    metric["denominator_count_sql"] = "COUNT(DISTINCT cohort_performance.account_snapshot_id)"
    intent = QueryIntent(
        model="cohort_performance",
        metrics=["cohort_loss_or_churn_rate"],
        dimensions=[{"name": "origin_month"}, {"name": "__cohort_age__"}],
        as_of_date=date(2025, 11, 30),
    )
    compiled = SemanticCompiler().compile(
        model,
        intent,
        SecurityContext(subject="u1", tenant_id="acme_corp"),
    )
    rows = warehouse.execute(compiled.sql, compiled.parameters)
    age_one = next(row for row in rows if row["__cohort_age__"] == 1)
    assert age_one["__n_cohort_loss_or_churn_rate"] > 0


def test_locked_ratio_can_be_selected_with_additive_metric(semantic_loader, warehouse) -> None:
    model = semantic_loader.get_model("cohort_performance")
    intent = QueryIntent(
        model="cohort_performance",
        metrics=["cohort_loss_or_churn_rate", "active_volume"],
        dimensions=[{"name": "origin_month"}, {"name": "__cohort_age__"}],
        as_of_date=date(2025, 11, 30),
    )
    compiled = SemanticCompiler().compile(
        model, intent, SecurityContext(subject="u1", tenant_id="acme_corp")
    )
    rows = warehouse.execute(compiled.sql, compiled.parameters)
    assert rows
    assert {"active_volume", "__num_cohort_loss_or_churn_rate"} <= rows[0].keys()


def test_rollup_matcher_requires_supported_fields(semantic_loader) -> None:
    model = semantic_loader.get_model("cohort_performance")
    compatible = QueryIntent(
        model="cohort_performance",
        metrics=["cohort_loss_or_churn_rate", "active_volume"],
        dimensions=[{"name": "origin_month"}, {"name": "__cohort_age__"}],
    )
    routed, use_rollup = route_to_rollup(model, compatible)
    assert use_rollup
    assert routed["model"]["sql_table"] == "rollup_cohort_additive"

    incompatible_data = compatible.model_dump()
    incompatible_data["dimensions"] = [{"name": "customer_email"}]
    incompatible = QueryIntent.model_validate(incompatible_data)
    routed, use_rollup = route_to_rollup(model, incompatible)
    assert not use_rollup
    assert routed is model


@pytest.mark.parametrize(
    ("tenant", "roles", "org_units", "filters", "as_of"),
    [
        ("acme_corp", [], [], [], date(2025, 11, 30)),
        ("globex_inc", [], [], [], date(2027, 6, 1)),
        (
            "acme_corp",
            ["regional_manager"],
            ["BRANCH_401", "BRANCH_402"],
            [{"dimension": "segment", "operator": "eq", "values": ["enterprise"]}],
            date(2025, 6, 1),
        ),
        (
            "globex_inc",
            ["regional_manager"],
            ["BRANCH_401", "BRANCH_402", "BRANCH_403", "BRANCH_404"],
            [{"dimension": "snapshot_month", "operator": "eq", "values": ["2025-12-01"]}],
            date(2026, 1, 1),
        ),
    ],
)
def test_rollup_matches_raw_cohort_results(
    semantic_loader, warehouse, tenant, roles, org_units, filters, as_of
) -> None:
    model = semantic_loader.get_model("cohort_performance")
    intent = QueryIntent.model_validate(
        {
            "model": "cohort_performance",
            "metrics": ["cohort_loss_or_churn_rate", "active_volume"],
            "dimensions": [{"name": "origin_month"}, {"name": "__cohort_age__"}],
            "filters": filters,
            "as_of_date": as_of,
        }
    )
    context = SecurityContext(
        subject="parity",
        tenant_id=tenant,
        roles=frozenset(roles),
        allowed_org_units=frozenset(org_units),
    )
    rolled, eligible = route_to_rollup(model, intent)
    assert eligible
    compiler = SemanticCompiler()
    raw_sql = compiler.compile(model, intent, context)
    rollup_sql = compiler.compile(rolled, intent, context)
    raw = warehouse.execute(raw_sql.sql, raw_sql.parameters)
    actual = warehouse.execute(rollup_sql.sql, rollup_sql.parameters)

    def key(row):
        return row["origin_month"], row["__cohort_age__"]

    assert raw and len(raw) == len(actual)
    for expected, observed in zip(sorted(raw, key=key), sorted(actual, key=key), strict=True):
        assert expected.keys() == observed.keys()
        for field in expected:
            if isinstance(expected[field], float):
                assert observed[field] == pytest.approx(expected[field], rel=1e-9, abs=1e-7)
            else:
                assert observed[field] == expected[field]


def test_rollup_rejects_nonadditive_or_missing_security_columns(semantic_loader) -> None:
    model = deepcopy(semantic_loader.get_model("cohort_performance"))
    intent = QueryIntent(
        model="cohort_performance",
        metrics=["active_volume"],
        dimensions=[{"name": "origin_month"}, {"name": "__cohort_age__"}],
    )
    model["metrics"][0]["type"] = "avg"
    assert not route_to_rollup(model, intent)[1]
    model["metrics"][0]["type"] = "sum"
    model["model"]["rollup_grouping_columns"] = ["tenant_id", "origin_month", "snapshot_month"]
    assert not route_to_rollup(model, intent)[1]
    model["model"]["rollup_dimensions"] = ["origin_month", "org_unit_id"]
    assert not route_to_rollup(model, intent)[1]


def test_compiler_p95_is_below_40ms(semantic_loader) -> None:
    model = semantic_loader.get_model("orders")
    intent = QueryIntent(
        model="orders",
        metrics=["revenue"],
        dimensions=[{"name": "region"}],
    )
    context = SecurityContext(subject="u1", tenant_id="acme_corp")
    compiler = SemanticCompiler()
    durations = []
    for _ in range(50):
        started = perf_counter()
        compiler.compile(model, intent, context)
        durations.append((perf_counter() - started) * 1000)
    durations.sort()
    p95 = durations[int(len(durations) * 0.95) - 1]
    assert p95 < 40, f"p95 compilation latency {p95:.2f}ms exceeds 40ms"
