import hashlib
from typing import Any

import sqlglot
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlglot import exp
from sqlglot.errors import ParseError

from app.core.errors import ModelValidationError, SemanticBundleUnavailable
from app.semantic.loader import SemanticLoader

_EXPRESSION_NODES = (
    exp.Add,
    exp.Avg,
    exp.Column,
    exp.Count,
    exp.Distinct,
    exp.Div,
    exp.Identifier,
    exp.Literal,
    exp.Mul,
    exp.Neg,
    exp.Nullif,
    exp.Paren,
    exp.Star,
    exp.Sub,
    exp.Sum,
)


def tenant_bundle_path(tenant_id: str) -> str:
    return f"tenants/{hashlib.sha256(tenant_id.encode('utf-8')).hexdigest()}"


class TenantSemanticRegistry:
    def __init__(self, baseline: SemanticLoader, metadata_engine: AsyncEngine) -> None:
        self._baseline = baseline
        self._metadata_engine = metadata_engine
        self._loaded: dict[str, tuple[str, SemanticLoader]] = {}

    @property
    def baseline(self) -> SemanticLoader:
        return self._baseline

    async def bootstrap(self) -> None:
        async with self._metadata_engine.begin() as connection:
            await connection.execute(
                text(
                    """
                    INSERT INTO tenant_semantic_bundles (tenant_id, semantic_version)
                    SELECT id, :version FROM tenants
                    ON CONFLICT (tenant_id) DO NOTHING
                    """
                ),
                {"version": self._baseline.semantic_version},
            )
            await connection.execute(
                text(
                    """
                    UPDATE tenant_semantic_bundles SET semantic_version = :version
                    WHERE semantic_version IS NULL AND relative_path = '.' AND approval_id IS NULL
                    """
                ),
                {"version": self._baseline.semantic_version},
            )

    async def get(self, tenant_id: str) -> SemanticLoader:
        async with self._metadata_engine.connect() as connection:
            result = await connection.execute(
                text(
                    """
                    SELECT b.relative_path, b.semantic_version, b.approval_id,
                           a.status, a.artifact_type, a.artifact_digest,
                           a.maker_user_id, a.checker_user_id,
                           r.candidate_version, r.checked_head, r.checked_at, r.merge_commit,
                           r.activated_at
                    FROM tenant_semantic_bundles b
                    LEFT JOIN approval_requests a
                      ON a.id = b.approval_id AND a.tenant_id = b.tenant_id
                    LEFT JOIN semantic_releases r
                      ON r.approval_id = a.id AND r.tenant_id = b.tenant_id
                    WHERE b.tenant_id = :tenant
                    """
                ),
                {"tenant": tenant_id},
            )
            row = result.mappings().first()
        if row is None or not row["semantic_version"]:
            raise SemanticBundleUnavailable("Tenant semantic bundle is not provisioned")
        version = row["semantic_version"]
        relative_path = row["relative_path"]
        if relative_path == ".":
            if row["approval_id"] is not None or version != self._baseline.semantic_version:
                raise SemanticBundleUnavailable("Tenant baseline does not match its pinned version")
            return self._baseline
        if relative_path != tenant_bundle_path(tenant_id):
            raise SemanticBundleUnavailable("Tenant semantic bundle path is invalid")
        if (
            row["status"] != "approved"
            or row["artifact_type"] != "semantic_model"
            or row["artifact_digest"] != version.removeprefix("sha256:")
            or not row["checker_user_id"]
            or row["checker_user_id"] == row["maker_user_id"]
            or not version.startswith("sha256:")
            or row["candidate_version"] != version
            or not row["checked_head"]
            or row["checked_at"] is None
            or not row["merge_commit"]
            or row["activated_at"] is None
        ):
            raise SemanticBundleUnavailable("Tenant semantic bundle is not independently approved")
        cached = self._loaded.get(tenant_id)
        if cached is not None and cached[0] == version:
            return cached[1]
        bundle_root = self._baseline.root / relative_path
        if bundle_root.resolve() != bundle_root:
            raise SemanticBundleUnavailable("Tenant semantic bundle path resolves elsewhere")
        try:
            bundle = SemanticLoader(bundle_root).load()
            if bundle.semantic_version != version:
                raise ModelValidationError("semantic bundle content does not match approval")
            validate_tenant_bundle(self._baseline, bundle)
        except ModelValidationError as exc:
            raise SemanticBundleUnavailable(f"Tenant semantic bundle is invalid: {exc}") from exc
        self._loaded[tenant_id] = (version, bundle)
        return bundle


def validate_tenant_bundle(baseline: SemanticLoader, bundle: SemanticLoader) -> None:
    for model_name, model in bundle.models.items():
        if model_name not in baseline.models:
            raise ModelValidationError(f"{model_name}: model is not platform-approved")
        original = baseline.models[model_name]
        config, original_config = model["model"], original["model"]
        for field in (
            "sql_table",
            "data_source",
            "grain",
            "primary_key",
            "as_of_column",
            "security",
            "rollup_table",
            "rollup_dimensions",
            "rollup_grouping_columns",
            "rollup_additive_columns",
            "cohorts",
        ):
            if config.get(field) != original_config.get(field):
                raise ModelValidationError(f"{model_name}: platform-owned {field} cannot change")
        if model["joins"] != original["joins"]:
            raise ModelValidationError(f"{model_name}: platform-owned joins cannot change")
        approved_dimensions = {
            (dimension["sql"], dimension["type"]) for dimension in original["dimensions"]
        }
        if any(
            (dimension["sql"], dimension["type"]) not in approved_dimensions
            for dimension in model["dimensions"]
        ):
            raise ModelValidationError(f"{model_name}: dimension is not platform-approved")
        approved_columns = _approved_metric_columns(original["metrics"])
        masked_columns = set(original["security"].get("masked_columns", []))
        original_metrics = {metric["name"]: metric for metric in original["metrics"]}
        original_rollups = set(original_config.get("rollup_metrics", []))
        rollups = set(config.get("rollup_metrics", []))
        if not rollups.issubset(original_rollups):
            raise ModelValidationError(f"{model_name}: rollup metric is not platform-approved")
        for metric in model["metrics"]:
            if metric == original_metrics.get(metric["name"]):
                continue
            if metric["name"] in rollups:
                raise ModelValidationError(f"{model_name}: modified metric cannot use a rollup")
            if metric.get("type") not in {"sum", "avg", "count", "count_distinct", "derived"}:
                raise ModelValidationError(f"{model_name}: metric type is not permitted")
            _validate_metric_expression(
                model_name, metric.get("sql"), approved_columns - masked_columns
            )


def _approved_metric_columns(metrics: list[dict[str, Any]]) -> set[str]:
    columns: set[str] = set()
    for metric in metrics:
        for key in ("sql", "numerator_sql", "denominator_sql", "denominator_count_sql"):
            sql = metric.get(key)
            if isinstance(sql, str):
                try:
                    parsed = sqlglot.parse_one(sql, read="duckdb")
                except ParseError as exc:
                    raise ModelValidationError("platform metric expression is invalid") from exc
                if parsed is None:
                    raise ModelValidationError("platform metric expression is empty")
                columns.update(column.name for column in parsed.find_all(exp.Column))
    return columns


def _validate_metric_expression(model_name: str, sql: Any, approved_columns: set[str]) -> None:
    if not isinstance(sql, str):
        raise ModelValidationError(f"{model_name}: metric expression is required")
    try:
        expressions = sqlglot.parse(sql, read="duckdb")
    except ParseError as exc:
        raise ModelValidationError(f"{model_name}: metric expression is invalid") from exc
    if len(expressions) != 1 or expressions[0] is None:
        raise ModelValidationError(f"{model_name}: metric must have one expression")
    for node in expressions[0].walk():
        if not isinstance(node, _EXPRESSION_NODES):
            raise ModelValidationError(f"{model_name}: metric expression is not permitted")
        if isinstance(node, exp.Column) and (
            node.name not in approved_columns or node.table not in {"", model_name}
        ):
            raise ModelValidationError(f"{model_name}: metric column is not platform-approved")
        if isinstance(node, exp.Literal) and node.is_string:
            raise ModelValidationError(f"{model_name}: string literals are not permitted")
        if isinstance(node, exp.Star) and not isinstance(node.parent, exp.Count):
            raise ModelValidationError(f"{model_name}: wildcard is not permitted")
