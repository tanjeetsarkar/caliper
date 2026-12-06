import asyncio
import base64
import binascii
import copy
import csv
import difflib
import hashlib
import hmac
import io
import json
import logging
import re
import secrets
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import asyncpg
import duckdb
import yaml
from fastapi import APIRouter, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field, SecretStr, ValidationError, field_validator, model_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlglot import exp, parse_one
from sqlglot.errors import ParseError

from app.api.dependencies import require_scope, security_context_dependency
from app.core.contracts import QueryIntent, QueryJob, QueryResult, SecurityContext
from app.core.errors import (
    ModelValidationError,
    PolicyViolation,
    UnknownSemanticFieldError,
)
from app.router.executor import FreshnessUnavailableError, QueryExecutor
from app.router.job_queue import PostgresJobQueue
from app.semantic.canary import run_security_canaries
from app.semantic.loader import SemanticLoader, semantic_version_for_files
from app.semantic.registry import tenant_bundle_path, validate_tenant_bundle
from app.semantic.rls import build_rls_predicates, masked_column_names

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["phase4"])
_GITHUB_API_ORIGIN = "https://api.github.com"
_DECISION_ROLES = {"compliance_checker", "semantic_steward"}
_MAX_FROZEN_RESULT_BYTES = 1_000_000
_EVENT_TYPES = {
    "dashboard_view",
    "insight",
    "spinner_abandonment",
    "session_closed",
    "tile_view",
}


class DraftCreate(BaseModel):
    model: str = Field(min_length=1, max_length=128)
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{1,62}$")
    label: str = Field(min_length=1, max_length=128)
    source_metric: str = Field(min_length=1, max_length=128)
    aggregation: Literal["sum", "avg", "ratio"]
    denominator_metric: str | None = Field(default=None, min_length=1, max_length=128)
    owner: str = Field(min_length=1, max_length=128)
    stakeholder_summary: str = Field(min_length=1, max_length=1000)
    analyst_guidance: str = Field(min_length=1, max_length=1000)
    glossary_refs: list[str] = Field(min_length=1, max_length=12)

    @model_validator(mode="after")
    def validate_denominator(self) -> "DraftCreate":
        if (self.aggregation == "ratio") != (self.denominator_metric is not None):
            raise ValueError("A denominator metric is required only for ratios")
        return self


class DraftPreview(BaseModel):
    intent: QueryIntent


class DraftProposal(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class ApprovalDecision(BaseModel):
    decision: Literal["approved", "rejected"]
    note: str = Field(min_length=1, max_length=2000)


class SnapshotCreate(BaseModel):
    intent: QueryIntent


class ReconciliationCreate(BaseModel):
    intent: QueryIntent
    metric_name: str = Field(min_length=1, max_length=128)
    legacy_source_label: str = Field(min_length=1, max_length=256)
    period_label: str = Field(min_length=1, max_length=128)
    legacy_timezone: str = Field(default="UTC", min_length=1, max_length=64)
    legacy_value: Decimal = Field(allow_inf_nan=False, max_digits=38, decimal_places=12)

    @field_validator("legacy_timezone")
    @classmethod
    def validate_legacy_timezone(cls, value: str) -> str:
        try:
            ZoneInfo(value)
        except ZoneInfoNotFoundError as exc:
            raise ValueError(f"unknown legacy time zone: {value}") from exc
        return value


class ReconciliationDecision(BaseModel):
    note: str = Field(min_length=1, max_length=2000)


class ProductEvent(BaseModel):
    event_type: Literal[
        "dashboard_view", "insight", "spinner_abandonment", "session_closed", "tile_view"
    ]
    model_name: str | None = Field(default=None, max_length=128)
    duration_ms: int | None = Field(default=None, ge=0, le=86_400_000)
    dashboard_id: uuid.UUID | None = None
    session_id: uuid.UUID | None = None
    insight_kind: Literal["dwell", "drilldown", "annotation"] | None = None
    tile_id: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    spinner_active: bool | None = None

    @model_validator(mode="after")
    def validate_session_event(self) -> "ProductEvent":
        if (self.dashboard_id is None) != (self.session_id is None):
            raise ValueError("dashboard_id and session_id must be provided together")
        if self.event_type in {"session_closed", "tile_view"} and self.session_id is None:
            raise ValueError("This event requires a dashboard session")
        if self.event_type == "insight" and self.session_id is not None:
            if self.insight_kind is None or self.duration_ms is None:
                raise ValueError("Session insights require a kind and duration")
            if self.insight_kind == "dwell" and self.duration_ms < 10_000:
                raise ValueError("Dwell insights require at least ten seconds")
        elif self.insight_kind is not None:
            raise ValueError("insight_kind is only valid for a session insight")
        if (self.event_type == "tile_view") != (self.tile_id is not None):
            raise ValueError("tile_id is required only for tile views")
        if (self.event_type == "session_closed") != (self.spinner_active is not None):
            raise ValueError("spinner_active is required only for session close events")
        return self


class TileInventoryItem(BaseModel):
    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,63}$")
    model: str = Field(min_length=1, max_length=128)
    metrics: list[str] = Field(min_length=1, max_length=25)


def _tile_inventory(definition: Any) -> list[TileInventoryItem] | None:
    if not isinstance(definition, dict) or not isinstance(definition.get("tiles"), list):
        return None
    try:
        tiles = [TileInventoryItem.model_validate(item) for item in definition["tiles"]]
    except ValidationError:
        return None
    if len(tiles) > 100 or len({tile.id for tile in tiles}) != len(tiles):
        return None
    return tiles


class SpreadsheetRefresh(BaseModel):
    code: SecretStr


def _json(data: Any) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), default=_json_default)


def _json_default(value: Any) -> str:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    raise TypeError(f"unsupported JSON value: {type(value).__name__}")


def _digest(data: Any) -> str:
    return hashlib.sha256(_json(data).encode()).hexdigest()


def _reconciliation_security_fingerprint(
    model: dict[str, Any], context: SecurityContext
) -> str:
    predicates, parameters = build_rls_predicates(model, context)
    return _digest(
        {
            "roles": sorted(context.roles - _DECISION_ROLES),
            "allowed_org_units": sorted(context.allowed_org_units),
            "unmask_allowed": context.can_unmask_pii,
            "predicates": [predicate.sql(dialect="duckdb") for predicate in predicates],
            "parameters": parameters,
            "masked_columns": sorted(masked_column_names(model, context)),
        }
    )


def _can_read_reconciliation(
    row: dict[str, Any], semantic: SemanticLoader, context: SecurityContext
) -> bool:
    result = row.get("result")
    security = result.get("security") if isinstance(result, dict) else None
    if not isinstance(security, dict):
        return False
    is_owner = security.get("subject") == context.subject
    is_reviewer = bool(
        context.roles.intersection(_DECISION_ROLES) and "reconciliation:decide" in context.scopes
    )
    if not is_owner and not is_reviewer:
        return False
    model = semantic.models.get(row["model_name"])
    return bool(
        model
        and security.get("fingerprint") == _reconciliation_security_fingerprint(model, context)
    )


def _five_business_day_deadline(created_at: datetime) -> datetime:
    deadline = created_at
    business_days = 0
    while business_days < 5:
        deadline += timedelta(days=1)
        if deadline.weekday() < 5:
            business_days += 1
    return deadline


def _semantic_model(semantic: SemanticLoader, model_name: str) -> dict[str, Any]:
    try:
        return semantic.get_model(model_name)
    except ModelValidationError as exc:
        raise HTTPException(status_code=404, detail="Semantic model not found") from exc


def _model_document(semantic: SemanticLoader, model_name: str) -> dict[str, Any]:
    try:
        return copy.deepcopy(semantic.documents[model_name])
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Semantic model source not found") from exc


def _make_metric(semantic: SemanticLoader, payload: DraftCreate) -> dict[str, Any]:
    model = _semantic_model(semantic, payload.model)
    metrics = {metric["name"]: metric for metric in model.get("metrics", [])}
    if payload.name in metrics:
        raise HTTPException(status_code=409, detail="Metric name already exists in the model")
    masked = set(model.get("security", {}).get("masked_columns", []))

    def source_field(name: str, allowed_types: set[str]) -> tuple[dict[str, Any], exp.Column]:
        source = metrics.get(name)
        if source is None or source.get("type") not in allowed_types:
            raise HTTPException(status_code=422, detail="Draft source metric is not supported")
        try:
            expression = parse_one(source["sql"], read="duckdb")
        except (KeyError, ValueError, ParseError) as exc:
            raise HTTPException(
                status_code=422, detail="Source metric is not a simple field"
            ) from exc
        if not isinstance(expression, exp.Column):
            raise HTTPException(status_code=422, detail="Source metric is not a simple field")
        if expression.name in masked:
            raise HTTPException(status_code=403, detail="Masked fields cannot be drafted")
        return source, expression

    source_types = {"sum", "avg", "count", "count_distinct"}
    allowed = source_types if payload.aggregation == "ratio" else {"sum", "avg"}
    source, expression = source_field(payload.source_metric, allowed)
    glossary_ids = {term["id"] for term in semantic.glossary["terms"]}
    if set(payload.glossary_refs) - glossary_ids:
        raise HTTPException(status_code=422, detail="Draft references an unknown glossary term")

    def aggregate(metric: dict[str, Any], column: exp.Column) -> str:
        column_sql = column.sql(dialect="duckdb")
        if metric["type"] == "count_distinct":
            return f"COUNT(DISTINCT {column_sql})"
        return f"{metric['type'].upper()}({column_sql})"

    if payload.aggregation == "ratio":
        if payload.denominator_metric is None:
            raise HTTPException(status_code=422, detail="A ratio requires a denominator metric")
        denominator, denominator_expression = source_field(payload.denominator_metric, source_types)
        numerator_sql = aggregate(source, expression)
        denominator_sql = aggregate(denominator, denominator_expression)
        sql = f"1.0 * {numerator_sql} / NULLIF({denominator_sql}, 0)"
    else:
        sql = f"{payload.aggregation.upper()}({expression.sql(dialect='duckdb')})"
    return {
        "name": payload.name,
        "label": payload.label,
        "type": "derived",
        "sql": sql,
        "direction": None if payload.aggregation == "ratio" else source.get("direction"),
        "owner": payload.owner,
        "terminology": {
            "glossary_refs": payload.glossary_refs,
            "stakeholder": payload.stakeholder_summary,
            "analyst": payload.analyst_guidance,
        },
    }


async def _record_event(
    request: Request,
    context: SecurityContext,
    event_type: str,
    *,
    model_name: str | None = None,
    source_surface: str = "api",
    duration_ms: int | None = None,
    attributes: dict[str, Any] | None = None,
    idempotent: bool = False,
) -> bool:
    async with request.app.state.metadata_engine.begin() as connection:
        result = await connection.execute(
            text(
                """
                INSERT INTO product_events
                    (id, tenant_id, subject_id, event_type, model_name, source_surface,
                     duration_ms, attributes)
                VALUES (:id, :tenant, :subject, :event, :model, :surface, :duration,
                        CAST(:attributes AS JSONB))
                """
                + (" ON CONFLICT DO NOTHING" if idempotent else "")
            ),
            {
                "id": uuid.uuid4(),
                "tenant": context.tenant_id,
                "subject": context.subject,
                "event": event_type,
                "model": model_name,
                "surface": source_surface,
                "duration": duration_ms,
                "attributes": _json(attributes or {}),
            },
        )
        return bool(result.rowcount)


async def _execute(
    request: Request,
    intent: QueryIntent,
    context: SecurityContext,
    source_surface: str,
    *,
    preserve_decimal: bool = False,
    expected_semantic_version: str | None = None,
) -> Any:
    require_scope(context, "query:execute")
    intent = intent.model_copy(
        update={
            "client_request_id": str(uuid.uuid4()),
            "execution_options": intent.execution_options.model_copy(
                update={"allow_stale_cache": False, "priority": "interactive"}
            ),
            "source_surface": source_surface,
        }
    )
    executor: QueryExecutor = request.app.state.query_executor
    try:
        return await executor.execute(
            intent,
            context,
            preserve_decimal=preserve_decimal,
            expected_semantic_version=expected_semantic_version,
        )
    except PolicyViolation as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (ModelValidationError, UnknownSemanticFieldError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail="Query timed out") from exc
    except FreshnessUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="Query audit persistence failed") from exc
    except (duckdb.Error, asyncpg.PostgresError) as exc:
        raise HTTPException(status_code=503, detail="Warehouse query failed") from exc


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(
        self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str
    ) -> None:
        return None


def _github_request(
    token: str,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
) -> Any:
    request = urllib.request.Request(
        f"{_GITHUB_API_ORIGIN}{path}",
        data=None if body is None else _json(body).encode(),
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
            "User-Agent": "Caliper",
        },
        method=method,
    )
    try:
        with urllib.request.build_opener(_NoRedirect()).open(request, timeout=15) as response:
            payload = response.read()
            return json.loads(payload) if payload else None
    except urllib.error.HTTPError as exc:
        detail = exc.read(2048).decode(errors="replace")
        raise RuntimeError(f"GitHub API returned HTTP {exc.code}: {detail}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError("GitHub API request failed") from exc


def _github_propose(
    token: str,
    repository: str,
    base_branch: str,
    tenant_path: str,
    draft_id: str,
    title: str,
    files: dict[str, bytes],
) -> str:
    owner, _ = repository.split("/", maxsplit=1)
    escaped_base = urllib.parse.quote(base_branch, safe="")
    branch = f"caliper/metric-draft-{draft_id}"
    pulls_path = f"/repos/{repository}/pulls?state=open&head={owner}:{branch}"
    open_pulls = _github_request(token, "GET", pulls_path)
    if isinstance(open_pulls, list) and open_pulls:
        return _pull_request_url(open_pulls[0])
    base_ref = _github_request(token, "GET", f"/repos/{repository}/git/ref/heads/{escaped_base}")
    try:
        _github_request(
            token,
            "POST",
            f"/repos/{repository}/git/refs",
            {"ref": f"refs/heads/{branch}", "sha": base_ref["object"]["sha"]},
        )
    except RuntimeError as exc:
        if "HTTP 422" not in str(exc):
            raise
        existing_ref = _github_request(token, "GET", f"/repos/{repository}/git/ref/heads/{branch}")
        if not existing_ref.get("object", {}).get("sha"):
            raise RuntimeError("GitHub branch exists but could not be verified") from exc
    for relative_path, content in sorted(files.items()):
        path = f"{tenant_path.rstrip('/')}/{relative_path}"
        file_path = urllib.parse.quote(path, safe="/")
        file_endpoint = f"/repos/{repository}/contents/{file_path}"
        file_sha = None
        try:
            existing = _github_request(
                token, "GET", f"{file_endpoint}?ref={urllib.parse.quote(branch, safe='')}"
            )
            file_sha = existing.get("sha")
            if existing.get("encoding") == "base64" and base64.b64decode(
                existing.get("content", "")
            ) == content:
                continue
        except RuntimeError as exc:
            if "HTTP 404" not in str(exc):
                raise
        put_body: dict[str, Any] = {
            "message": f"Propose metric: {title}",
            "content": base64.b64encode(content).decode(),
            "branch": branch,
        }
        if file_sha:
            put_body["sha"] = file_sha
        _github_request(token, "PUT", file_endpoint, put_body)
    try:
        pull = _github_request(
            token,
            "POST",
            f"/repos/{repository}/pulls",
            {
                "title": title,
                "head": branch,
                "base": base_branch,
                "body": "Proposed from Caliper's governed metric draft studio.",
            },
        )
    except RuntimeError as exc:
        if "HTTP 422" not in str(exc):
            raise
        open_pulls = _github_request(token, "GET", pulls_path)
        if not isinstance(open_pulls, list) or not open_pulls:
            raise RuntimeError(
                "GitHub rejected the pull request without an existing match"
            ) from exc
        pull = open_pulls[0]
    return _pull_request_url(pull)


def _pull_request_url(pull: Any) -> str:
    url = pull.get("html_url") if isinstance(pull, dict) else None
    if not isinstance(url, str):
        raise RuntimeError("GitHub response did not include a pull request URL")
    return url


def _yaml_for_draft(semantic: SemanticLoader, draft: dict[str, Any]) -> str:
    document = _model_document(semantic, draft["model_name"])
    definitions = draft["definition"]
    metric = {
        "name": definitions["name"],
        "label": definitions["label"],
        "type": "derived",
        "sql": definitions["sql"],
        "direction": definitions.get("direction"),
        "owner": definitions.get("owner"),
        "terminology": definitions["terminology"],
    }
    if any(item.get("name") == metric["name"] for item in document["model"].get("metrics", [])):
        raise HTTPException(status_code=409, detail="Metric name already exists in the model")
    document["model"].setdefault("metrics", []).append(metric)
    try:
        yaml_text = yaml.safe_dump(document, sort_keys=False, allow_unicode=False)
        with tempfile.TemporaryDirectory(prefix="caliper-draft-") as directory:
            temporary_root = Path(directory)
            model_dir = temporary_root / "models"
            model_dir.mkdir()
            (model_dir / "draft.yaml").write_text(yaml_text, encoding="utf-8")
            for name in ("glossary.yaml", "project.yaml"):
                if name in semantic.source_files:
                    (temporary_root / name).write_bytes(semantic.source_files[name])
            SemanticLoader(temporary_root).load()
        return yaml_text
    except (OSError, yaml.YAMLError) as exc:
        raise HTTPException(status_code=500, detail="Could not validate draft YAML") from exc
    except ModelValidationError as exc:
        raise HTTPException(status_code=422, detail=f"Draft YAML is invalid: {exc}") from exc


def _decode_release_files(encoded: Any) -> dict[str, bytes]:
    if not isinstance(encoded, dict) or not encoded or len(encoded) > 100:
        raise HTTPException(status_code=409, detail="Semantic release files are invalid")
    files: dict[str, bytes] = {}
    try:
        for name, value in encoded.items():
            if (
                not isinstance(name, str)
                or not re.fullmatch(
                    r"(?:project\.yaml|glossary\.yaml|models/[A-Za-z0-9._-]+\.yaml)", name
                )
                or not isinstance(value, str)
            ):
                raise ValueError("invalid release file")
            files[name] = base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise HTTPException(status_code=409, detail="Semantic release files are invalid") from exc
    if sum(map(len, files.values())) > 2_000_000 or "glossary.yaml" not in files:
        raise HTTPException(status_code=409, detail="Semantic release files are invalid")
    return files


@router.post("/drafts", status_code=201)
async def create_draft(
    payload: DraftCreate,
    request: Request,
    context: SecurityContext = security_context_dependency,
) -> dict[str, Any]:
    require_scope(context, "metric_draft:create")
    semantic = await request.app.state.query_executor.semantic_for_tenant(context.tenant_id)
    metric = _make_metric(semantic, payload)
    draft_id = uuid.uuid4()
    definition = {
        **metric,
        "source_metric": payload.source_metric,
        "aggregation": payload.aggregation,
        "denominator_metric": payload.denominator_metric,
        "sql": metric["sql"],
    }
    try:
        async with request.app.state.metadata_engine.begin() as connection:
            await connection.execute(
                text(
                    """
                    INSERT INTO metric_drafts
                        (id, tenant_id, owner_id, model_name, metric_name, definition)
                    VALUES (:id, :tenant, :owner, :model, :name, CAST(:definition AS JSONB))
                    """
                ),
                {
                    "id": draft_id,
                    "tenant": context.tenant_id,
                    "owner": context.subject,
                    "model": payload.model,
                    "name": payload.name,
                    "definition": _json(definition),
                },
            )
    except IntegrityError as exc:
        raise HTTPException(
            status_code=409,
            detail="A draft already uses this metric name in the selected model",
        ) from exc
    await _record_event(request, context, "draft_created", model_name=payload.model)
    return {
        "id": str(draft_id),
        "model": payload.model,
        "name": payload.name,
        "definition": definition,
        "status": "draft",
    }


@router.get("/drafts")
async def list_drafts(
    request: Request,
    context: SecurityContext = security_context_dependency,
) -> list[dict[str, Any]]:
    require_scope(context, "metric_draft:read")
    async with request.app.state.metadata_engine.connect() as connection:
        rows = await connection.execute(
            text(
                """
                SELECT id, owner_id, model_name, metric_name, definition, status,
                       provider_key, provider_url, created_at, updated_at
                FROM metric_drafts
                WHERE tenant_id=:tenant AND owner_id=:owner
                ORDER BY updated_at DESC
                """
            ),
            {"tenant": context.tenant_id, "owner": context.subject},
        )
        return [
            {
                "id": str(row["id"]),
                "model": row["model_name"],
                "name": row["metric_name"],
                "definition": row["definition"],
                "status": row["status"],
                "provider_key": row["provider_key"],
            }
            for row in rows.mappings()
        ]


@router.post("/drafts/{draft_id}/preview")
async def preview_draft(
    draft_id: uuid.UUID,
    payload: DraftPreview,
    request: Request,
    context: SecurityContext = security_context_dependency,
) -> Any:
    require_scope(context, "metric_draft:preview")
    async with request.app.state.metadata_engine.connect() as connection:
        row = (
            (
                await connection.execute(
                    text(
                        """
                    SELECT model_name, metric_name, definition FROM metric_drafts
                    WHERE id=:id AND tenant_id=:tenant AND owner_id=:owner
                      AND status='draft'
                    """
                    ),
                    {"id": draft_id, "tenant": context.tenant_id, "owner": context.subject},
                )
            )
            .mappings()
            .first()
        )
    if row is None:
        raise HTTPException(status_code=404, detail="Draft not found")
    require_scope(context, "query:execute")
    if payload.intent.model != row["model_name"]:
        raise HTTPException(status_code=422, detail="Preview intent model does not match draft")
    semantic = await request.app.state.query_executor.semantic_for_tenant(context.tenant_id)
    overlay = SemanticLoader(semantic.root)
    overlay.models = copy.deepcopy(semantic.models)
    overlay.glossary = semantic.glossary
    overlay.semantic_version = f"{semantic.semantic_version}:draft:{draft_id}"
    overlay.models[row["model_name"]]["metrics"].append(row["definition"])
    intent = payload.intent.model_copy(
        update={"metrics": [row["metric_name"]], "source_surface": "metric_draft"}
    )
    base: QueryExecutor = request.app.state.query_executor
    executor = QueryExecutor(
        overlay,
        base.warehouse,
        request.app.state.metadata_engine,
        base.duckdb_path,
    )
    try:
        return await executor.execute(intent, context)
    except PolicyViolation as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (ModelValidationError, UnknownSemanticFieldError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail="Draft preview timed out") from exc
    except FreshnessUnavailableError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="Query audit persistence failed") from exc
    except (duckdb.Error, asyncpg.PostgresError) as exc:
        raise HTTPException(status_code=503, detail="Warehouse query failed") from exc
    finally:
        await executor.close()


@router.post("/drafts/{draft_id}/export")
async def export_draft_yaml(
    draft_id: uuid.UUID,
    request: Request,
    context: SecurityContext = security_context_dependency,
) -> Response:
    require_scope(context, "metric_draft:read")
    async with request.app.state.metadata_engine.connect() as connection:
        row = (
            (
                await connection.execute(
                    text(
                        """
                    SELECT id, model_name, metric_name, definition FROM metric_drafts
                    WHERE id=:id AND tenant_id=:tenant AND owner_id=:owner
                    """
                    ),
                    {"id": draft_id, "tenant": context.tenant_id, "owner": context.subject},
                )
            )
            .mappings()
            .first()
        )
    if row is None:
        raise HTTPException(status_code=404, detail="Draft not found")
    semantic = await request.app.state.query_executor.semantic_for_tenant(context.tenant_id)
    yaml_text = _yaml_for_draft(semantic, dict(row))
    return Response(
        content=yaml_text,
        media_type="application/yaml",
        headers={"Content-Disposition": f'attachment; filename="{row["metric_name"]}.yaml"'},
    )


@router.post("/drafts/{draft_id}/propose")
async def propose_draft(
    draft_id: uuid.UUID,
    payload: DraftProposal,
    request: Request,
    idempotency_key: str = Header(min_length=8, max_length=128, alias="Idempotency-Key"),
    context: SecurityContext = security_context_dependency,
) -> dict[str, Any]:
    require_scope(context, "metric_draft:create")
    settings = request.app.state.settings
    if not settings.github_repository or not settings.github_token:
        raise HTTPException(status_code=503, detail="GitHub draft provider is not configured")
    executor: QueryExecutor = request.app.state.query_executor
    semantic = await executor.semantic_for_tenant(context.tenant_id)
    async with request.app.state.metadata_engine.begin() as connection:
        row = (
            (
                await connection.execute(
                    text(
                        """
                    SELECT id, model_name, metric_name, definition, status, provider_key,
                           provider_url
                    FROM metric_drafts
                    WHERE id=:id AND tenant_id=:tenant AND owner_id=:owner
                    FOR UPDATE
                    """
                    ),
                    {"id": draft_id, "tenant": context.tenant_id, "owner": context.subject},
                )
            )
            .mappings()
            .first()
        )
        if row is None:
            raise HTTPException(status_code=404, detail="Draft not found")
        if row["provider_key"] and row["provider_key"] != idempotency_key:
            raise HTTPException(status_code=409, detail="Draft already has a proposal in progress")
        if row["provider_url"]:
            registered = (
                await connection.execute(
                    text(
                        "SELECT 1 FROM semantic_releases "
                        "WHERE draft_id=:draft AND tenant_id=:tenant"
                    ),
                    {"draft": draft_id, "tenant": context.tenant_id},
                )
            ).first()
            if registered is None:
                raise HTTPException(
                    status_code=409, detail="Legacy proposal cannot be activated as a release"
                )
            return {"status": "proposed", "pull_request_url": row["provider_url"]}
        if row["status"] == "rejected":
            raise HTTPException(status_code=409, detail="Rejected drafts cannot be proposed")
        active_version = (
            await connection.execute(
                text(
                    "SELECT semantic_version FROM tenant_semantic_bundles "
                    "WHERE tenant_id=:tenant FOR SHARE"
                ),
                {"tenant": context.tenant_id},
            )
        ).scalar_one_or_none()
        if active_version != semantic.semantic_version:
            raise HTTPException(status_code=409, detail="Tenant semantic version changed; retry")
        existing = (
            await connection.execute(
                text(
                    """
                    SELECT r.approval_id, r.base_version, r.candidate_version, r.source_files,
                           a.status, a.artifact_digest, a.maker_user_id, a.checker_user_id
                    FROM semantic_releases r
                    JOIN approval_requests a ON a.id=r.approval_id AND a.tenant_id=r.tenant_id
                    WHERE r.draft_id=:draft AND r.tenant_id=:tenant
                    """
                ),
                {"draft": draft_id, "tenant": context.tenant_id},
            )
        ).mappings().first()
        if existing is None:
            yaml_text = _yaml_for_draft(semantic, dict(row))
            model_path = semantic.model_paths[row["model_name"]]
            files = dict(semantic.source_files)
            files[model_path] = yaml_text.encode("utf-8")
            encoded = {name: base64.b64encode(value).decode() for name, value in files.items()}
            _decode_release_files(encoded)
            try:
                with tempfile.TemporaryDirectory(prefix="caliper-release-") as directory:
                    root = Path(directory)
                    for name, value in files.items():
                        target = root / name
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(value)
                    candidate = SemanticLoader(root).load()
                    validate_tenant_bundle(executor.platform_semantic, candidate)
            except (OSError, ModelValidationError) as exc:
                raise HTTPException(
                    status_code=422, detail=f"Semantic release is invalid: {exc}"
                ) from exc
            approval_id = uuid.uuid4()
            artifact = {
                "draft_id": str(draft_id),
                "base_version": semantic.semantic_version,
                "candidate_version": candidate.semantic_version,
                "files": {name: hashlib.sha256(value).hexdigest() for name, value in files.items()},
            }
            diff = "".join(
                difflib.unified_diff(
                    semantic.source_files[model_path].decode("utf-8").splitlines(keepends=True),
                    yaml_text.splitlines(keepends=True),
                    fromfile=model_path,
                    tofile=model_path,
                )
            )
            await connection.execute(
                text(
                    """
                    INSERT INTO approval_requests
                        (id, tenant_id, maker_user_id, status, payload, artifact_type,
                         artifact_ref, artifact_digest, diff_summary_json)
                    VALUES (:id, :tenant, :maker, 'pending', CAST(:payload AS JSONB),
                            'semantic_model', :ref, :digest, CAST(:summary AS JSONB))
                    """
                ),
                {
                    "id": approval_id,
                    "tenant": context.tenant_id,
                    "maker": context.subject,
                    "payload": _json(artifact),
                    "ref": str(draft_id),
                    "digest": candidate.semantic_version.removeprefix("sha256:"),
                    "summary": _json(
                        {
                            "title": payload.title,
                            "metric": row["metric_name"],
                            "base_version": semantic.semantic_version,
                            "candidate_version": candidate.semantic_version,
                            "diff": diff[:16000],
                            "diff_truncated": len(diff) > 16000,
                        }
                    ),
                },
            )
            await connection.execute(
                text(
                    """
                    INSERT INTO semantic_releases
                        (draft_id, tenant_id, approval_id, base_version, candidate_version,
                         source_files)
                    VALUES (:draft, :tenant, :approval, :base, :candidate, CAST(:files AS JSONB))
                    """
                ),
                {
                    "draft": draft_id,
                    "tenant": context.tenant_id,
                    "approval": approval_id,
                    "base": semantic.semantic_version,
                    "candidate": candidate.semantic_version,
                    "files": _json(encoded),
                },
            )
            await connection.execute(
                text(
                    """
                    UPDATE metric_drafts SET provider_key=:key, status='proposed', updated_at=NOW()
                    WHERE id=:id AND tenant_id=:tenant AND owner_id=:owner
                    """
                ),
                {
                    "key": idempotency_key,
                    "id": draft_id,
                    "tenant": context.tenant_id,
                    "owner": context.subject,
                },
            )
            await connection.execute(
                text(
                    """
                    INSERT INTO product_events
                        (id, tenant_id, subject_id, event_type, model_name, source_surface)
                    VALUES (:id, :tenant, :subject, 'draft_approval_requested', :model, 'api')
                    """
                ),
                {
                    "id": uuid.uuid4(),
                    "tenant": context.tenant_id,
                    "subject": context.subject,
                    "model": row["model_name"],
                },
            )
            return {"status": "pending_approval", "approval_id": str(approval_id)}
        if existing["status"] == "pending":
            return {"status": "pending_approval", "approval_id": str(existing["approval_id"])}
        if existing["status"] != "approved" or not existing["checker_user_id"] or (
            existing["checker_user_id"] == existing["maker_user_id"]
        ):
            raise HTTPException(status_code=409, detail="Semantic release is not approved")
        files = _decode_release_files(existing["source_files"])
        if (
            existing["base_version"] != semantic.semantic_version
            or semantic_version_for_files(files) != existing["candidate_version"]
            or existing["artifact_digest"] != existing["candidate_version"].removeprefix("sha256:")
        ):
            raise HTTPException(
                status_code=409, detail="Semantic release changed; create a new draft"
            )
    tenant_path = (
        f"{settings.github_semantic_root.rstrip('/')}/{tenant_bundle_path(context.tenant_id)}"
    )
    try:
        pull_url = await asyncio.to_thread(
            _github_propose,
            settings.github_token.get_secret_value(),
            settings.github_repository,
            settings.github_base_branch,
            tenant_path,
            str(draft_id),
            payload.title,
            files,
        )
    except (RuntimeError, ValueError) as exc:
        logger.warning("GitHub metric draft proposal failed: %s", exc)
        raise HTTPException(status_code=502, detail="GitHub proposal failed; retry safely") from exc
    parsed_url = urllib.parse.urlparse(pull_url)
    pull_match = re.fullmatch(
        rf"/{re.escape(settings.github_repository)}/pull/([1-9][0-9]*)", parsed_url.path
    )
    if parsed_url.scheme != "https" or parsed_url.netloc != "github.com" or not pull_match:
        raise HTTPException(status_code=502, detail="GitHub returned an invalid pull request URL")
    async with request.app.state.metadata_engine.begin() as connection:
        await connection.execute(
            text(
                """
                UPDATE metric_drafts
                SET provider_url=:url,
                    status=CASE WHEN status='merged' THEN status ELSE 'proposed' END,
                    updated_at=NOW()
                WHERE id=:id AND tenant_id=:tenant AND owner_id=:owner
                """
            ),
            {
                "url": pull_url,
                "id": draft_id,
                "tenant": context.tenant_id,
                "owner": context.subject,
            },
        )
        await connection.execute(
            text(
                """
                UPDATE semantic_releases SET provider_url=:url, pull_number=:number
                WHERE draft_id=:draft AND tenant_id=:tenant
                """
            ),
            {
                "url": pull_url,
                "number": int(pull_match.group(1)),
                "draft": draft_id,
                "tenant": context.tenant_id,
            },
        )
    await _record_event(request, context, "draft_proposed", model_name=row["model_name"])
    return {"status": "proposed", "pull_request_url": pull_url}


@router.post("/github/webhook", status_code=202, include_in_schema=False)
async def github_webhook(request: Request) -> dict[str, str]:
    secret = request.app.state.settings.github_webhook_secret
    if secret is None:
        raise HTTPException(status_code=404, detail="Not found")
    try:
        length = int(request.headers.get("content-length", "0"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Invalid content length") from exc
    if length > 262_144:
        raise HTTPException(status_code=413, detail="Webhook payload too large")
    body = await request.body()
    if len(body) > 262_144:
        raise HTTPException(status_code=413, detail="Webhook payload too large")
    signature = request.headers.get("x-hub-signature-256", "")
    expected = (
        "sha256=" + hmac.new(secret.get_secret_value().encode(), body, hashlib.sha256).hexdigest()
    )
    if not hmac.compare_digest(signature, expected):
        raise HTTPException(status_code=401, detail="Invalid webhook signature")
    if request.headers.get("x-github-event") != "pull_request":
        return {"status": "ignored"}
    try:
        event = json.loads(body)
        if not isinstance(event, dict):
            raise TypeError("webhook payload must be an object")
        pull_request = event["pull_request"]
        if not isinstance(pull_request, dict):
            raise TypeError("pull request payload must be an object")
        head = pull_request["head"]
        if not isinstance(head, dict) or not isinstance(head.get("ref"), str):
            raise TypeError("pull request head ref must be a string")
        branch = head["ref"]
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="Invalid pull request event") from exc
    repository_data = event.get("repository")
    if not isinstance(repository_data, dict):
        raise HTTPException(status_code=400, detail="Invalid webhook repository")
    repository = repository_data.get("full_name")
    if repository != request.app.state.settings.github_repository:
        raise HTTPException(
            status_code=403, detail="Webhook repository does not match configuration"
        )
    match = re.fullmatch(r"caliper/metric-draft-([0-9a-f-]{36})", branch)
    if event.get("action") != "closed" or not pull_request.get("merged") or not match:
        return {"status": "ignored"}
    try:
        draft_id = uuid.UUID(match.group(1))
    except ValueError:
        return {"status": "ignored"}
    async with request.app.state.metadata_engine.begin() as connection:
        row = (
            (
                await connection.execute(
                    text(
                        """
                    SELECT d.id, d.tenant_id, d.owner_id, d.model_name, d.status
                    FROM metric_drafts d
                    WHERE d.id=:id
                    FOR UPDATE OF d
                    """
                    ),
                    {"id": draft_id},
                )
            )
            .mappings()
            .first()
        )
        if row is None:
            return {"status": "ignored"}
        approval = (
            await connection.execute(
                text(
                    """
                    SELECT r.checked_head, a.status, a.checker_user_id, a.maker_user_id
                    FROM semantic_releases r
                    JOIN approval_requests a ON a.id=r.approval_id AND a.tenant_id=r.tenant_id
                    WHERE r.draft_id=:draft AND r.tenant_id=:tenant
                    """
                ),
                {"tenant": row["tenant_id"], "draft": draft_id},
            )
        ).mappings().first()
        if (
            approval is None
            or approval["status"] != "approved"
            or not approval["checker_user_id"]
            or approval["checker_user_id"] == approval["maker_user_id"]
            or not approval["checked_head"]
            or head.get("sha") != approval["checked_head"]
        ):
            await connection.execute(
                text(
                    """
                    INSERT INTO product_events
                        (id, tenant_id, subject_id, event_type, model_name, source_surface)
                    VALUES (:id, :tenant, :subject, 'unapproved_semantic_merge',
                            :model, 'github_webhook')
                    """
                ),
                {
                    "id": uuid.uuid4(),
                    "tenant": row["tenant_id"],
                    "subject": row["owner_id"],
                    "model": row["model_name"],
                },
            )
            return {"status": "rejected"}
        if row["status"] == "merged":
            return {"status": "already_recorded"}
        await connection.execute(
            text(
                """
                UPDATE metric_drafts
                SET status='merged', updated_at=NOW()
                WHERE id=:id AND tenant_id=:tenant
                """
            ),
            {"id": draft_id, "tenant": row["tenant_id"]},
        )
        await connection.execute(
            text(
                """
                INSERT INTO product_events
                    (id, tenant_id, subject_id, event_type, model_name, source_surface)
                VALUES (:id, :tenant, :subject, 'draft_merged', :model, 'github_webhook')
                """
            ),
            {
                "id": uuid.uuid4(),
                "tenant": row["tenant_id"],
                "subject": row["owner_id"],
                "model": row["model_name"],
            },
        )
    return {"status": "recorded"}


@router.get("/approvals")
async def list_approvals(
    request: Request,
    context: SecurityContext = security_context_dependency,
) -> list[dict[str, Any]]:
    if "approval:read" in context.scopes:
        maker_filter = None
    elif {"metric_draft:create", "snapshot:create"}.intersection(context.scopes):
        maker_filter = context.subject
    else:
        require_scope(context, "approval:read")
        maker_filter = None
    where_clause = "tenant_id=:tenant"
    parameters: dict[str, Any] = {"tenant": context.tenant_id}
    if maker_filter is not None:
        where_clause += " AND maker_user_id=:maker"
        parameters["maker"] = maker_filter
    async with request.app.state.metadata_engine.connect() as connection:
        rows = await connection.execute(
            text(
                f"""
                SELECT id, artifact_type, artifact_ref, maker_user_id, checker_user_id,
                       status, diff_summary_json, decision_notes, created_at, decided_at
                FROM approval_requests
                WHERE {where_clause}
                ORDER BY created_at DESC LIMIT 200
                """
            ),
            parameters,
        )
        return [dict(row) for row in rows.mappings()]


@router.post("/approvals/{approval_id}/decision")
async def decide_approval(
    approval_id: uuid.UUID,
    payload: ApprovalDecision,
    request: Request,
    context: SecurityContext = security_context_dependency,
) -> dict[str, Any]:
    require_scope(context, "approval:decide")
    if not context.roles.intersection(_DECISION_ROLES):
        raise HTTPException(status_code=403, detail="A qualified checker role is required")
    async with request.app.state.metadata_engine.begin() as connection:
        row = (
            (
                await connection.execute(
                    text(
                        """
                    SELECT id, artifact_type, artifact_ref, maker_user_id, status, payload,
                           artifact_digest
                    FROM approval_requests
                    WHERE id=:id AND tenant_id=:tenant
                    FOR UPDATE
                    """
                    ),
                    {"id": approval_id, "tenant": context.tenant_id},
                )
            )
            .mappings()
            .first()
        )
        if row is None:
            raise HTTPException(status_code=404, detail="Approval request not found")
        if row["maker_user_id"] == context.subject:
            raise HTTPException(status_code=403, detail="Makers cannot approve their own request")
        if row["status"] != "pending":
            raise HTTPException(status_code=409, detail="Approval request is already decided")
        if payload.decision == "approved" and row["artifact_type"] == "semantic_model":
            release = (
                await connection.execute(
                    text(
                        """
                        SELECT r.base_version, r.candidate_version, r.source_files,
                               b.semantic_version AS active_version
                        FROM semantic_releases r
                        JOIN tenant_semantic_bundles b ON b.tenant_id=r.tenant_id
                        WHERE r.approval_id=:approval AND r.tenant_id=:tenant
                        FOR SHARE OF r, b
                        """
                    ),
                    {"approval": approval_id, "tenant": context.tenant_id},
                )
            ).mappings().first()
            if release is None:
                raise HTTPException(status_code=409, detail="Semantic release is unavailable")
            files = _decode_release_files(release["source_files"])
            artifact = row["payload"]
            if (
                semantic_version_for_files(files) != release["candidate_version"]
                or row["artifact_digest"] != release["candidate_version"].removeprefix("sha256:")
                or release["base_version"] != release["active_version"]
                or not isinstance(artifact, dict)
                or artifact.get("candidate_version") != release["candidate_version"]
                or artifact.get("base_version") != release["base_version"]
            ):
                raise HTTPException(status_code=409, detail="Semantic release artifact changed")
        if payload.decision == "approved" and row["artifact_type"] == "snapshot_freeze":
            artifact = row["payload"]
            if _digest(artifact) != row["artifact_digest"]:
                raise HTTPException(status_code=409, detail="Snapshot artifact digest changed")
            try:
                frozen_intent = QueryIntent.model_validate(artifact["intent"])
            except ValidationError as exc:
                raise HTTPException(status_code=409, detail="Snapshot intent is invalid") from exc
            if frozen_intent.as_of_date is None:
                raise HTTPException(status_code=409, detail="Snapshot period is missing")
            security = artifact["security"]
            await connection.execute(
                text(
                    """
                    INSERT INTO frozen_snapshots
                        (id, tenant_id, model_name, as_of_date, semantic_version, payload,
                         created_by, intent, subject_id, roles, allowed_org_units, unmask_allowed,
                         generation, result_checksum, context_fingerprint, approval_id)
                    VALUES (:id, :tenant, :model, :as_of, :semantic, CAST(:payload AS JSONB),
                            :maker, CAST(:intent AS JSONB), :subject, CAST(:roles AS JSONB),
                            CAST(:org AS JSONB), :unmask, :generation, :checksum,
                            :context_fingerprint, :approval)
                    """
                ),
                {
                    "id": uuid.uuid4(),
                    "tenant": context.tenant_id,
                    "model": frozen_intent.model,
                    "as_of": frozen_intent.as_of_date,
                    "semantic": artifact["semantic_version"],
                    "payload": _json(artifact["result"]),
                    "maker": row["maker_user_id"],
                    "intent": _json(artifact["intent"]),
                    "subject": security["subject"],
                    "roles": _json(security["roles"]),
                    "org": _json(security["allowed_org_units"]),
                    "unmask": security["unmask_allowed"],
                    "generation": artifact["generation"],
                    "checksum": artifact["checksum"],
                    "context_fingerprint": artifact["context_fingerprint"],
                    "approval": approval_id,
                },
            )
        await connection.execute(
            text(
                """
                UPDATE approval_requests
                SET status=:decision, checker_user_id=:checker, decision_notes=:note,
                    decided_at=NOW()
                WHERE id=:id AND tenant_id=:tenant AND status='pending'
                """
            ),
            {
                "decision": payload.decision,
                "checker": context.subject,
                "note": payload.note,
                "id": approval_id,
                "tenant": context.tenant_id,
            },
        )
        if row["artifact_type"] in {"metric_draft", "semantic_model"}:
            try:
                draft_ref = uuid.UUID(row["artifact_ref"])
            except (TypeError, ValueError, AttributeError) as exc:
                raise HTTPException(
                    status_code=409, detail="Approval draft reference is invalid"
                ) from exc
            await connection.execute(
                text(
                    """
                    UPDATE metric_drafts SET status=:status, updated_at=NOW()
                    WHERE id=:draft AND tenant_id=:tenant
                    """
                ),
                {
                    "status": payload.decision,
                    "draft": draft_ref,
                    "tenant": context.tenant_id,
                },
            )
    await _record_event(
        request,
        context,
        "approval_decided",
        source_surface="approval",
        attributes={"decision": payload.decision, "artifact_type": row["artifact_type"]},
    )
    return {"id": str(approval_id), "status": payload.decision}


@router.post("/snapshots", status_code=202)
async def request_snapshot_freeze(
    payload: SnapshotCreate,
    request: Request,
    context: SecurityContext = security_context_dependency,
) -> dict[str, str]:
    require_scope(context, "snapshot:create")
    if payload.intent.as_of_date is None:
        raise HTTPException(status_code=422, detail="Frozen results require an as_of_date")
    if payload.intent.limit > 2000:
        raise HTTPException(status_code=422, detail="Frozen result limit cannot exceed 2000 rows")
    canonical_intent = payload.intent.model_copy(
        update={"client_request_id": None, "source_surface": "snapshot"}
    )
    result = await _execute(request, canonical_intent, context, "snapshot")
    if result.data.truncated:
        raise HTTPException(status_code=422, detail="Truncated results cannot be frozen")
    artifact = {
        "intent": canonical_intent.model_dump(mode="json"),
        "result": result.model_dump(mode="json", by_alias=True),
        "semantic_version": result.provenance.semantic_version,
        "generation": result.provenance.freshness_generation,
        "security": {
            "subject": context.subject,
            "roles": sorted(context.roles),
            "allowed_org_units": sorted(context.allowed_org_units),
            "unmask_allowed": context.can_unmask_pii,
        },
    }
    artifact["context_fingerprint"] = _digest(artifact["security"])
    artifact["checksum"] = _digest(artifact["result"])
    encoded = _json(artifact)
    if len(encoded.encode()) > _MAX_FROZEN_RESULT_BYTES:
        raise HTTPException(status_code=413, detail="Frozen result exceeds the 1 MB limit")
    approval_id = uuid.uuid4()
    async with request.app.state.metadata_engine.begin() as connection:
        await connection.execute(
            text(
                """
                INSERT INTO approval_requests
                    (id, tenant_id, maker_user_id, status, payload, artifact_type,
                     artifact_ref, artifact_digest, diff_summary_json)
                VALUES (:id, :tenant, :maker, 'pending', CAST(:payload AS JSONB),
                        'snapshot_freeze', :ref, :digest, CAST(:summary AS JSONB))
                """
            ),
            {
                "id": approval_id,
                "tenant": context.tenant_id,
                "maker": context.subject,
                "payload": _json(artifact),
                "ref": f"{payload.intent.model}:{payload.intent.as_of_date}",
                "digest": _digest(artifact),
                "summary": _json(
                    {"model": payload.intent.model, "as_of_date": str(payload.intent.as_of_date)}
                ),
            },
        )
    await _record_event(
        request,
        context,
        "snapshot_freeze_requested",
        model_name=payload.intent.model,
        source_surface="snapshot",
    )
    return {"approval_id": str(approval_id), "status": "pending"}


@router.get("/snapshots")
async def list_snapshots(
    request: Request,
    context: SecurityContext = security_context_dependency,
) -> list[dict[str, Any]]:
    require_scope(context, "snapshot:read")
    async with request.app.state.metadata_engine.connect() as connection:
        rows = await connection.execute(
            text(
                """
                SELECT id, model_name, as_of_date, semantic_version, created_by,
                       created_at, generation, result_checksum
                FROM frozen_snapshots WHERE tenant_id=:tenant AND subject_id=:subject
                  AND roles=CAST(:roles AS JSONB) AND allowed_org_units=CAST(:org AS JSONB)
                  AND unmask_allowed=:unmask
                ORDER BY created_at DESC
                """
            ),
            {
                "tenant": context.tenant_id,
                "subject": context.subject,
                "roles": _json(sorted(context.roles)),
                "org": _json(sorted(context.allowed_org_units)),
                "unmask": context.can_unmask_pii,
            },
        )
        return [dict(row) for row in rows.mappings()]


@router.get("/snapshots/{snapshot_id}")
async def get_snapshot(
    snapshot_id: uuid.UUID,
    request: Request,
    context: SecurityContext = security_context_dependency,
) -> dict[str, Any]:
    require_scope(context, "snapshot:read")
    async with request.app.state.metadata_engine.connect() as connection:
        row = (
            (
                await connection.execute(
                    text(
                        """
                    SELECT id, payload, model_name, as_of_date, semantic_version,
                           generation, result_checksum, created_at
                    FROM frozen_snapshots
                    WHERE id=:id AND tenant_id=:tenant AND subject_id=:subject
                      AND roles=CAST(:roles AS JSONB) AND allowed_org_units=CAST(:org AS JSONB)
                      AND unmask_allowed=:unmask
                    """
                    ),
                    {
                        "id": snapshot_id,
                        "tenant": context.tenant_id,
                        "subject": context.subject,
                        "roles": _json(sorted(context.roles)),
                        "org": _json(sorted(context.allowed_org_units)),
                        "unmask": context.can_unmask_pii,
                    },
                )
            )
            .mappings()
            .first()
        )
    if row is None:
        raise HTTPException(status_code=404, detail="Frozen result not found")
    if _digest(row["payload"]) != row["result_checksum"]:
        raise HTTPException(status_code=500, detail="Frozen result checksum validation failed")
    snapshot = dict(row)
    try:
        snapshot["payload"] = QueryResult.model_validate(row["payload"]).model_dump(
            mode="json", by_alias=True
        )
    except ValidationError as exc:
        raise HTTPException(status_code=500, detail="Frozen result payload is invalid") from exc
    return snapshot


@router.post("/reconciliations", status_code=201)
async def create_reconciliation(
    payload: ReconciliationCreate,
    request: Request,
    context: SecurityContext = security_context_dependency,
) -> dict[str, Any]:
    require_scope(context, "reconciliation:write")
    if payload.intent.model == "" or payload.metric_name not in payload.intent.metrics:
        raise HTTPException(status_code=422, detail="Reconciliation metric must be queried")
    if payload.intent.dimensions:
        raise HTTPException(status_code=422, detail="Reconciliation intent must return one value")
    canonical_intent = payload.intent.model_copy(
        update={"client_request_id": None, "source_surface": "reconciliation"}
    )
    result = await _execute(
        request,
        canonical_intent,
        context,
        "reconciliation",
        preserve_decimal=True,
    )
    semantic = await request.app.state.query_executor.semantic_for_tenant(context.tenant_id)
    if semantic.semantic_version != result.provenance.semantic_version:
        raise HTTPException(
            status_code=409, detail="Semantic version changed; retry reconciliation"
        )
    if result.data.row_count > 1:
        raise HTTPException(status_code=422, detail="Reconciliation query must return one value")
    raw_column = result.data.columns.get(payload.metric_name)
    raw_value = raw_column[0] if raw_column and result.data.row_count == 1 else None
    if isinstance(raw_value, bool):
        raise HTTPException(status_code=422, detail="Reconciliation result is not numeric")
    caliper_value = Decimal(str(raw_value)) if raw_value is not None else None
    legacy_value = payload.legacy_value
    query_timezone = canonical_intent.time_range.timezone if canonical_intent.time_range else "UTC"
    if result.provenance.freshness_status != "fresh":
        status = "data_stale"
        comparison_state = "data_stale"
    elif raw_value is None:
        status = "unavailable"
        comparison_state = "null_or_empty_result"
    elif query_timezone != payload.legacy_timezone:
        status = "timezone_mismatch"
        comparison_state = "timezone_mismatch"
    elif caliper_value == legacy_value:
        status = "matched"
        comparison_state = "exact_match"
    else:
        status = "open_discrepancy"
        comparison_state = "open_discrepancy"
    run_id = uuid.uuid4()
    result_data = {
        "intent": canonical_intent.model_dump(mode="json"),
        "provenance": result.provenance.model_dump(mode="json"),
        "query_timezone": query_timezone,
        "legacy_timezone": payload.legacy_timezone,
        "comparison_state": comparison_state,
        "security": {
            "subject": context.subject,
            "fingerprint": _reconciliation_security_fingerprint(
                semantic.get_model(payload.intent.model), context
            ),
        },
    }
    async with request.app.state.metadata_engine.begin() as connection:
        await connection.execute(
            text(
                """
                INSERT INTO reconciliation_runs
                    (id, tenant_id, model_name, status, result, metric_name,
                     legacy_source_label, period_label, legacy_timezone, legacy_value,
                     caliper_value, semantic_version, generation)
                VALUES (:id, :tenant, :model, :status, CAST(:result AS JSONB), :metric,
                        :source, :period, :legacy_timezone, :legacy, :caliper,
                        :semantic, :generation)
                """
            ),
            {
                "id": run_id,
                "tenant": context.tenant_id,
                "model": payload.intent.model,
                "status": status,
                "result": _json(result_data),
                "metric": payload.metric_name,
                "source": payload.legacy_source_label,
                "period": payload.period_label,
                "legacy_timezone": payload.legacy_timezone,
                "legacy": legacy_value,
                "caliper": caliper_value,
                "semantic": result.provenance.semantic_version,
                "generation": result.provenance.freshness_generation,
            },
        )
    await _record_event(
        request,
        context,
        "reconciliation_created",
        model_name=payload.intent.model,
        source_surface="reconciliation",
        attributes={"status": status},
    )
    return {
        "id": str(run_id),
        "status": status,
        "legacy_value": str(legacy_value),
        "caliper_value": str(caliper_value) if caliper_value is not None else None,
        "semantic_version": result.provenance.semantic_version,
        "generation": result.provenance.freshness_generation,
    }


@router.get("/reconciliations")
async def list_reconciliations(
    request: Request,
    context: SecurityContext = security_context_dependency,
) -> list[dict[str, Any]]:
    require_scope(context, "reconciliation:read")
    require_scope(context, "query:execute")
    semantic = await request.app.state.query_executor.semantic_for_tenant(context.tenant_id)
    async with request.app.state.metadata_engine.connect() as connection:
        rows = await connection.execute(
            text(
                """
                SELECT id, model_name, metric_name, legacy_source_label, period_label,
                       legacy_value, caliper_value, status, decision_by, decision_at,
                       decision_note, semantic_version, generation, created_at, result
                FROM reconciliation_runs WHERE tenant_id=:tenant
                ORDER BY created_at DESC LIMIT 500
                """
            ),
            {"tenant": context.tenant_id},
        )
        visible = []
        for item in rows.mappings():
            row = dict(item)
            if _can_read_reconciliation(row, semantic, context):
                row.pop("result")
                visible.append(row)
        return visible


@router.post("/reconciliations/{run_id}/explain")
async def explain_reconciliation(
    run_id: uuid.UUID,
    payload: ReconciliationDecision,
    request: Request,
    context: SecurityContext = security_context_dependency,
) -> dict[str, Any]:
    require_scope(context, "reconciliation:decide")
    require_scope(context, "reconciliation:read")
    require_scope(context, "query:execute")
    if not context.roles.intersection(_DECISION_ROLES):
        raise HTTPException(status_code=403, detail="A qualified reviewer role is required")
    semantic = await request.app.state.query_executor.semantic_for_tenant(context.tenant_id)
    async with request.app.state.metadata_engine.begin() as connection:
        existing = (
            await connection.execute(
                text(
                    """
                    SELECT model_name, result FROM reconciliation_runs
                    WHERE id=:id AND tenant_id=:tenant FOR UPDATE
                    """
                ),
                {"id": run_id, "tenant": context.tenant_id},
            )
        ).mappings().first()
        if existing is None or not _can_read_reconciliation(dict(existing), semantic, context):
            raise HTTPException(status_code=404, detail="Reconciliation not found")
        if existing["result"]["security"]["subject"] == context.subject:
            raise HTTPException(status_code=403, detail="A different reviewer must decide")
        row = (
            (
                await connection.execute(
                    text(
                        """
                    UPDATE reconciliation_runs
                    SET status='explained_legacy_bug', decision_by=:subject,
                        decision_at=NOW(), decision_note=:note
                    WHERE id=:id AND tenant_id=:tenant AND status='open_discrepancy'
                    RETURNING id, status
                    """
                    ),
                    {
                        "id": run_id,
                        "tenant": context.tenant_id,
                        "subject": context.subject,
                        "note": payload.note,
                    },
                )
            )
            .mappings()
            .first()
        )
    if row is None:
        raise HTTPException(
            status_code=409,
            detail="Reconciliation is missing or is no longer an open discrepancy",
        )
    await _record_event(
        request, context, "reconciliation_explained", source_surface="reconciliation"
    )
    return {"id": str(row["id"]), "status": row["status"]}


@router.get("/reconciliations/readiness")
async def reconciliation_readiness(
    request: Request,
    context: SecurityContext = security_context_dependency,
) -> dict[str, Any]:
    require_scope(context, "reconciliation:read")
    require_scope(context, "query:execute")
    semantic = await request.app.state.query_executor.semantic_for_tenant(context.tenant_id)
    async with request.app.state.metadata_engine.connect() as connection:
        rows = (
            await connection.execute(
                text(
                    """
                    SELECT model_name, result, status, decision_by, decision_at, decision_note
                    FROM reconciliation_runs WHERE tenant_id=:tenant
                    """
                ),
                {"tenant": context.tenant_id},
            )
        ).mappings()
        visible = [
            dict(row) for row in rows if _can_read_reconciliation(dict(row), semantic, context)
        ]
    total = len(visible)
    closed = sum(
        row["status"] == "matched"
        or (
            row["status"] == "explained_legacy_bug"
            and row["decision_by"] is not None
            and row["decision_at"] is not None
            and bool(row["decision_note"])
        )
        for row in visible
    )
    return {
        "total": total,
        "closed": closed,
        "match_rate": closed / total if total else None,
        "ready": total > 0 and closed == total,
    }


def _csv_cell(value: Any) -> str:
    if value is None:
        return ""
    text_value = str(value)
    if isinstance(value, str) and (
        text_value.lstrip().startswith(("=", "+", "-", "@"))
        or text_value.lstrip(" ").startswith(("\t", "\r", "\n"))
    ):
        return "'" + text_value
    return text_value


@router.post("/spreadsheets/refresh-code", status_code=201)
async def create_spreadsheet_refresh_code(
    intent: QueryIntent,
    request: Request,
    response: Response,
    context: SecurityContext = security_context_dependency,
) -> dict[str, Any]:
    require_scope(context, "spreadsheet:refresh")
    require_scope(context, "query:execute")
    if intent.limit > 5000:
        raise HTTPException(status_code=422, detail="Spreadsheet refresh is limited to 5000 rows")
    now = datetime.now(UTC)
    if context.expires_at is None or context.expires_at.tzinfo is None or context.expires_at <= now:
        raise HTTPException(status_code=401, detail="Authorization has expired")
    semantic = await request.app.state.query_executor.semantic_for_tenant(context.tenant_id)
    expires_at = min(now + timedelta(seconds=60), context.expires_at)
    code = secrets.token_urlsafe(32)
    code_hash = _spreadsheet_code_hash(request, code)
    canonical_intent = intent.model_copy(update={"client_request_id": None})
    async with request.app.state.metadata_engine.begin() as connection:
        await connection.execute(
            text(
                """
                INSERT INTO spreadsheet_refresh_codes
                    (code_hash, tenant_id, subject_id, security_context, intent,
                     semantic_version, expires_at)
                VALUES (:hash, :tenant, :subject, CAST(:context AS JSONB), CAST(:intent AS JSONB),
                        :semantic_version, :expires_at)
                """
            ),
            {
                "hash": code_hash,
                "tenant": context.tenant_id,
                "subject": context.subject,
                "context": _json(context.model_dump(mode="json")),
                "intent": _json(canonical_intent.model_dump(mode="json")),
                "semantic_version": semantic.semantic_version,
                "expires_at": expires_at,
            },
        )
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return {"code": code, "expires_at": expires_at}


def _spreadsheet_code_hash(request: Request, code: str) -> str:
    secret = request.app.state.settings.jwt_secret.get_secret_value().encode()
    return hmac.new(secret, f"spreadsheet:{code}".encode(), hashlib.sha256).hexdigest()


@router.post("/spreadsheets/refresh")
async def refresh_spreadsheet(
    payload: SpreadsheetRefresh, request: Request, response: Response
) -> dict[str, Any]:
    code = payload.code.get_secret_value()
    if not re.fullmatch(r"[A-Za-z0-9_-]{43}", code):
        raise HTTPException(status_code=401, detail="Refresh code is invalid or expired")
    async with request.app.state.metadata_engine.begin() as connection:
        row = (
            await connection.execute(
                text(
                    """
                    UPDATE spreadsheet_refresh_codes SET consumed_at=NOW()
                    WHERE code_hash=:hash AND consumed_at IS NULL AND expires_at > NOW()
                    RETURNING tenant_id, subject_id, security_context, intent, semantic_version
                    """
                ),
                {"hash": _spreadsheet_code_hash(request, code)},
            )
        ).mappings().first()
    if row is None:
        raise HTTPException(status_code=401, detail="Refresh code is invalid or expired")
    try:
        context = SecurityContext.model_validate(row["security_context"])
        intent = QueryIntent.model_validate(row["intent"])
    except ValidationError as exc:
        logger.error("Stored spreadsheet refresh authorization is invalid")
        raise HTTPException(status_code=500, detail="Refresh authorization is invalid") from exc
    if (
        context.tenant_id != row["tenant_id"]
        or context.subject != row["subject_id"]
        or context.expires_at is None
        or context.expires_at.tzinfo is None
        or context.expires_at <= datetime.now(UTC)
    ):
        raise HTTPException(status_code=401, detail="Refresh authorization has expired")
    require_scope(context, "spreadsheet:refresh")
    result = await _execute(
        request, intent, context, "spreadsheet_refresh",
        expected_semantic_version=row["semantic_version"],
    )
    if result.data.truncated:
        raise HTTPException(
            status_code=422, detail="Truncated results cannot refresh a spreadsheet"
        )
    columns = result.data.schema_
    table = {
        "headers": [_csv_cell(column.label or column.name) for column in columns],
        "rows": [
            [
                _csv_cell(value) if isinstance(value, str) or value is None else value
                for column in columns
                for value in [result.data.columns[column.name][index]]
            ]
            for index in range(result.data.row_count)
        ],
        "semantic_version": result.provenance.semantic_version,
        "generation": result.provenance.freshness_generation,
    }
    if len(_json(table).encode()) > 5_000_000:
        raise HTTPException(status_code=413, detail="Spreadsheet result exceeds 5 MB")
    await _record_event(
        request,
        context,
        "spreadsheet_refresh",
        model_name=intent.model,
        source_surface="spreadsheet_refresh",
        attributes={
            "rows": result.data.row_count,
            "semantic_version": result.provenance.semantic_version,
        },
    )
    response.headers["Cache-Control"] = "no-store"
    response.headers["Pragma"] = "no-cache"
    return table


@router.post("/exports/csv", response_model=None, responses={202: {"model": QueryJob}})
async def export_csv(
    intent: QueryIntent,
    request: Request,
    response: Response,
    context: SecurityContext = security_context_dependency,
) -> Response | QueryJob:
    require_scope(context, "csv:export")
    if intent.limit > 5000 and intent.execution_options.priority != "background":
        raise HTTPException(
            status_code=422,
            detail="CSV exports above 5000 rows must use background priority",
        )
    export_intent = intent.model_copy(
        update={
            "source_surface": "csv_export",
            "execution_options": intent.execution_options.model_copy(
                update={"allow_stale_cache": False}
            ),
        }
    )
    if intent.execution_options.priority == "background":
        require_scope(context, "query:execute")
        request_id = intent.client_request_id or str(uuid.uuid4())
        export_intent = export_intent.model_copy(update={"client_request_id": request_id})
        queue: PostgresJobQueue = request.app.state.job_queue
        try:
            semantic = await request.app.state.query_executor.semantic_for_tenant(context.tenant_id)
            job_id = await queue.enqueue(
                export_intent, context, semantic_version=semantic.semantic_version
            )
        except ValueError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except IntegrityError as exc:
            raise HTTPException(status_code=409, detail="Export request ID already exists") from exc
        except SQLAlchemyError as exc:
            raise HTTPException(status_code=503, detail="Export job queue is unavailable") from exc
        response.status_code = 202
        return QueryJob(job_id=job_id, request_id=request_id, status="queued")
    result = await _execute(
        request,
        export_intent,
        context,
        "csv_export",
    )
    if result.data.truncated:
        raise HTTPException(status_code=422, detail="Truncated results cannot be exported")
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\r\n")
    schema = result.data.schema_
    writer.writerow([_csv_cell(column.label or column.name) for column in schema])
    for index in range(result.data.row_count):
        writer.writerow([_csv_cell(result.data.columns[column.name][index]) for column in schema])
    await _record_event(
        request,
        context,
        "csv_export",
        model_name=intent.model,
        source_surface="csv_export",
        attributes={
            "rows": result.data.row_count,
            "semantic_version": result.provenance.semantic_version,
        },
    )
    return Response(
        output.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{intent.model}.csv"'},
    )


@router.post("/events", status_code=202)
async def record_product_event(
    payload: ProductEvent,
    request: Request,
    context: SecurityContext = security_context_dependency,
) -> dict[str, str]:
    require_scope(context, "dashboard:read")
    if payload.event_type not in _EVENT_TYPES:
        raise HTTPException(status_code=422, detail="Unsupported event")
    if payload.model_name:
        semantic = await request.app.state.query_executor.semantic_for_tenant(context.tenant_id)
        if payload.model_name not in semantic.models:
            raise HTTPException(status_code=422, detail="Unknown semantic model")
    attributes: dict[str, Any] = {}
    if payload.dashboard_id is not None and payload.session_id is not None:
        dashboard_id, session_id = str(payload.dashboard_id), str(payload.session_id)
        async with request.app.state.metadata_engine.connect() as connection:
            dashboard = (
                await connection.execute(
                    text(
                        """
                        SELECT definition FROM dashboards
                        WHERE id=:dashboard AND tenant_id=:tenant
                          AND (certification <> 'sandbox' OR expires_at IS NULL
                               OR expires_at > NOW())
                        """
                    ),
                    {"dashboard": payload.dashboard_id, "tenant": context.tenant_id},
                )
            ).mappings().first()
            if dashboard is None:
                raise HTTPException(status_code=404, detail="Dashboard not found")
            inventory = _tile_inventory(dashboard["definition"])
            if payload.tile_id is not None and (
                inventory is None or payload.tile_id not in {tile.id for tile in inventory}
            ):
                raise HTTPException(
                    status_code=422, detail="Tile is not in the dashboard inventory"
                )
            if payload.event_type in {"insight", "session_closed", "tile_view"}:
                opened = await connection.execute(
                    text(
                        """
                        SELECT 1 FROM product_events
                        WHERE tenant_id=:tenant AND subject_id=:subject
                          AND event_type='dashboard_view'
                          AND attributes->>'telemetry_schema'='2'
                          AND attributes->>'dashboard_id'=:dashboard
                          AND attributes->>'session_id'=:session
                        """
                    ),
                    {
                        "tenant": context.tenant_id,
                        "subject": context.subject,
                        "dashboard": dashboard_id,
                        "session": session_id,
                    },
                )
                if opened.first() is None:
                    raise HTTPException(status_code=409, detail="Dashboard session is not open")
        attributes = {
            "telemetry_schema": "2",
            "dashboard_id": dashboard_id,
            "session_id": session_id,
            "inventory_supported": inventory is not None,
        }
        if payload.tile_id is not None:
            attributes["tile_id"] = payload.tile_id
        if payload.spinner_active is not None:
            attributes["spinner_active"] = payload.spinner_active
        if payload.insight_kind is not None:
            attributes["insight_kind"] = payload.insight_kind
    recorded = await _record_event(
        request,
        context,
        payload.event_type,
        model_name=payload.model_name,
        source_surface="dashboard",
        duration_ms=payload.duration_ms,
        attributes=attributes,
        idempotent=bool(attributes),
    )
    return {"status": "recorded" if recorded else "already_recorded"}


@router.post("/slo/security-canary", status_code=201)
async def execute_security_canary(
    request: Request,
    response: Response,
    context: SecurityContext = security_context_dependency,
) -> dict[str, Any]:
    require_scope(context, "slo:canary")
    if "semantic_steward" not in context.roles:
        raise HTTPException(status_code=403, detail="A semantic steward role is required")
    executor: QueryExecutor = request.app.state.query_executor
    semantic = await executor.semantic_for_tenant(context.tenant_id)
    try:
        results = await asyncio.to_thread(run_security_canaries, semantic)
    except ModelValidationError as exc:
        raise HTTPException(status_code=409, detail=f"Security canary unavailable: {exc}") from exc
    current = await executor.semantic_for_tenant(context.tenant_id)
    if current.semantic_version != semantic.semantic_version:
        raise HTTPException(status_code=409, detail="Semantic version changed; retry the canary")
    await _record_event(
        request,
        context,
        "security_canary_result",
        source_surface="security_canary",
        attributes={
            "suite": "synthetic_orders_v1",
            "semantic_version": semantic.semantic_version,
            "checks": results,
        },
    )
    if not all(results.values()):
        response.status_code = 409
    return {
        "status": "passed" if all(results.values()) else "failed",
        "semantic_version": semantic.semantic_version,
        "checks": results,
    }


@router.get("/slo")
async def get_slo_health(
    request: Request,
    context: SecurityContext = security_context_dependency,
) -> dict[str, Any]:
    require_scope(context, "slo:read")
    engine = request.app.state.metadata_engine
    async with engine.connect() as connection:
        query_metrics = (
            (
                await connection.execute(
                    text(
                        """
                    SELECT COUNT(*) FILTER (
                               WHERE status='completed' AND source_surface='dashboard_tile'
                           ) AS completed,
                           percentile_cont(0.95) WITHIN GROUP (ORDER BY total_ms)
                               FILTER (WHERE status='completed'
                                   AND source_surface='dashboard_tile'
                                   AND cache_status NOT IN ('hit_fresh','hit_stale','coalesced')
                                   AND NOT served_via_rollup) AS live_p95_ms,
                           percentile_cont(0.95) WITHIN GROUP (ORDER BY total_ms)
                               FILTER (WHERE status='completed'
                                   AND source_surface='dashboard_tile'
                                   AND (cache_status IN ('hit_fresh','hit_stale','coalesced')
                                        OR served_via_rollup)) AS fast_p95_ms,
                           COUNT(*) FILTER (WHERE status='completed'
                               AND source_surface='dashboard_tile' AND
                               (cache_status IN ('hit_fresh','hit_stale','coalesced')
                                OR served_via_rollup)) AS fast_path,
                           COUNT(*) FILTER (
                               WHERE status='completed'
                                 AND source_surface='dashboard_tile'
                                 AND details->>'freshness_status' IN ('fresh','stale')
                           ) AS freshness_total,
                           COUNT(*) FILTER (WHERE status='completed'
                               AND source_surface='dashboard_tile' AND
                               details->>'freshness_status'='fresh') AS freshness_met
                    FROM query_audit_logs
                    WHERE tenant_id=:tenant AND created_at >= NOW() - INTERVAL '30 days'
                    """
                    ),
                    {"tenant": context.tenant_id},
                )
            )
            .mappings()
            .one()
        )
        event_counts = (
            (
                await connection.execute(
                    text(
                        """
                    SELECT event_type, COUNT(*) AS count,
                           percentile_cont(0.5) WITHIN GROUP (ORDER BY duration_ms)
                               FILTER (
                                   WHERE event_type='insight' AND duration_ms IS NOT NULL
                                     AND attributes->>'telemetry_schema'='2'
                                     AND attributes->>'insight_kind' IN
                                         ('dwell', 'drilldown', 'annotation')
                               ) AS median_ms,
                           COUNT(*) FILTER (
                               WHERE event_type='insight' AND duration_ms IS NOT NULL
                                 AND attributes->>'telemetry_schema'='2'
                                 AND attributes->>'insight_kind' IN
                                     ('dwell', 'drilldown', 'annotation')
                           ) AS insight_samples
                    FROM product_events
                    WHERE tenant_id=:tenant AND created_at >= NOW() - INTERVAL '30 days'
                    GROUP BY event_type
                    """
                    ),
                    {"tenant": context.tenant_id},
                )
            )
            .mappings()
            .all()
        )
        recon = (
            (
                await connection.execute(
                    text(
                        """
                    SELECT COUNT(*) AS total, COUNT(*) FILTER
                        (WHERE status='matched' OR (
                            status='explained_legacy_bug' AND decision_by IS NOT NULL
                            AND decision_at IS NOT NULL AND decision_note IS NOT NULL
                        )) AS closed
                    FROM reconciliation_runs
                    WHERE tenant_id=:tenant AND created_at >= NOW() - INTERVAL '30 days'
                    """
                    ),
                    {"tenant": context.tenant_id},
                )
            )
            .mappings()
            .one()
        )
        drafts = (
            (
                await connection.execute(
                    text(
                        """
                    SELECT created_at, official_at
                    FROM metric_drafts
                    WHERE tenant_id=:tenant AND created_at >= NOW() - INTERVAL '30 days'
                    """
                    ),
                    {"tenant": context.tenant_id},
                )
            )
            .mappings()
            .all()
        )
        export_views = (
            (
                await connection.execute(
                    text(
                        """
                    SELECT COUNT(*) FILTER (WHERE event_type='csv_export') AS exports,
                           COUNT(*) FILTER (WHERE event_type='dashboard_view') AS views,
                           COUNT(*) FILTER (WHERE event_type='client_aborted'
                               AND attributes->>'measurement'='warehouse_interrupt_v2') AS aborted,
                           COUNT(*) FILTER (WHERE event_type='warehouse_cancelled'
                               AND attributes->>'measurement'='warehouse_interrupt_v2') AS stopped,
                           COUNT(*) FILTER (WHERE event_type='session_closed'
                               AND attributes->>'telemetry_schema'='2') AS closed_sessions,
                           COUNT(*) FILTER (WHERE event_type='session_closed'
                               AND attributes->>'telemetry_schema'='2'
                               AND attributes->>'spinner_active'='true') AS abandoned
                    FROM product_events
                    WHERE tenant_id=:tenant AND created_at >= NOW() - INTERVAL '30 days'
                    """
                    ),
                    {"tenant": context.tenant_id},
                )
            )
            .mappings()
            .one()
        )
        dashboard_rows = (
            (
                await connection.execute(
                    text(
                        """
                        SELECT id, definition, certification, updated_at
                        FROM dashboards
                        WHERE tenant_id=:tenant
                          AND (certification <> 'sandbox' OR expires_at IS NULL
                               OR expires_at > NOW())
                        """
                    ),
                    {"tenant": context.tenant_id},
                )
            ).mappings().all()
        )
        tile_views = (
            (
                await connection.execute(
                    text(
                        """
                        SELECT DISTINCT attributes->>'dashboard_id' AS dashboard_id,
                                        attributes->>'tile_id' AS tile_id
                        FROM product_events
                        WHERE tenant_id=:tenant AND event_type='tile_view'
                          AND created_at >= NOW() - INTERVAL '60 days'
                        """
                    ),
                    {"tenant": context.tenant_id},
                )
            ).mappings().all()
        )
        observation_start = (
            await connection.execute(
                text(
                    """
                    SELECT MIN(created_at) FROM product_events
                    WHERE tenant_id=:tenant AND event_type='dashboard_view'
                      AND attributes->>'telemetry_schema'='2'
                      AND attributes->>'inventory_supported'='true'
                    """
                ),
                {"tenant": context.tenant_id},
            )
        ).scalar_one()
        unclosed_sessions = (
            await connection.execute(
                text(
                    """
                    SELECT COUNT(*) FROM product_events opened
                    WHERE opened.tenant_id=:tenant AND opened.event_type='dashboard_view'
                      AND opened.attributes->>'telemetry_schema'='2'
                      AND opened.created_at >= NOW() - INTERVAL '30 days'
                      AND NOT EXISTS (
                          SELECT 1 FROM product_events closed
                          WHERE closed.tenant_id=opened.tenant_id
                            AND closed.subject_id=opened.subject_id
                            AND closed.event_type='session_closed'
                            AND closed.attributes->>'session_id'=
                                opened.attributes->>'session_id'
                      )
                    """
                ),
                {"tenant": context.tenant_id},
            )
        ).scalar_one()
        latest_canary = (
            (
                await connection.execute(
                    text(
                        """
                        SELECT attributes, created_at FROM product_events
                        WHERE tenant_id=:tenant AND event_type='security_canary_result'
                          AND created_at >= NOW() - INTERVAL '30 days'
                        ORDER BY created_at DESC, id DESC LIMIT 1
                        """
                    ),
                    {"tenant": context.tenant_id},
                )
            ).mappings().first()
        )
    counts = {row["event_type"]: int(row["count"]) for row in event_counts}
    insight_row = next((row for row in event_counts if row["event_type"] == "insight"), None)
    insight_median = insight_row["median_ms"] if insight_row is not None else None
    insight_samples = int(insight_row["insight_samples"]) if insight_row is not None else 0
    completed = int(query_metrics["completed"])
    fast = int(query_metrics["fast_path"])
    cancel_attempts = int(export_views["aborted"])
    stopped = int(export_views["stopped"])
    reconciliation_total = int(recon["total"])
    now = datetime.now(UTC)
    mature_drafts = [row for row in drafts if _five_business_day_deadline(row["created_at"]) <= now]
    converted_drafts = [
        row
        for row in mature_drafts
        if row["official_at"] is not None
        and row["official_at"] <= _five_business_day_deadline(row["created_at"])
    ]
    freshness_total = int(query_metrics["freshness_total"])
    closed_sessions = int(export_views["closed_sessions"])
    semantic = await request.app.state.query_executor.semantic_for_tenant(context.tenant_id)
    missing_inventories = 0
    active_tiles = 0
    certified_tiles = 0
    executive_tiles = 0
    executive_certified = 0
    eligible_tiles: set[tuple[str, str]] = set()
    seen_tiles = {(row["dashboard_id"], row["tile_id"]) for row in tile_views}
    for dashboard in dashboard_rows:
        inventory = _tile_inventory(dashboard["definition"])
        if inventory is None:
            missing_inventories += 1
            continue
        is_executive = dashboard["definition"].get("audience") == "executive"
        for tile in inventory:
            active_tiles += 1
            model = semantic.models.get(tile.model)
            known_metrics = {metric["name"] for metric in model["metrics"]} if model else set()
            certified = bool(
                model
                and model["model"].get("tier") in {"operational", "regulated"}
                and set(tile.metrics).issubset(known_metrics)
            )
            certified_tiles += int(certified)
            if is_executive:
                executive_tiles += 1
                executive_certified += int(certified)
            if (
                dashboard["certification"] in {"operational", "regulated"}
                and dashboard["updated_at"] <= now - timedelta(days=60)
            ):
                eligible_tiles.add((str(dashboard["id"]), tile.id))
    inventory_complete = missing_inventories == 0
    dead_available = bool(
        inventory_complete
        and eligible_tiles
        and observation_start
        and observation_start <= now - timedelta(days=60)
    )
    dead_count = len(eligible_tiles - seen_tiles)
    canary_checks: dict[str, bool] | None = None
    if latest_canary is not None:
        attributes = latest_canary["attributes"]
        checks = attributes.get("checks") if isinstance(attributes, dict) else None
        required_checks = {
            "tenant_isolation", "masking", "authorized_unmask", "masked_filter_blocked"
        }
        if (
            isinstance(attributes, dict)
            and attributes.get("suite") == "synthetic_orders_v1"
            and attributes.get("semantic_version") == semantic.semantic_version
            and isinstance(checks, dict)
            and set(checks) == required_checks
            and all(isinstance(value, bool) for value in checks.values())
        ):
            canary_checks = checks
    # Missing event sources are represented as unknown, never as a healthy zero.
    health: dict[str, Any] = {
        "window": {"days": 30, "timezone": "UTC"},
        "system": {
            "live_query_p95_ms": {
                "value": query_metrics["live_p95_ms"],
                "target": 3000,
                "unit": "ms",
                "source": "completed live dashboard queries",
                "state": "measured" if query_metrics["live_p95_ms"] is not None else "unknown",
            },
            "interactive_slice_p95_ms": {
                "value": query_metrics["fast_p95_ms"],
                "target": 250,
                "unit": "ms",
                "source": "completed cached or rollup dashboard queries",
                "state": "measured" if query_metrics["fast_p95_ms"] is not None else "unknown",
            },
            "fast_path_ratio": {
                "value": fast / completed if completed else None,
                "target": 0.75,
                "unit": "ratio",
                "numerator": fast,
                "denominator": completed,
                "source": "completed dashboard queries",
                "state": "measured" if completed else "unknown",
            },
            "cancellation_efficiency": {
                "value": stopped / cancel_attempts if cancel_attempts else None,
                "target": 0.95,
                "unit": "ratio",
                "numerator": stopped,
                "denominator": cancel_attempts,
                "source": "client disconnects and observed warehouse interruptions",
                "state": "measured" if cancel_attempts else "unknown",
            },
        },
        "governance": {
            "semantic_coverage": {
                "value": (
                    certified_tiles / active_tiles if active_tiles and inventory_complete else None
                ),
                "target": 0.9,
                "unit": "ratio",
                "numerator": certified_tiles,
                "denominator": active_tiles,
                "missing_inventories": missing_inventories,
                "source": "active dashboard tile inventories and current tenant semantic bundle",
                "state": "measured" if active_tiles and inventory_complete else "unknown",
            },
            "executive_semantic_coverage": {
                "value": (
                    executive_certified / executive_tiles
                    if executive_tiles and inventory_complete
                    else None
                ),
                "target": 1.0,
                "unit": "ratio",
                "numerator": executive_certified,
                "denominator": executive_tiles,
                "source": "active dashboards marked for executive audiences",
                "state": "measured" if executive_tiles and inventory_complete else "unknown",
            },
            "freshness_compliance": {
                "value": (
                    int(query_metrics["freshness_met"]) / freshness_total
                    if freshness_total
                    else None
                ),
                "target": 0.99,
                "unit": "ratio",
                "numerator": int(query_metrics["freshness_met"]),
                "denominator": freshness_total,
                "source": "completed dashboard query results",
                "state": "measured" if freshness_total else "unknown",
            },
            "reconciliation_match_rate": {
                "value": int(recon["closed"]) / reconciliation_total
                if reconciliation_total
                else None,
                "target": 1.0,
                "unit": "ratio",
                "numerator": int(recon["closed"]),
                "denominator": reconciliation_total,
                "source": "reconciliation runs",
                "state": "measured" if reconciliation_total else "unknown",
            },
            "security_canary_pass_rate": {
                "value": (
                    sum(canary_checks.values()) / len(canary_checks) if canary_checks else None
                ),
                "target": 1.0,
                "unit": "ratio",
                "numerator": sum(canary_checks.values()) if canary_checks else 0,
                "denominator": len(canary_checks) if canary_checks else 0,
                "source": "latest synthetic compiler and DuckDB security canary",
                "state": "measured" if canary_checks else "unknown",
            },
        },
        "adoption": {
            "time_to_first_insight_median_ms": {
                "value": insight_median,
                "unit": "ms",
                "sample_size": insight_samples,
                "source": "client-reported first insight per dashboard session",
                "state": "measured" if insight_median is not None else "unknown",
            },
            "csv_export_to_view_ratio": {
                "value": int(export_views["exports"]) / int(export_views["views"])
                if int(export_views["views"])
                else None,
                "alert_threshold": 0.15,
                "unit": "ratio",
                "numerator": int(export_views["exports"]),
                "denominator": int(export_views["views"]),
                "source": "CSV exports and dashboard opens",
                "state": "measured" if int(export_views["views"]) else "unknown",
            },
            "spinner_abandonment_rate": {
                "value": (
                    int(export_views["abandoned"]) / closed_sessions if closed_sessions else None
                ),
                "target": 0.02,
                "unit": "ratio",
                "numerator": int(export_views["abandoned"]),
                "denominator": closed_sessions,
                "unclosed_sessions": int(unclosed_sessions),
                "source": "observed dashboard session closes",
                "state": "measured" if closed_sessions else "unknown",
            },
            "dead_tile_ratio": {
                "value": dead_count / len(eligible_tiles) if dead_available else None,
                "target_window_days": 60,
                "unit": "ratio",
                "numerator": dead_count if dead_available else 0,
                "denominator": len(eligible_tiles) if dead_available else 0,
                "source": "published mature tiles; earliest supported session at least 60 days ago",
                "state": "measured" if dead_available else "unknown",
            },
            "draft_to_official_conversion": {
                "value": (len(converted_drafts) / len(mature_drafts) if mature_drafts else None),
                "window_business_days": 5,
                "unit": "ratio",
                "numerator": len(converted_drafts),
                "denominator": len(mature_drafts),
                "source": "mature metric drafts",
                "state": "measured" if mature_drafts else "unknown",
            },
        },
        "event_counts": counts,
    }
    alerts: list[str] = []
    for group in ("system", "governance", "adoption"):
        for name, metric in health[group].items():
            value = metric["value"]
            target = metric.get("target")
            alert_threshold = metric.get("alert_threshold")
            if value is None or target is None:
                exceeded = False
            elif name == "spinner_abandonment_rate":
                exceeded = value >= target
            elif name in {"live_query_p95_ms", "interactive_slice_p95_ms"}:
                exceeded = value > target
            else:
                exceeded = value < target
            exceeded = exceeded or (
                value > alert_threshold
                if value is not None and alert_threshold is not None
                else False
            )
            if exceeded:
                metric["state"] = "breached"
                alerts.append(f"{name} breached its configured threshold")
    health["alerts"] = alerts
    return health
