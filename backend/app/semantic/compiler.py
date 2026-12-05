import re
from datetime import date
from typing import Any

from sqlglot import exp, parse_one

from app.core.contracts import QueryDimension, QueryIntent, SecurityContext
from app.core.errors import ModelValidationError, PolicyViolation, UnknownSemanticFieldError
from app.semantic.rls import build_rls_predicates, masked_column_names

_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_FILTER_OPERATORS = {
    "eq": exp.EQ,
    "ne": exp.NEQ,
    "gt": exp.GT,
    "gte": exp.GTE,
    "lt": exp.LT,
    "lte": exp.LTE,
}


class CompiledQuery:
    def __init__(self, sql: str, parameters: dict[str, Any], masked_columns: list[str]) -> None:
        self.sql = sql
        self.parameters = parameters
        self.masked_columns = masked_columns


class SemanticCompiler:
    def compile(
        self, model: dict[str, Any], intent: QueryIntent, context: SecurityContext
    ) -> CompiledQuery:
        model_config = model["model"]
        alias = model_config["name"]
        if not _IDENTIFIER.fullmatch(alias):
            raise ModelValidationError("model name must be a valid SQL identifier")
        if intent.model != alias:
            raise UnknownSemanticFieldError(f"intent model {intent.model!r} does not match model")

        dimensions = {item["name"]: item for item in model.get("dimensions", [])}
        metrics = {item["name"]: item for item in model.get("metrics", [])}
        for query_dimension in intent.dimensions:
            if query_dimension.name != "__cohort_age__" and query_dimension.name not in dimensions:
                raise UnknownSemanticFieldError(f"unknown dimension: {query_dimension.name}")
        for metric_name in intent.metrics:
            if metric_name not in metrics:
                raise UnknownSemanticFieldError(f"unknown metric: {metric_name}")

        masked = masked_column_names(model, context)
        params: dict[str, Any] = {}
        where: list[exp.Expression] = []
        security_predicates, security_params = build_rls_predicates(model, context)
        where.extend(security_predicates)
        params.update(security_params)

        for index, query_filter in enumerate(intent.filters):
            filter_dimension = dimensions.get(query_filter.dimension)
            if filter_dimension is None:
                raise UnknownSemanticFieldError(
                    f"unknown filter dimension: {query_filter.dimension}"
                )
            dimension_columns = parse_one(filter_dimension["sql"], read="duckdb").find_all(
                exp.Column
            )
            if any(column.name in masked for column in dimension_columns):
                raise PolicyViolation(
                    f"filtering by masked dimension {query_filter.dimension!r} is not permitted"
                )
            column = self._dimension_expression(filter_dimension, alias, masked)
            if query_filter.operator == "in":
                values: list[exp.Expression] = []
                for value_index, value in enumerate(query_filter.values):
                    name = f"p{index}_{value_index}"
                    params[name] = value
                    values.append(exp.Placeholder(this=name))
                where.append(exp.In(this=column, expressions=values))
            else:
                name = f"p{index}"
                params[name] = query_filter.values[0]
                where.append(
                    _FILTER_OPERATORS[query_filter.operator](
                        this=column, expression=exp.Placeholder(this=name)
                    )
                )

        query_dimensions = list(intent.dimensions)
        has_cohort_age = any(dimension.name == "__cohort_age__" for dimension in query_dimensions)
        cohort = model_config.get("cohorts")
        if has_cohort_age and (
            not isinstance(cohort, dict) or not model_config.get("as_of_column")
        ):
            raise ModelValidationError(
                "__cohort_age__ requires cohort and as_of_column configuration"
            )
        if intent.as_of_date is not None:
            as_of_column = model_config.get("as_of_column")
            if not isinstance(as_of_column, str):
                raise ModelValidationError("as_of_date is not supported by this model")
            params["p_as_of_date"] = intent.as_of_date
            where.append(
                exp.LTE(
                    this=exp.column(as_of_column, table=alias),
                    expression=exp.Placeholder(this="p_as_of_date"),
                )
            )

        time_range: tuple[Any, Any] | None = None
        if intent.time_range is not None:
            time_dimension = dimensions.get(intent.time_range.dimension)
            if time_dimension is None or time_dimension.get("type") != "time":
                raise ModelValidationError("time_range.dimension must be a time dimension")
            try:
                time_range = intent.time_range.resolve()
            except (ValueError, OverflowError) as exc:
                raise ModelValidationError(f"invalid time range: {exc}") from exc
            start_date, end_date = time_range
            params["p_time_start"] = start_date
            params["p_time_end"] = end_date

        metric_specs = [metrics[name] for name in intent.metrics]
        locked_metrics = [metric for metric in metric_specs if metric.get("type") == "locked_ratio"]
        if locked_metrics:
            if intent.comparison.enabled:
                raise ModelValidationError("period comparisons are not supported for locked ratios")
            if len(locked_metrics) > 1:
                raise ModelValidationError("queries currently support one locked_ratio metric")
            if time_range is not None and intent.time_range is not None:
                where.extend(
                    self._time_range_predicates(
                        dimensions[intent.time_range.dimension],
                        alias,
                        params,
                    )
                )
            ratio_query = self._locked_ratio_query(
                model,
                locked_metrics[0],
                query_dimensions,
                dimensions,
                alias,
                where,
                params,
                masked,
                intent,
            )
            aggregate_metrics = [
                metric for metric in metric_specs if metric.get("type") != "locked_ratio"
            ]
            query = (
                self._combine_locked_ratio_query(
                    ratio_query,
                    self._aggregate_query(
                        model,
                        aggregate_metrics,
                        query_dimensions,
                        dimensions,
                        alias,
                        where,
                        params,
                        masked,
                    ),
                    query_dimensions,
                    locked_metrics[0],
                    aggregate_metrics,
                )
                if aggregate_metrics
                else ratio_query
            )
        elif intent.comparison.enabled:
            if time_range is None or intent.time_range is None:
                raise ModelValidationError("period comparison requires an explicit date range")
            if any(metric.get("type") == "locked_ratio" for metric in metric_specs):
                raise ModelValidationError("period comparisons are not supported for locked ratios")
            if any(dimension.name == intent.time_range.dimension for dimension in query_dimensions):
                raise ModelValidationError(
                    "the comparison time dimension cannot also be a result dimension"
                )
            if any(
                filter_item.dimension == intent.time_range.dimension
                for filter_item in intent.filters
            ):
                raise ModelValidationError(
                    "time range filters must use time_range, not a duplicate dimension filter"
                )
            query = self._comparison_query(
                model,
                metric_specs,
                query_dimensions,
                dimensions,
                alias,
                where,
                params,
                masked,
                intent.time_range.dimension,
                time_range,
                intent.limit,
            )
        else:
            if time_range is not None and intent.time_range is not None:
                where.extend(
                    self._time_range_predicates(
                        dimensions[intent.time_range.dimension],
                        alias,
                        params,
                    )
                )
            query = self._aggregate_query(
                model,
                metric_specs,
                query_dimensions,
                dimensions,
                alias,
                where,
                params,
                masked,
            )
        allowed_order_fields = {dimension.name for dimension in query_dimensions} | set(
            intent.metrics
        )
        for metric in locked_metrics:
            allowed_order_fields.update(
                {f"__num_{metric['name']}", f"__den_{metric['name']}", f"__n_{metric['name']}"}
            )
        if intent.comparison.enabled:
            allowed_order_fields.update(
                alias_name
                for metric_name in intent.metrics
                for alias_name in (
                    f"__previous_{metric_name}",
                    f"__delta_{metric_name}",
                    f"__change_pct_{metric_name}",
                )
            )
        query = self._apply_order(query, intent, allowed_order_fields)
        query = query.limit(intent.limit)
        sql = query.sql()
        sql = re.sub(r":([A-Za-z_][A-Za-z0-9_]*)", r"$\1", sql)
        if ";" in sql:
            raise ModelValidationError("compiled SQL must contain a single statement")
        return CompiledQuery(sql, params, masked)

    @staticmethod
    def _combine_locked_ratio_query(
        ratio_query: exp.Select,
        aggregate_query: exp.Select,
        query_dimensions: list[QueryDimension],
        ratio_metric: dict[str, Any],
        aggregate_metrics: list[dict[str, Any]],
    ) -> exp.Select:
        ratio_name = ratio_metric["name"]
        join_keys = [dimension.name for dimension in query_dimensions]
        if not join_keys:
            raise ModelValidationError("mixed locked_ratio queries require result dimensions")
        join_condition = exp.and_(
            *[
                exp.column(key, table="locked_metrics").eq(
                    exp.column(key, table="aggregate_metrics")
                )
                for key in join_keys
            ]
        )
        columns: list[exp.Expression] = [
            exp.column(dimension.name, table="locked_metrics").as_(dimension.name)
            for dimension in query_dimensions
        ]
        columns.extend(
            exp.column(name, table="locked_metrics").as_(name)
            for name in (
                ratio_name,
                f"__num_{ratio_name}",
                f"__den_{ratio_name}",
                f"__n_{ratio_name}",
            )
        )
        columns.extend(
            exp.column(metric["name"], table="aggregate_metrics").as_(metric["name"])
            for metric in aggregate_metrics
        )
        query = exp.select(*columns).from_(exp.to_table("locked_metrics"))
        query.set(
            "joins",
            [
                exp.Join(
                    this=exp.to_table("aggregate_metrics"),
                    on=join_condition,
                    kind="INNER",
                )
            ],
        )
        query.set(
            "with_",
            exp.With(
                expressions=[
                    exp.CTE(
                        this=ratio_query,
                        alias=exp.TableAlias(this=exp.to_identifier("locked_metrics")),
                    ),
                    exp.CTE(
                        this=aggregate_query,
                        alias=exp.TableAlias(this=exp.to_identifier("aggregate_metrics")),
                    ),
                ]
            ),
        )
        return query

    def _aggregate_query(
        self,
        model: dict[str, Any],
        metric_specs: list[dict[str, Any]],
        query_dimensions: list[QueryDimension],
        dimensions: dict[str, dict[str, Any]],
        alias: str,
        where: list[exp.Expression],
        params: dict[str, Any],
        masked: list[str],
    ) -> exp.Select:
        selected: list[exp.Expression] = []
        groups: list[exp.Expression] = []
        for dimension in query_dimensions:
            expression = (
                self._cohort_age(alias, model)
                if dimension.name == "__cohort_age__"
                else (
                    self._dimension_expression(
                        dimensions[dimension.name], alias, masked, dimension.granularity
                    )
                )
            )
            selected.append(expression.copy().as_(dimension.name))
            groups.append(expression)
        for metric in metric_specs:
            selected.append(self._metric_expression(metric, alias, masked).as_(metric["name"]))
        query = self._base_select(model, alias, selected, where)
        if groups:
            query = query.group_by(*groups)
        else:
            query = query.having(
                exp.GT(this=exp.Count(this=exp.Star()), expression=exp.Literal.number(0))
            )
        return query

    def _comparison_query(
        self,
        model: dict[str, Any],
        metric_specs: list[dict[str, Any]],
        query_dimensions: list[QueryDimension],
        dimensions: dict[str, dict[str, Any]],
        alias: str,
        where: list[exp.Expression],
        params: dict[str, Any],
        masked: list[str],
        time_dimension: str,
        time_range: tuple[date, date],
        limit: int,
    ) -> exp.Select:
        if any(metric.get("type") == "locked_ratio" for metric in metric_specs):
            raise ModelValidationError("period comparisons are not supported for locked ratios")
        start_date, end_date = time_range
        period_length = end_date - start_date
        previous_start = start_date - period_length
        params["p_previous_start"] = previous_start
        params["p_previous_end"] = start_date
        dimension = dimensions[time_dimension]
        current_where = [
            *[predicate.copy() for predicate in where],
            *self._time_range_predicates(dimension, alias, params),
        ]
        previous_where = [predicate.copy() for predicate in where]
        time_expression = self._dimension_expression(dimension, alias, masked)
        previous_where.extend(
            [
                exp.GTE(
                    this=time_expression.copy(),
                    expression=exp.Placeholder(this="p_previous_start"),
                ),
                exp.LT(
                    this=time_expression.copy(),
                    expression=exp.Placeholder(this="p_previous_end"),
                ),
            ]
        )
        current = self._aggregate_query(
            model,
            metric_specs,
            query_dimensions,
            dimensions,
            alias,
            current_where,
            params,
            masked,
        )
        previous = self._aggregate_query(
            model,
            metric_specs,
            query_dimensions,
            dimensions,
            alias,
            previous_where,
            params,
            masked,
        )
        metric_names = {metric["name"] for metric in metric_specs}
        for projection in previous.expressions:
            if projection.alias_or_name in metric_names and isinstance(projection, exp.Alias):
                projection.set(
                    "alias",
                    exp.to_identifier(f"__previous_{projection.alias_or_name}"),
                )

        join_keys = [dimension.name for dimension in query_dimensions]
        if join_keys:
            join_condition = exp.and_(
                *[
                    exp.column(key, table="current_period").eq(
                        exp.column(key, table="previous_period")
                    )
                    for key in join_keys
                ]
            )
        else:
            join_condition = exp.true()
        result_columns: list[exp.Expression] = [
            exp.column(dimension.name, table="current_period").as_(dimension.name)
            for dimension in query_dimensions
        ]
        for metric in metric_specs:
            name = metric["name"]
            current_value = exp.column(name, table="current_period")
            previous_value = exp.column(f"__previous_{name}", table="previous_period")
            delta = exp.Sub(this=current_value.copy(), expression=previous_value.copy())
            result_columns.extend(
                [
                    current_value.as_(name),
                    previous_value.as_(f"__previous_{name}"),
                    delta.as_(f"__delta_{name}"),
                    exp.Div(
                        this=exp.Paren(this=delta.copy()),
                        expression=exp.Nullif(
                            this=previous_value.copy(), expression=exp.Literal.number(0)
                        ),
                    ).as_(f"__change_pct_{name}"),
                ]
            )
        result = exp.select(*result_columns).from_(exp.to_table("current_period"))
        result.set(
            "joins",
            [
                exp.Join(
                    this=exp.to_table("previous_period"),
                    on=join_condition,
                    side="LEFT",
                )
            ],
        )
        result.set(
            "with_",
            exp.With(
                expressions=[
                    exp.CTE(
                        this=current,
                        alias=exp.TableAlias(this=exp.to_identifier("current_period")),
                    ),
                    exp.CTE(
                        this=previous,
                        alias=exp.TableAlias(this=exp.to_identifier("previous_period")),
                    ),
                ]
            ),
        )
        return result.limit(limit)

    @staticmethod
    def _time_range_predicates(
        dimension: dict[str, Any], alias: str, params: dict[str, Any]
    ) -> list[exp.Expression]:
        expression_sql = dimension.get("sql")
        if not isinstance(expression_sql, str):
            raise ModelValidationError("time dimension has no SQL expression")
        expression = parse_one(expression_sql, read="duckdb")
        for column in expression.find_all(exp.Column):
            column.set("table", exp.to_identifier(alias))
        return [
            exp.GTE(
                this=expression.copy(),
                expression=exp.Placeholder(this="p_time_start"),
            ),
            exp.LT(
                this=expression,
                expression=exp.Placeholder(this="p_time_end"),
            ),
        ]

    @staticmethod
    def _apply_order(
        query: exp.Select,
        intent: QueryIntent,
        allowed_fields: set[str],
    ) -> exp.Select:
        order_expressions: list[exp.Ordered] = []
        for order in intent.order_by:
            if order.field not in allowed_fields:
                raise UnknownSemanticFieldError(f"unknown order_by field: {order.field}")
            order_expressions.append(
                exp.Ordered(
                    this=exp.column(order.field),
                    desc=order.direction == "desc",
                )
            )
        return query.order_by(*order_expressions) if order_expressions else query

    def _locked_ratio_query(
        self,
        model: dict[str, Any],
        metric: dict[str, Any],
        query_dimensions: list[QueryDimension],
        dimensions: dict[str, dict[str, Any]],
        alias: str,
        where: list[exp.Expression],
        params: dict[str, Any],
        masked: list[str],
        intent: QueryIntent,
    ) -> exp.Select:
        denominator_scope = metric.get("denominator_scope")
        if denominator_scope not in {"origin_cohort_base", "active_period_base"}:
            raise ModelValidationError("locked_ratio denominator_scope is invalid")
        static_base = denominator_scope == "origin_cohort_base"
        cohort = model["model"].get("cohorts")
        origin_name = cohort.get("origin_dimension") if isinstance(cohort, dict) else None
        if not isinstance(origin_name, str) or origin_name not in dimensions:
            raise ModelValidationError("locked_ratio requires a configured origin dimension")

        age_requested = any(dim.name == "__cohort_age__" for dim in query_dimensions)
        snapshot_column = model["model"].get("as_of_column")
        requested_dimension_names = {dimension.name for dimension in query_dimensions}
        exact_snapshot_filter = any(
            filter_item.operator == "eq"
            and isinstance(dimensions[filter_item.dimension].get("sql"), str)
            and dimensions[filter_item.dimension].get("sql", "").endswith(f".{snapshot_column}")
            for filter_item in intent.filters
            if filter_item.dimension in dimensions
        )
        if not age_requested and not exact_snapshot_filter:
            raise ModelValidationError(
                "locked_ratio requires __cohort_age__ or an exact snapshot filter"
            )
        if static_base and any(
            dimension.name in dimensions
            and isinstance(dimensions[dimension.name].get("sql"), str)
            and dimensions[dimension.name].get("sql", "").endswith(f".{snapshot_column}")
            for dimension in query_dimensions
        ):
            raise ModelValidationError(
                "origin_cohort_base ratios use __cohort_age__, not snapshot_month"
            )
        if static_base and age_requested and origin_name not in requested_dimension_names:
            raise ModelValidationError(
                f"origin_cohort_base ratios grouped by cohort age require {origin_name}"
            )

        denominator_dimensions = (
            [
                dimension
                for dimension in query_dimensions
                if dimension.name not in {"__cohort_age__", snapshot_column}
            ]
            if static_base
            else list(query_dimensions)
        )
        if static_base and not any(d.name == origin_name for d in denominator_dimensions):
            denominator_dimensions.insert(0, QueryDimension(name=origin_name))
        numerator_select: list[exp.Expression] = []
        denominator_select: list[exp.Expression] = []
        join_keys: list[str] = []

        for dimension in query_dimensions:
            if static_base and dimension.name == snapshot_column:
                continue
            expr = (
                self._cohort_age(alias, model)
                if dimension.name == "__cohort_age__"
                else self._dimension_expression(
                    dimensions[dimension.name], alias, masked, dimension.granularity
                )
            )
            numerator_select.append(expr.copy().as_(dimension.name))
        for dimension in denominator_dimensions:
            expr = (
                self._cohort_age(alias, model)
                if dimension.name == "__cohort_age__"
                else self._dimension_expression(
                    dimensions[dimension.name], alias, masked, dimension.granularity
                )
            )
            denominator_select.append(expr.copy().as_(dimension.name))
            if dimension.name not in join_keys:
                join_keys.append(dimension.name)

        if age_requested:
            numerator_where = [predicate.copy() for predicate in where]
            numerator_where.append(
                exp.GTE(this=self._cohort_age(alias, model), expression=exp.Literal.number(0))
            )
        else:
            numerator_where = [predicate.copy() for predicate in where]
        denominator_where = (
            [
                predicate.copy()
                for predicate in where
                if not self._is_snapshot_filter(predicate, alias)
            ]
            if static_base
            else [predicate.copy() for predicate in where]
        )
        origin_column = dimensions[origin_name].get("sql")
        if not isinstance(snapshot_column, str) or not isinstance(origin_column, str):
            raise ModelValidationError("locked_ratio requires valid origin and snapshot columns")
        if static_base:
            origin_expr = parse_one(origin_column)
            for column in origin_expr.find_all(exp.Column):
                column.set("table", exp.to_identifier(alias))
            denominator_where.append(
                exp.EQ(
                    this=exp.column(snapshot_column, table=alias),
                    expression=origin_expr,
                )
            )

        numerator_select.extend(
            [
                parse_one(metric["numerator_sql"]).as_("__num"),
            ]
        )
        denominator_select.extend(
            [
                parse_one(metric["denominator_sql"]).as_("__den"),
                parse_one(metric["denominator_count_sql"]).as_("__n"),
            ]
        )
        numerator = self._base_select(model, alias, numerator_select, numerator_where)
        denominator = self._base_select(model, alias, denominator_select, denominator_where)
        numerator_groups = [
            item.this.copy() for item in numerator_select if item.alias_or_name not in {"__num"}
        ]
        denominator_groups = [
            item.this.copy()
            for item in denominator_select
            if item.alias_or_name not in {"__den", "__n"}
        ]
        if numerator_groups:
            numerator = numerator.group_by(*numerator_groups)
        if denominator_groups:
            denominator = denominator.group_by(*denominator_groups)

        join = exp.Join(
            this=exp.to_table("denominator"),
            on=exp.and_(
                *[
                    exp.column(key, table="numerator").eq(exp.column(key, table="denominator"))
                    for key in join_keys
                ]
            ),
            kind="INNER",
        )
        final_columns: list[exp.Expression] = []
        for dimension in query_dimensions:
            if static_base and dimension.name == snapshot_column:
                continue
            final_columns.append(exp.column(dimension.name, table="numerator").as_(dimension.name))
        num = exp.column("__num", table="numerator")
        den = exp.column("__den", table="denominator")
        count = exp.column("__n", table="denominator")
        final_columns.extend(
            [
                exp.Div(
                    this=num.copy(),
                    expression=exp.Nullif(this=den.copy(), expression=exp.Literal.number(0)),
                ).as_(metric["name"]),
                num.as_(f"__num_{metric['name']}"),
                den.as_(f"__den_{metric['name']}"),
                count.as_(f"__n_{metric['name']}"),
            ]
        )
        result = exp.select(*final_columns).from_(exp.to_table("numerator"))
        result.set(
            "joins",
            [join],
        )
        result.set(
            "with_",
            exp.With(
                expressions=[
                    exp.CTE(
                        this=numerator, alias=exp.TableAlias(this=exp.to_identifier("numerator"))
                    ),
                    exp.CTE(
                        this=denominator,
                        alias=exp.TableAlias(this=exp.to_identifier("denominator")),
                    ),
                ]
            ),
        )
        return result

    @staticmethod
    def _is_snapshot_filter(expression: exp.Expression, alias: str) -> bool:
        if any(
            placeholder.name == "p_as_of_date"
            for placeholder in expression.find_all(exp.Placeholder)
        ):
            return False
        return any(
            column.table == alias and column.name == "snapshot_month"
            for column in expression.find_all(exp.Column)
        )

    @staticmethod
    def _base_select(
        model: dict[str, Any],
        alias: str,
        selected: list[exp.Expression],
        where: list[exp.Expression],
    ) -> exp.Select:
        table_name = model["model"]["sql_table"]
        if not isinstance(table_name, str) or not all(
            _IDENTIFIER.fullmatch(part) for part in table_name.split(".")
        ):
            raise ModelValidationError("model sql_table must be a qualified SQL identifier")
        query = exp.select(*selected).from_(exp.to_table(table_name).as_(alias))
        for predicate in where:
            query = query.where(predicate.copy())
        return query

    @staticmethod
    def _dimension_expression(
        dimension: dict[str, Any],
        alias: str,
        masked: list[str],
        granularity: str | None = None,
    ) -> exp.Expression:
        expression_sql = dimension.get("sql")
        if not isinstance(expression_sql, str):
            raise ModelValidationError(f"dimension {dimension.get('name')} has no SQL expression")
        expression = parse_one(expression_sql, read="duckdb")
        columns = list(expression.find_all(exp.Column))
        if not columns:
            raise ModelValidationError(f"dimension {dimension.get('name')} must reference a column")
        for column in columns:
            if column.name in masked:
                return exp.Literal.string("***")
            column.set("table", exp.to_identifier(alias))
        if granularity:
            if granularity not in {"day", "week", "month", "quarter", "year"}:
                raise ModelValidationError(f"unsupported time granularity: {granularity}")
            return exp.Anonymous(
                this="DATE_TRUNC",
                expressions=[exp.Literal.string(granularity), expression],
            )
        return expression

    @staticmethod
    def _metric_expression(metric: dict[str, Any], alias: str, masked: list[str]) -> exp.Expression:
        metric_type = metric.get("type")
        if metric_type == "count":
            column = SemanticCompiler._metric_column(metric, alias, masked)
            return exp.Count(this=column)
        if metric_type == "count_distinct":
            column = SemanticCompiler._metric_column(metric, alias, masked)
            return exp.Count(this=exp.Distinct(expressions=[column]))
        if metric_type in {"sum", "avg"}:
            column = SemanticCompiler._metric_column(metric, alias, masked)
            constructor = exp.Sum if metric_type == "sum" else exp.Avg
            return constructor(this=column)
        if metric_type == "derived":
            expression_sql = metric.get("sql")
            if not isinstance(expression_sql, str):
                raise ModelValidationError(f"derived metric {metric.get('name')} requires SQL")
            expression = parse_one(expression_sql, read="duckdb")
            columns = list(expression.find_all(exp.Column))
            if not columns:
                raise ModelValidationError(
                    f"derived metric {metric.get('name')} must reference columns"
                )
            for column in columns:
                if column.name in masked:
                    raise PolicyViolation(
                        f"derived metric {metric.get('name')} uses a masked column"
                    )
                column.set("table", exp.to_identifier(alias))
            return expression
        raise ModelValidationError(f"unsupported aggregate metric type: {metric_type}")

    @staticmethod
    def metric_formula(metric: dict[str, Any], alias: str) -> str:
        if metric.get("type") == "locked_ratio":
            return f"{metric['numerator_sql']} / NULLIF({metric['denominator_sql']}, 0)"
        return SemanticCompiler._metric_expression(metric, alias, []).sql(dialect="duckdb")

    @staticmethod
    def _metric_column(metric: dict[str, Any], alias: str, masked: list[str]) -> exp.Expression:
        expression_sql = metric.get("sql")
        if not isinstance(expression_sql, str):
            raise ModelValidationError(f"metric {metric.get('name')} has no SQL expression")
        expression = parse_one(expression_sql, read="duckdb")
        columns = list(expression.find_all(exp.Column))
        if not columns:
            raise ModelValidationError(f"metric {metric.get('name')} must reference a column")
        for column in columns:
            if column.name in masked:
                return exp.Literal.string("***")
            column.set("table", exp.to_identifier(alias))
        return expression

    @staticmethod
    def _cohort_age(alias: str, model: dict[str, Any]) -> exp.Expression:
        cohort = model["model"]["cohorts"]
        age_unit = cohort.get("age_unit")
        if age_unit not in {"day", "week", "month", "quarter", "year"}:
            raise ModelValidationError("cohorts.age_unit is invalid")
        origin = cohort.get("origin_dimension")
        dimensions = {dimension["name"]: dimension for dimension in model.get("dimensions", [])}
        origin_sql = dimensions.get(origin, {}).get("sql")
        snapshot = model["model"].get("as_of_column")
        if not isinstance(origin_sql, str) or not isinstance(snapshot, str):
            raise ModelValidationError("cohort origin and snapshot columns are required")
        origin_expr = parse_one(origin_sql, read="duckdb")
        for column in origin_expr.find_all(exp.Column):
            column.set("table", exp.to_identifier(alias))
        return exp.Anonymous(
            this="DATEDIFF",
            expressions=[
                exp.Literal.string(age_unit),
                origin_expr,
                exp.column(snapshot, table=alias),
            ],
        )
