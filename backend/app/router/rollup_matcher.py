from copy import deepcopy
from typing import Any

from sqlglot import exp, parse_one
from sqlglot.errors import ParseError

from app.core.contracts import QueryIntent


def route_to_rollup(model: dict[str, Any], intent: QueryIntent) -> tuple[dict[str, Any], bool]:
    model_config = model.get("model", {})
    rollup_table = model_config.get("rollup_table")
    rollup_dimensions = model_config.get("rollup_dimensions")
    rollup_metrics = model_config.get("rollup_metrics")
    grouping_columns = model_config.get("rollup_grouping_columns")
    additive_columns = model_config.get("rollup_additive_columns")
    if (
        not isinstance(rollup_table, str)
        or not isinstance(rollup_dimensions, list)
        or not isinstance(rollup_metrics, list)
        or not isinstance(grouping_columns, list)
        or not isinstance(additive_columns, list)
        or not all(isinstance(item, str) for item in grouping_columns + additive_columns)
    ):
        return model, False

    supported_dimensions = set(rollup_dimensions)
    grouping = set(grouping_columns)
    additive = set(additive_columns)
    security = model.get("security", {})
    if security.get("require_tenant_isolation") and security.get("tenant_column") not in grouping:
        return model, False
    if (
        any(
            policy.get("name") == "org_hierarchy_scope"
            for policy in security.get("rls_policies", [])
        )
        and "org_unit_id" not in grouping
    ):
        return model, False

    requested_dimensions = {dimension.name for dimension in intent.dimensions}
    requested_filters = {item.dimension for item in intent.filters}
    if "__cohort_age__" in requested_dimensions:
        requested_dimensions.remove("__cohort_age__")
        cohort = model_config.get("cohorts", {})
        origin = cohort.get("origin_dimension")
        snapshot = model_config.get("as_of_column")
        if not isinstance(origin, str) or not isinstance(snapshot, str):
            return model, False
        if not {origin, snapshot} <= supported_dimensions or snapshot not in grouping:
            return model, False
        requested_dimensions.update((origin, snapshot))
    if not requested_dimensions <= supported_dimensions:
        return model, False
    if not requested_filters <= supported_dimensions:
        return model, False
    if not set(intent.metrics) <= set(rollup_metrics):
        return model, False
    if intent.time_range is not None and intent.time_range.dimension not in supported_dimensions:
        return model, False
    if model_config.get("as_of_column") and intent.as_of_date is not None:
        if model_config["as_of_column"] not in grouping:
            return model, False

    dimension_names = requested_dimensions | requested_filters
    if intent.time_range is not None:
        dimension_names.add(intent.time_range.dimension)
    dimensions = {dimension["name"]: dimension for dimension in model.get("dimensions", [])}
    for name in dimension_names:
        dimension = dimensions.get(name)
        if dimension is None or not _uses_columns(dimension.get("sql"), grouping):
            return model, False

    metrics = {metric["name"]: metric for metric in model.get("metrics", [])}
    for name in intent.metrics:
        metric = metrics.get(name)
        if metric is None:
            return model, False
        if metric.get("type") == "sum":
            expression = _parse(metric.get("sql"))
            if not isinstance(expression, exp.Column) or expression.name not in additive:
                return model, False
        elif metric.get("type") == "locked_ratio":
            for key in ("numerator_sql", "denominator_sql", "denominator_count_sql"):
                expression = _parse(metric.get(key))
                if (
                    not isinstance(expression, exp.Sum)
                    or not isinstance(expression.this, exp.Column)
                    or expression.this.name not in additive
                ):
                    return model, False
        else:
            return model, False
    routed = deepcopy(model)
    routed["model"]["sql_table"] = rollup_table
    return routed, True


def _parse(expression: object) -> exp.Expression | None:
    if not isinstance(expression, str):
        return None
    try:
        return parse_one(expression, read="duckdb")
    except ParseError:
        return None


def _uses_columns(expression: object, available: set[str]) -> bool:
    parsed = _parse(expression)
    if parsed is None or any(parsed.find_all(exp.AggFunc, exp.Subquery)):
        return False
    columns = {column.name for column in parsed.find_all(exp.Column)}
    return bool(columns) and columns <= available
