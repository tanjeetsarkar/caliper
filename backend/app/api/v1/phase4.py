import asyncio
import base64
import copy
import csv
import hashlib
import hmac
import io
import json
import logging
import re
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
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlglot import exp, parse_one

from app.api.dependencies import require_scope, security_context_dependency
from app.core.contracts import QueryIntent, QueryJob, SecurityContext
from app.core.errors import (
    ModelValidationError,
    PolicyViolation,
    UnknownSemanticFieldError,
)
from app.router.executor import FreshnessUnavailableError, QueryExecutor
from app.router.job_queue import PostgresJobQueue
from app.semantic.loader import SemanticLoader

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["phase4"])
_DECISION_ROLES = {"compliance_checker", "semantic_steward"}
_MAX_FROZEN_RESULT_BYTES = 1_000_000
_EVENT_TYPES = {
    "dashboard_view",
    "insight",
    "spinner_abandonment",
    "client_aborted",
}


class DraftCreate(BaseModel):
    model: str = Field(min_length=1, max_length=128)
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{1,62}$")
    label: str = Field(min_length=1, max_length=128)
    source_metric: str = Field(min_length=1, max_length=128)
    aggregation: Literal["sum", "avg"]
    owner: str = Field(min_length=1, max_length=128)
    stakeholder_summary: str = Field(min_length=1, max_length=1000)
    analyst_guidance: str = Field(min_length=1, max_length=1000)
    glossary_refs: list[str] = Field(min_length=1, max_length=12)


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
    event_type: Literal["dashboard_view", "insight", "spinner_abandonment"]
    model_name: str | None = Field(default=None, max_length=128)
    duration_ms: int | None = Field(default=None, ge=0, le=86_400_000)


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


def _five_business_day_deadline(created_at: datetime) -> datetime:
    deadline = created_at
    business_days = 0
    while business_days < 5:
        deadline += timedelta(days=1)
        if deadline.weekday() < 5:
            business_days += 1
    return deadline


def _semantic_model(request: Request, model_name: str) -> dict[str, Any]:
    semantic: SemanticLoader = request.app.state.semantic
    try:
        return semantic.get_model(model_name)
    except ModelValidationError as exc:
        raise HTTPException(status_code=404, detail="Semantic model not found") from exc


def _model_document(request: Request, model_name: str) -> dict[str, Any]:
    semantic: SemanticLoader = request.app.state.semantic
    for path in sorted((semantic.root / "models").glob("*.yaml")):
        try:
            document = yaml.safe_load(path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as exc:
            raise HTTPException(status_code=500, detail="Could not read semantic model") from exc
        if isinstance(document, dict) and document.get("model", {}).get("name") == model_name:
            return document
    raise HTTPException(status_code=404, detail="Semantic model source not found")


def _make_metric(request: Request, payload: DraftCreate) -> dict[str, Any]:
    model = _semantic_model(request, payload.model)
    metrics = {metric["name"]: metric for metric in model.get("metrics", [])}
    if payload.name in metrics:
        raise HTTPException(status_code=409, detail="Metric name already exists in the model")
    source = metrics.get(payload.source_metric)
    if source is None or source.get("type") not in {"sum", "avg"}:
        raise HTTPException(
            status_code=422,
            detail="Draft source must be an existing sum or average metric",
        )
    try:
        expression = parse_one(source["sql"], read="duckdb")
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=422, detail="Source metric is not a simple field") from exc
    if not isinstance(expression, exp.Column):
        raise HTTPException(status_code=422, detail="Source metric is not a simple field")
    masked = set(model.get("security", {}).get("masked_columns", []))
    if expression.name in masked:
        raise HTTPException(status_code=403, detail="Masked fields cannot be drafted")
    glossary_ids = {term["id"] for term in request.app.state.semantic.glossary["terms"]}
    if set(payload.glossary_refs) - glossary_ids:
        raise HTTPException(status_code=422, detail="Draft references an unknown glossary term")
    sql = f"{payload.aggregation.upper()}({expression.sql(dialect='duckdb')})"
    return {
        "name": payload.name,
        "label": payload.label,
        "type": "derived",
        "sql": sql,
        "direction": source.get("direction"),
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
) -> None:
    async with request.app.state.metadata_engine.begin() as connection:
        await connection.execute(
            text(
                """
                INSERT INTO product_events
                    (id, tenant_id, subject_id, event_type, model_name, source_surface,
                     duration_ms, attributes)
                VALUES (:id, :tenant, :subject, :event, :model, :surface, :duration,
                        CAST(:attributes AS JSONB))
                """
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


async def _execute(
    request: Request,
    intent: QueryIntent,
    context: SecurityContext,
    source_surface: str,
    *,
    preserve_decimal: bool = False,
) -> Any:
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
        return await executor.execute(intent, context, preserve_decimal=preserve_decimal)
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


def _github_request(
    token: str,
    method: str,
    path: str,
    body: dict[str, Any] | None = None,
) -> Any:
    request = urllib.request.Request(
        f"https://api.github.com{path}",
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
        with urllib.request.urlopen(request, timeout=15) as response:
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
    drafts_path: str,
    draft_id: str,
    title: str,
    content: str,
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
    path = f"{drafts_path.rstrip('/')}/{draft_id}.yaml"
    file_path = urllib.parse.quote(path, safe="/")
    file_endpoint = f"/repos/{repository}/contents/{file_path}"
    file_sha = None
    try:
        existing = _github_request(token, "GET", f"{file_endpoint}?ref={branch}")
        file_sha = existing.get("sha")
    except RuntimeError as exc:
        if "HTTP 404" not in str(exc):
            raise
    put_body: dict[str, Any] = {
        "message": f"Propose metric: {title}",
        "content": base64.b64encode(content.encode()).decode(),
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


async def _yaml_for_draft(request: Request, draft: dict[str, Any]) -> str:
    document = _model_document(request, draft["model_name"])
    definitions = draft["definition"]
    metric = {
        "name": definitions["name"],
        "label": definitions["label"],
        "type": "derived",
        "sql": definitions["sql"],
        "direction": definitions.get("direction"),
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
                (temporary_root / name).write_bytes(
                    (request.app.state.semantic.root / name).read_bytes()
                )
            SemanticLoader(temporary_root).load()
        return yaml_text
    except (OSError, yaml.YAMLError) as exc:
        raise HTTPException(status_code=500, detail="Could not validate draft YAML") from exc
    except ModelValidationError as exc:
        raise HTTPException(status_code=422, detail=f"Draft YAML is invalid: {exc}") from exc


@router.post("/drafts", status_code=201)
async def create_draft(
    payload: DraftCreate,
    request: Request,
    context: SecurityContext = security_context_dependency,
) -> dict[str, Any]:
    require_scope(context, "metric_draft:create")
    _semantic_model(request, payload.model)
    metric = _make_metric(request, payload)
    draft_id = uuid.uuid4()
    definition = {
        **metric,
        "source_metric": payload.source_metric,
        "aggregation": payload.aggregation,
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
                       provider_url, created_at, updated_at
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
    if payload.intent.model != row["model_name"]:
        raise HTTPException(status_code=422, detail="Preview intent model does not match draft")
    semantic: SemanticLoader = request.app.state.semantic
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
    yaml_text = await _yaml_for_draft(request, dict(row))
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
            return {"status": "proposed", "pull_request_url": row["provider_url"]}
        if row["status"] == "rejected":
            raise HTTPException(status_code=409, detail="Rejected drafts cannot be proposed")
        await connection.execute(
            text(
                """
                UPDATE metric_drafts
                SET provider_key=:key, status='proposed', updated_at=NOW()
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
    model = _semantic_model(request, row["model_name"])
    regulated_approved = row["status"] == "approved"
    if model["model"].get("tier", "operational") == "regulated" and not regulated_approved:
        async with request.app.state.metadata_engine.connect() as connection:
            existing = (
                (
                    await connection.execute(
                        text(
                            """
                        SELECT id, status FROM approval_requests
                        WHERE tenant_id=:tenant AND artifact_type='metric_draft'
                          AND artifact_ref=:draft
                        ORDER BY created_at DESC LIMIT 1
                        """
                        ),
                        {"tenant": context.tenant_id, "draft": str(draft_id)},
                    )
                )
                .mappings()
                .first()
            )
        if existing and existing["status"] == "pending":
            return {"status": "pending_approval", "approval_id": str(existing["id"])}
        if existing and existing["status"] == "rejected":
            raise HTTPException(status_code=409, detail="Draft proposal was rejected")
        approval_id = uuid.uuid4()
        artifact = {"draft_id": str(draft_id), "definition": row["definition"]}
        async with request.app.state.metadata_engine.begin() as connection:
            await connection.execute(
                text(
                    """
                    INSERT INTO approval_requests
                        (id, tenant_id, maker_user_id, status, payload, artifact_type,
                         artifact_ref, artifact_digest, diff_summary_json)
                    VALUES (:id, :tenant, :maker, 'pending', CAST(:payload AS JSONB),
                            'metric_draft', :ref, :digest, CAST(:summary AS JSONB))
                    """
                ),
                {
                    "id": approval_id,
                    "tenant": context.tenant_id,
                    "maker": context.subject,
                    "payload": _json(artifact),
                    "ref": str(draft_id),
                    "digest": _digest(artifact),
                    "summary": _json({"title": payload.title, "metric": row["metric_name"]}),
                },
            )
        await _record_event(request, context, "draft_proposed", model_name=row["model_name"])
        return {"status": "pending_approval", "approval_id": str(approval_id)}
    yaml_text = await _yaml_for_draft(request, dict(row))
    try:
        pull_url = await asyncio.to_thread(
            _github_propose,
            settings.github_token.get_secret_value(),
            settings.github_repository,
            settings.github_base_branch,
            settings.github_drafts_path,
            str(draft_id),
            payload.title,
            yaml_text,
        )
    except (RuntimeError, ValueError) as exc:
        async with request.app.state.metadata_engine.begin() as connection:
            await connection.execute(
                text(
                    """
                    UPDATE metric_drafts
                    SET status='draft', provider_key=NULL, updated_at=NOW()
                    WHERE id=:id AND tenant_id=:tenant AND owner_id=:owner
                      AND provider_url IS NULL
                    """
                ),
                {"id": draft_id, "tenant": context.tenant_id, "owner": context.subject},
            )
        logger.warning("GitHub metric draft proposal failed: %s", exc)
        raise HTTPException(status_code=502, detail="GitHub proposal failed; retry safely") from exc
    async with request.app.state.metadata_engine.begin() as connection:
        await connection.execute(
            text(
                """
                UPDATE metric_drafts
                SET provider_url=:url, status='proposed', updated_at=NOW()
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
    draft_id = uuid.UUID(match.group(1))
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
        model = request.app.state.semantic.get_model(row["model_name"])
        if model["model"].get("tier", "operational") == "regulated":
            approval = (
                await connection.execute(
                    text(
                        """
                        SELECT 1 FROM approval_requests
                        WHERE tenant_id=:tenant AND artifact_type='metric_draft'
                          AND artifact_ref=:draft AND status='approved'
                        """
                    ),
                    {"tenant": row["tenant_id"], "draft": str(draft_id)},
                )
            ).first()
            if approval is None:
                await connection.execute(
                    text(
                        """
                        INSERT INTO product_events
                            (id, tenant_id, subject_id, event_type, model_name, source_surface)
                        VALUES (:id, :tenant, :subject, 'unapproved_regulated_merge',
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
                SET status='merged', official_at=NOW(), updated_at=NOW()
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
        if payload.decision == "approved" and row["artifact_type"] == "snapshot_freeze":
            artifact = row["payload"]
            if _digest(artifact) != row["artifact_digest"]:
                raise HTTPException(status_code=409, detail="Snapshot artifact digest changed")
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
                    "model": artifact["intent"]["model"],
                    "as_of": artifact["intent"]["as_of_date"],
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
        if row["artifact_type"] == "metric_draft":
            await connection.execute(
                text(
                    """
                    UPDATE metric_drafts SET status=:status, updated_at=NOW()
                    WHERE id=:draft AND tenant_id=:tenant
                    """
                ),
                {
                    "status": payload.decision,
                    "draft": row["artifact_ref"],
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
        "result": result.model_dump(mode="json"),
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
    return dict(row)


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
    async with request.app.state.metadata_engine.connect() as connection:
        rows = await connection.execute(
            text(
                """
                SELECT id, model_name, metric_name, legacy_source_label, period_label,
                       legacy_value, caliper_value, status, decision_by, decision_at,
                       decision_note, semantic_version, generation, created_at
                FROM reconciliation_runs WHERE tenant_id=:tenant
                ORDER BY created_at DESC LIMIT 500
                """
            ),
            {"tenant": context.tenant_id},
        )
        return [dict(row) for row in rows.mappings()]


@router.post("/reconciliations/{run_id}/explain")
async def explain_reconciliation(
    run_id: uuid.UUID,
    payload: ReconciliationDecision,
    request: Request,
    context: SecurityContext = security_context_dependency,
) -> dict[str, Any]:
    require_scope(context, "reconciliation:decide")
    if not context.roles.intersection(_DECISION_ROLES):
        raise HTTPException(status_code=403, detail="A qualified reviewer role is required")
    async with request.app.state.metadata_engine.begin() as connection:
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
    async with request.app.state.metadata_engine.connect() as connection:
        row = (
            (
                await connection.execute(
                    text(
                        """
                    SELECT COUNT(*) AS total,
                           COUNT(*) FILTER (
                               WHERE status IN ('matched','explained_legacy_bug')
                           ) AS closed
                    FROM reconciliation_runs WHERE tenant_id=:tenant
                    """
                    ),
                    {"tenant": context.tenant_id},
                )
            )
            .mappings()
            .one()
        )
    total = int(row["total"])
    return {
        "total": total,
        "closed": int(row["closed"]),
        "match_rate": (int(row["closed"]) / total) if total else None,
        "ready": total > 0 and int(row["closed"]) == total,
    }


def _csv_cell(value: Any) -> str:
    if value is None:
        return ""
    text_value = str(value)
    if isinstance(value, str) and text_value.lstrip().startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + text_value
    return text_value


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
            job_id = await queue.enqueue(export_intent, context)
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
    if payload.model_name and payload.model_name not in request.app.state.semantic.models:
        raise HTTPException(status_code=422, detail="Unknown semantic model")
    await _record_event(
        request,
        context,
        payload.event_type,
        model_name=payload.model_name,
        source_surface="dashboard",
        duration_ms=payload.duration_ms,
    )
    return {"status": "recorded"}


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
                    SELECT COUNT(*) FILTER (WHERE status='completed') AS completed,
                           COUNT(*) FILTER (
                               WHERE source_surface='dashboard_tile'
                           ) AS dashboard_attempts,
                           percentile_cont(0.95) WITHIN GROUP (ORDER BY total_ms)
                               FILTER (WHERE status='completed') AS p95_ms,
                           COUNT(*) FILTER (WHERE status='completed' AND
                               (cache_status IN ('hit_fresh','hit_stale','coalesced')
                                OR served_via_rollup)) AS fast_path,
                           COUNT(*) FILTER (
                               WHERE status='completed'
                                 AND details->>'freshness_status' IN ('fresh','stale')
                           ) AS freshness_total,
                           COUNT(*) FILTER (WHERE status='completed' AND
                               details->>'freshness_status'='fresh') AS freshness_met
                    FROM query_audit_logs
                    WHERE tenant_id=:tenant AND created_at >= NOW() - INTERVAL '30 days'
                    """
                    ),
                    {"tenant": context.tenant_id},
                )
            )
            .mappings()
            .all()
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
                               ) AS median_ms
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
                           COUNT(*) FILTER (WHERE event_type='client_aborted') AS aborted,
                           COUNT(*) FILTER (WHERE event_type='warehouse_cancelled') AS stopped,
                           COUNT(*) FILTER (WHERE event_type='spinner_abandonment') AS abandoned,
                           COUNT(*) FILTER (WHERE event_type='insight') AS insights,
                           COUNT(*) FILTER (WHERE event_type='dashboard_view') AS opened,
                           COUNT(*) FILTER (WHERE event_type='dead_tile_view') AS dead_tiles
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
    counts = {row["event_type"]: int(row["count"]) for row in event_counts}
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
    # Missing event sources are represented as unknown, never as a healthy zero.
    health: dict[str, Any] = {
        "window": {"days": 30, "timezone": "UTC"},
        "system": {
            "live_query_p95_ms": {
                "value": query_metrics["p95_ms"],
                "target": 3000,
                "state": "measured" if query_metrics["p95_ms"] is not None else "unknown",
            },
            "fast_path_ratio": {
                "value": fast / completed if completed else None,
                "target": 0.75,
                "state": "measured" if completed else "unknown",
            },
            "cancellation_efficiency": {
                "value": stopped / cancel_attempts if cancel_attempts else None,
                "target": 0.95,
                "state": "measured" if cancel_attempts else "unknown",
            },
        },
        "governance": {
            "semantic_coverage": {"value": None, "target": 0.9, "state": "unknown"},
            "freshness_compliance": {
                "value": (
                    int(query_metrics["freshness_met"]) / freshness_total
                    if freshness_total
                    else None
                ),
                "target": 0.99,
                "state": "measured" if freshness_total else "unknown",
            },
            "reconciliation_match_rate": {
                "value": int(recon["closed"]) / reconciliation_total
                if reconciliation_total
                else None,
                "target": 1.0,
                "state": "measured" if reconciliation_total else "unknown",
            },
            "security_canary_pass_rate": {"value": None, "target": 1.0, "state": "unknown"},
        },
        "adoption": {
            "time_to_first_insight_median_ms": {
                "value": next(
                    (
                        row["median_ms"]
                        for row in event_counts
                        if row["event_type"] == "insight" and row["median_ms"] is not None
                    ),
                    None,
                ),
                "state": (
                    "measured"
                    if any(
                        row["event_type"] == "insight" and row["median_ms"] is not None
                        for row in event_counts
                    )
                    else "unknown"
                ),
            },
            "csv_export_to_view_ratio": {
                "value": int(export_views["exports"]) / int(export_views["views"])
                if int(export_views["views"])
                else None,
                "alert_threshold": 0.15,
                "state": "measured" if int(export_views["views"]) else "unknown",
            },
            "spinner_abandonment_rate": {
                "value": int(export_views["abandoned"]) / int(query_metrics["dashboard_attempts"])
                if int(query_metrics["dashboard_attempts"])
                else None,
                "target": 0.02,
                "state": "measured" if int(query_metrics["dashboard_attempts"]) else "unknown",
            },
            "dead_tile_ratio": {"value": None, "target_window_days": 60, "state": "unknown"},
            "draft_to_official_conversion": {
                "value": (len(converted_drafts) / len(mature_drafts) if mature_drafts else None),
                "window_business_days": 5,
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
            exceeded = (
                value > target
                if name == "live_query_p95_ms" and value is not None and target is not None
                else value < target
                if value is not None and target is not None
                else False
            )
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
