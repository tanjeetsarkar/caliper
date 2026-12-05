from copy import deepcopy
from datetime import date
from time import perf_counter

from app.core.contracts import QueryFilter, QueryIntent, SecurityContext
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
