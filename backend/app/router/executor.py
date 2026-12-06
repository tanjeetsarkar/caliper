import asyncio
import json
import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Protocol

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlglot import exp

from app.core.cancellation import CancellationObservation, warehouse_cancellation
from app.core.contracts import (
    MetricDefinition,
    Provenance,
    QueryData,
    QueryIntent,
    QueryResult,
    RatioParts,
    ResultColumn,
    SecurityContext,
)
from app.core.errors import ModelValidationError, SemanticBundleUnavailable
from app.core.protocols import WarehouseAdapter, WarehouseResolver
from app.router.cache_key import build_cache_key, sql_fingerprint
from app.router.memory_cache import InMemoryLRUCache, SingleFlight
from app.router.rollup_matcher import route_to_rollup
from app.semantic.compiler import SemanticCompiler
from app.semantic.guards import check_sample_size, grain_warnings
from app.semantic.loader import SemanticLoader

logger = logging.getLogger(__name__)


class FreshnessUnavailableError(RuntimeError):
    pass


class SemanticSource(Protocol):
    async def current(self) -> SemanticLoader: ...


Watermark = tuple[str, datetime, bool]
_TABLE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*){0,2}")


class QueryExecutor:
    def __init__(
        self,
        semantic: SemanticLoader | SemanticSource,
        warehouse: WarehouseAdapter | WarehouseResolver,
        metadata_engine: AsyncEngine,
    ) -> None:
        self._semantic = semantic
        self._warehouse = warehouse
        self._metadata_engine = metadata_engine
        self._compiler = SemanticCompiler()
        self._cache: InMemoryLRUCache[QueryResult] = InMemoryLRUCache()
        self._single_flight: SingleFlight[QueryResult] = SingleFlight()
        self._refresh_tasks: set[asyncio.Task[None]] = set()
        self._refresh_keys: set[str] = set()

    async def semantic(self) -> SemanticLoader:
        if isinstance(self._semantic, SemanticLoader):
            return self._semantic
        return await self._semantic.current()

    def with_semantic(self, semantic: SemanticLoader) -> "QueryExecutor":
        """A short-lived executor over another bundle (e.g. a draft preview), same warehouses."""
        return QueryExecutor(semantic, self._warehouse, self._metadata_engine)

    async def warehouse_for(
        self, semantic: SemanticLoader, model: dict[str, Any]
    ) -> WarehouseAdapter:
        if isinstance(self._warehouse, WarehouseAdapter):
            return self._warehouse
        source_name = model["model"].get("data_source")
        config = semantic.data_sources.get(source_name, {}) if source_name else {}
        return await self._warehouse.adapter_for(source_name, config)

    async def execute(
        self,
        intent: QueryIntent,
        context: SecurityContext,
        trace_id: str | None = None,
        *,
        preserve_decimal: bool = False,
        expected_semantic_version: str | None = None,
        cancellation: CancellationObservation | None = None,
    ) -> QueryResult:
        started = time.perf_counter()
        trace = trace_id or str(uuid.uuid4())
        request_id = intent.client_request_id or str(uuid.uuid4())
        semantic = await self.semantic()
        if expected_semantic_version is not None and (
            semantic.semantic_version != expected_semantic_version
        ):
            raise ModelValidationError("The semantic version changed; resubmit the request")
        model = semantic.get_model(intent.model)
        warehouse = await self.warehouse_for(semantic, model)
        watermark = await self._read_watermark(semantic, model, warehouse)
        generation, published_at, rollup_is_current = watermark or ("unknown", None, False)
        selected_model, served_via_rollup = route_to_rollup(model, intent)
        if served_via_rollup and not rollup_is_current:
            selected_model = model
            served_via_rollup = False

        compile_started = time.perf_counter()
        compiled = self._compiler.compile(selected_model, intent, context)
        compile_ms = (time.perf_counter() - compile_started) * 1000
        key = build_cache_key(
            dialect="duckdb",
            semantic_version=semantic.semantic_version,
            intent=intent,
            context=context,
            sql=compiled.sql,
            parameters=compiled.parameters,
            freshness_generation="",
        )
        if preserve_decimal:
            key = f"{key}:preserve-decimal"

        cancellation = cancellation or CancellationObservation()

        async def run_query() -> QueryResult:
            warehouse_started = time.perf_counter()
            observation_token = warehouse_cancellation.set(cancellation)
            try:
                rows = await warehouse.execute_cancellable(compiled.sql, compiled.parameters)
            finally:
                warehouse_cancellation.reset(observation_token)
            warehouse_ms = (time.perf_counter() - warehouse_started) * 1000
            current = await self._read_watermark(semantic, model, warehouse)
            current_generation, _, current_rollup = current or ("unknown", None, False)
            if current_generation != generation or (served_via_rollup and not current_rollup):
                raise FreshnessUnavailableError("data changed during query execution; retry")
            query_data = self._shape_data(
                model,
                intent,
                rows,
                preserve_decimal=preserve_decimal,
            )
            warnings = grain_warnings(model, intent)
            for metric_name in intent.metrics:
                metric = self._metric(model, metric_name)
                count_column = f"__n_{metric_name}"
                warnings.extend(check_sample_size(metric, rows, count_column))
            fresh = self._within_freshness_target(model, published_at)
            provenance = Provenance(
                certification_tier=model["model"].get("tier", "sandbox"),
                semantic_version=semantic.semantic_version,
                model_owner=model["model"]["owner"],
                as_of_date_applied=intent.as_of_date,
                data_freshness_at=published_at,
                freshness_generation=generation,
                freshness_status=(
                    "unknown" if published_at is None else "fresh" if fresh else "stale"
                ),
                cache_status="miss",
                served_via_rollup=served_via_rollup,
                execution_ms=warehouse_ms,
                applied_security_policies=self._active_policies(model, context),
                masked_columns_active=compiled.masked_columns,
                metric_definitions=[
                    self._metric_definition(self._metric(model, name), intent.model)
                    for name in intent.metrics
                ],
                compiled_sql_hash=sql_fingerprint(compiled.sql),
            )
            state = "data_present" if rows else "true_zero_empty"
            if rows and published_at is not None and not fresh:
                state = "syncing_stale"
            return QueryResult(
                request_id=request_id,
                trace_id=trace,
                state_classification=state,
                data=query_data,
                ux_warnings=warnings,
                provenance=provenance,
            )

        async def verify_job_version() -> None:
            if expected_semantic_version is not None and (
                (await self.semantic()).semantic_version != expected_semantic_version
            ):
                raise ModelValidationError(
                    "The semantic version changed; resubmit the request"
                )

        cached = await self._cache.get(key)
        if cached is not None:
            cache_is_fresh = cached.provenance.freshness_generation == generation and (
                cached.provenance.freshness_status == "unknown"
                or (
                    self._within_freshness_target(model, published_at)
                    and cached.provenance.freshness_status == "fresh"
                )
            )
            if cache_is_fresh:
                result = self._with_request_identity(cached, request_id, trace, "hit_fresh")
                await verify_job_version()
                await self._audit(
                    result,
                    intent,
                    context,
                    compile_ms,
                    0,
                    (time.perf_counter() - started) * 1000,
                )
                return result
            if intent.execution_options.allow_stale_cache:
                stale = cached.model_copy(
                    update={
                        "state_classification": "syncing_stale",
                        "provenance": cached.provenance.model_copy(
                            update={"freshness_status": "stale", "cache_status": "hit_stale"}
                        ),
                    }
                )
                result = self._with_request_identity(stale, request_id, trace, "hit_stale")
                await verify_job_version()
                self._schedule_refresh(
                    f"{key}:{generation}",
                    key,
                    run_query,
                    intent.execution_options.timeout_ms / 1000,
                )
                await self._audit(
                    result,
                    intent,
                    context,
                    compile_ms,
                    0,
                    (time.perf_counter() - started) * 1000,
                )
                return result

        result, coalesced = await asyncio.wait_for(
            self._single_flight.run(f"{key}:{generation}", run_query, cancellation=cancellation),
            timeout=intent.execution_options.timeout_ms / 1000,
        )
        status = "coalesced" if coalesced else "miss"
        result = self._with_request_identity(result, request_id, trace, status)
        await verify_job_version()
        if result.provenance.freshness_status != "stale":
            await self._cache.set(key, result, ttl_seconds=60)
        await self._audit(
            result,
            intent,
            context,
            compile_ms,
            result.provenance.execution_ms,
            (time.perf_counter() - started) * 1000,
        )
        return result

    def _schedule_refresh(
        self,
        flight_key: str,
        cache_key: str,
        operation: Callable[[], Awaitable[QueryResult]],
        timeout_seconds: float,
    ) -> None:
        if flight_key in self._refresh_keys:
            return
        self._refresh_keys.add(flight_key)

        async def refresh() -> None:
            result, _ = await asyncio.wait_for(
                self._single_flight.run(flight_key, operation), timeout=timeout_seconds
            )
            if result.provenance.freshness_status == "fresh":
                await self._cache.set(cache_key, result, ttl_seconds=60)

        task = asyncio.create_task(refresh())
        self._refresh_tasks.add(task)

        def finish(completed: asyncio.Task[None]) -> None:
            self._refresh_tasks.discard(completed)
            self._refresh_keys.discard(flight_key)
            if not completed.cancelled() and completed.exception() is not None:
                logger.error("Stale cache refresh failed: %s", completed.exception())

        task.add_done_callback(finish)

    async def close(self) -> None:
        tasks = tuple(self._refresh_tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    @staticmethod
    def _within_freshness_target(model: dict[str, Any], published_at: datetime | None) -> bool:
        if published_at is None:
            return False
        limit = model["model"].get("freshness", {}).get("max_staleness_minutes", 1440) * 60
        return bool((datetime.now(UTC) - published_at).total_seconds() <= limit)

    async def _read_watermark(
        self, semantic: SemanticLoader, model: dict[str, Any], warehouse: WarehouseAdapter
    ) -> Watermark | None:
        """Read the ingestion watermark, or ``None`` when the data source has none configured."""
        source_name = model["model"].get("data_source")
        config = semantic.data_sources.get(source_name, {}) if source_name else {}
        table = config.get("watermark_table")
        if not table:
            return None
        source_table = model["model"]["sql_table"]
        if not isinstance(table, str) or not _TABLE_NAME.fullmatch(table):
            raise FreshnessUnavailableError(f"invalid watermark_table for {source_name}")
        query = (
            exp.select("generation", "published_at", "rollup_table", "rollup_generation")
            .from_(exp.to_table(table))
            .where(exp.column("source_table").eq(exp.Placeholder(this="source_table")))
            .sql(dialect="duckdb")
        )
        try:
            rows = await warehouse.execute_cancellable(query, {"source_table": source_table})
        except Exception as exc:  # noqa: BLE001 - any adapter failure means "unknown freshness"
            raise FreshnessUnavailableError(
                f"cannot read freshness watermark for {source_table}"
            ) from exc
        row = rows[0] if rows else None
        if row is None or not row.get("generation") or not isinstance(
            row.get("published_at"), datetime
        ):
            raise FreshnessUnavailableError(f"freshness watermark missing for {source_table}")
        published_value: datetime = row["published_at"]
        published_at = (
            published_value.replace(tzinfo=UTC)
            if published_value.tzinfo is None
            else published_value
        )
        if published_at > datetime.now(UTC):
            raise FreshnessUnavailableError(
                f"freshness watermark for {source_table} is in the future"
            )
        rollup = model["model"].get("rollup_table")
        is_current = bool(
            rollup
            and row.get("rollup_table") == rollup
            and row.get("rollup_generation") == row["generation"]
        )
        return str(row["generation"]), published_at, is_current

    @staticmethod
    def _metric(model: dict[str, Any], name: str) -> dict[str, Any]:
        candidates: object = model.get("metrics", [])
        if isinstance(candidates, list):
            for candidate in candidates:
                if isinstance(candidate, dict) and candidate.get("name") == name:
                    return {str(key): value for key, value in candidate.items()}
        raise ModelValidationError(f"unknown metric: {name}")

    def _shape_data(
        self,
        model: dict[str, Any],
        intent: QueryIntent,
        rows: list[dict[str, Any]],
        *,
        preserve_decimal: bool = False,
    ) -> QueryData:
        metric_names = list(intent.metrics)
        column_names = [dimension.name for dimension in intent.dimensions]
        column_names.extend(metric_names)
        for name in metric_names:
            metric = self._metric(model, name)
            if metric.get("type") == "locked_ratio":
                column_names.extend((f"__num_{name}", f"__den_{name}", f"__n_{name}"))
            if intent.comparison.enabled:
                column_names.extend(
                    (f"__previous_{name}", f"__delta_{name}", f"__change_pct_{name}")
                )
        schema: list[ResultColumn] = []
        dimension_specs = {item["name"]: item for item in model.get("dimensions", [])}
        for name in column_names:
            if name in {dimension.name for dimension in intent.dimensions}:
                dimension = dimension_specs.get(name, {})
                column_type = (
                    "integer" if name == "__cohort_age__" else dimension.get("type", "string")
                )
                schema.append(
                    ResultColumn(name=name, type=column_type, label=dimension.get("label"))
                )
                continue
            metric_name = next(
                (
                    candidate
                    for candidate in metric_names
                    if name == candidate
                    or name
                    in {
                        f"__num_{candidate}",
                        f"__den_{candidate}",
                        f"__n_{candidate}",
                    }
                ),
                None,
            )
            metric = self._metric(model, metric_name) if metric_name else {}
            ratio_parts = None
            if metric.get("type") == "locked_ratio" and name == metric_name:
                ratio_parts = RatioParts(
                    numerator_col=f"__num_{metric_name}",
                    denominator_col=f"__den_{metric_name}",
                    sample_size_col=f"__n_{metric_name}",
                    min_sample_size_threshold=metric.get("min_sample_size_threshold"),
                )
            schema.append(
                ResultColumn(
                    name=name,
                    type="number" if name != f"__n_{metric_name}" else "integer",
                    label=metric.get("label", name),
                    direction=metric.get("direction"),
                    ratio_parts=ratio_parts,
                )
            )
        columns = {
            name: [_json_value(row.get(name), preserve_decimal=preserve_decimal) for row in rows]
            for name in column_names
        }
        return QueryData.model_validate(
            {
                "schema": schema,
                "columns": columns,
                "row_count": len(rows),
                "truncated": len(rows) == intent.limit,
            }
        )

    @staticmethod
    def _metric_definition(metric: dict[str, Any], model_name: str) -> MetricDefinition:
        terminology = metric.get("terminology", {})
        return MetricDefinition(
            name=metric["name"],
            label=metric.get("label", metric["name"]),
            stakeholder_summary=terminology.get("stakeholder", "Definition unavailable."),
            analyst_guidance=terminology.get("analyst"),
            formula_human=SemanticCompiler.metric_formula(metric, model_name),
            glossary_refs=terminology.get("glossary_refs", []),
        )

    @staticmethod
    def _active_policies(model: dict[str, Any], context: SecurityContext) -> list[str]:
        policies = model.get("security", {}).get("rls_policies", [])
        return [
            policy["name"]
            for policy in policies
            if policy.get("name") == "tenant_boundary"
            or "*" in policy.get("applies_to_roles", [])
            or context.roles.intersection(policy.get("applies_to_roles", []))
        ]

    @staticmethod
    def _with_request_identity(
        result: QueryResult, request_id: str, trace_id: str, cache_status: str
    ) -> QueryResult:
        return result.model_copy(
            update={
                "request_id": request_id,
                "trace_id": trace_id,
                "provenance": result.provenance.model_copy(update={"cache_status": cache_status}),
            }
        )

    async def _audit(
        self,
        result: QueryResult,
        intent: QueryIntent,
        context: SecurityContext,
        compile_ms: float,
        warehouse_ms: float,
        total_ms: float,
    ) -> None:
        details = {
            "compiled_sql_hash": result.provenance.compiled_sql_hash,
            "masked_columns_active": result.provenance.masked_columns_active,
            "freshness_status": result.provenance.freshness_status,
            "freshness_generation": result.provenance.freshness_generation,
            "freshness_at": (
                result.provenance.data_freshness_at.isoformat()
                if result.provenance.data_freshness_at
                else None
            ),
        }
        async with self._metadata_engine.begin() as connection:
            await connection.execute(
                text(
                    """
                    INSERT INTO query_audit_logs
                    (id, trace_id, tenant_id, subject_id, source_surface, model_name,
                     semantic_version, as_of_date, request_id, cache_status,
                     served_via_rollup, status, compile_ms, warehouse_ms, total_ms,
                     rows_returned, details)
                    VALUES
                    (:id, :trace_id, :tenant_id, :subject_id, :source_surface, :model_name,
                     :semantic_version, :as_of_date, :request_id, :cache_status,
                     :served_via_rollup, :status, :compile_ms, :warehouse_ms, :total_ms,
                     :rows_returned, CAST(:details AS JSONB))
                    """
                ),
                {
                    "id": uuid.uuid4(),
                    "trace_id": result.trace_id,
                    "tenant_id": context.tenant_id,
                    "subject_id": context.subject,
                    "source_surface": intent.source_surface,
                    "model_name": intent.model,
                    "semantic_version": result.provenance.semantic_version,
                    "as_of_date": intent.as_of_date,
                    "request_id": result.request_id,
                    "cache_status": result.provenance.cache_status,
                    "served_via_rollup": result.provenance.served_via_rollup,
                    "status": "completed",
                    "compile_ms": round(compile_ms),
                    "warehouse_ms": round(warehouse_ms),
                    "total_ms": round(total_ms),
                    "rows_returned": result.data.row_count,
                    "details": json.dumps(details),
                },
            )

    async def record_failure(
        self,
        intent: QueryIntent,
        context: SecurityContext,
        trace_id: str,
        status: str,
        message: str,
        total_ms: float,
    ) -> None:
        try:
            semantic_version = (await self.semantic()).semantic_version
        except SemanticBundleUnavailable as exc:
            logger.warning("Cannot resolve semantic version for failed query: %s", exc)
            semantic_version = "unavailable"
        async with self._metadata_engine.begin() as connection:
            await connection.execute(
                text(
                    """
                    INSERT INTO query_audit_logs
                    (id, trace_id, tenant_id, subject_id, source_surface, model_name,
                     semantic_version, as_of_date, request_id, cache_status,
                     served_via_rollup, status, compile_ms, warehouse_ms, total_ms,
                     rows_returned, details)
                    VALUES
                    (:id, :trace_id, :tenant_id, :subject_id, :source_surface, :model_name,
                     :semantic_version, :as_of_date, :request_id, 'miss', FALSE, :status,
                      0, 0, :total_ms, 0, CAST(:details AS JSONB))
                    """
                ),
                {
                    "id": uuid.uuid4(),
                    "trace_id": trace_id,
                    "tenant_id": context.tenant_id,
                    "subject_id": context.subject,
                    "source_surface": intent.source_surface,
                    "model_name": intent.model,
                    "semantic_version": semantic_version,
                    "as_of_date": intent.as_of_date,
                    "request_id": intent.client_request_id or trace_id,
                    "status": status,
                    "total_ms": round(total_ms),
                    "details": json.dumps(
                        {
                            "error": message[:2000],
                            "timing_unavailable": ["compile_ms", "warehouse_ms"],
                        }
                    ),
                },
            )


def _json_value(value: Any, *, preserve_decimal: bool = False) -> Any:
    if isinstance(value, Decimal):
        return str(value) if preserve_decimal else float(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value
