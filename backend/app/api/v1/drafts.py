"""Metric drafts: propose a new metric, preview it, then send it to Git for review.

A draft lives in Caliper until it is submitted. Submitting writes the changed
model YAML as a commit on the branch ``caliper/drafts/<metric>`` and pushes it
to the semantic repository. Reviewing and merging happens with your normal Git
tooling; once merged, a steward makes the new version live under *Changes*.
"""

import asyncio
import copy
import json
import uuid
from datetime import UTC, datetime
from typing import Any, Literal

import yaml
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlglot import exp, parse_one
from sqlglot.errors import ParseError

from app.api.dependencies import require_scope, security_context_dependency
from app.api.tenants import ensure_tenant
from app.api.v1._run import run_interactive
from app.core.contracts import QueryDimension, QueryIntent, QueryResult, SecurityContext
from app.core.errors import ModelValidationError, SemanticBundleUnavailable
from app.gitrepo import GitError
from app.semantic.loader import SemanticLoader
from app.semantic.state import SemanticState
from app.semantic.validation import load_and_validate

router = APIRouter(prefix="/api/v1/drafts", tags=["drafts"])


class DraftCreate(BaseModel):
    model: str = Field(min_length=1, max_length=128)
    name: str = Field(pattern=r"^[a-z][a-z0-9_]{1,62}$")
    label: str = Field(min_length=1, max_length=128)
    aggregation: Literal["sum", "avg", "ratio"]
    source_metric: str = Field(min_length=1, max_length=128)
    denominator_metric: str | None = Field(default=None, min_length=1, max_length=128)
    stakeholder_summary: str = Field(min_length=1, max_length=1000)
    analyst_guidance: str | None = Field(default=None, max_length=1000)
    owner: str | None = Field(default=None, max_length=128)
    glossary_refs: list[str] = Field(default_factory=list, max_length=12)

    @model_validator(mode="after")
    def validate_denominator(self) -> "DraftCreate":
        if (self.aggregation == "ratio") != (self.denominator_metric is not None):
            raise ValueError("Choose a denominator metric for ratios (and only for ratios)")
        return self


class DraftPreview(BaseModel):
    intent: QueryIntent | None = None


class Draft(BaseModel):
    id: uuid.UUID
    name: str
    label: str
    model: str
    status: Literal["draft", "submitted"]
    yaml: str
    definition: dict[str, Any]
    branch: str | None
    commit: str | None
    created_by: str
    created_at: datetime
    submitted_at: datetime | None


class DraftList(BaseModel):
    drafts: list[Draft]


class DraftSubmission(BaseModel):
    branch: str
    commit: str
    pushed: bool
    remote: str | None
    message: str


def _state(request: Request) -> SemanticState:
    state: SemanticState | None = getattr(request.app.state, "semantic_state", None)
    if state is None:
        raise HTTPException(status_code=503, detail="The semantic Git repository is not set up")
    return state


def make_metric(semantic: SemanticLoader, payload: DraftCreate) -> dict[str, Any]:
    try:
        model = semantic.get_model(payload.model)
    except ModelValidationError as exc:
        raise HTTPException(status_code=404, detail=f"Unknown model {payload.model}") from exc
    metrics = {metric["name"]: metric for metric in model.get("metrics", [])}
    if payload.name in metrics:
        raise HTTPException(status_code=409, detail="A metric with this name already exists")
    masked = set(model.get("security", {}).get("masked_columns", []))

    def source_field(name: str, allowed: set[str]) -> tuple[dict[str, Any], exp.Column]:
        source = metrics.get(name)
        if source is None or source.get("type") not in allowed:
            raise HTTPException(
                status_code=422, detail=f"{name} cannot be used as a source for this draft"
            )
        try:
            expression = parse_one(source["sql"], read="duckdb")
        except (KeyError, ValueError, ParseError) as exc:
            raise HTTPException(
                status_code=422, detail=f"{name} is not based on a single column"
            ) from exc
        if not isinstance(expression, exp.Column):
            raise HTTPException(status_code=422, detail=f"{name} is not based on a single column")
        if expression.name in masked:
            raise HTTPException(status_code=403, detail="Masked (PII) columns cannot be used")
        return source, expression

    source_types = {"sum", "avg", "count", "count_distinct"}
    allowed = source_types if payload.aggregation == "ratio" else {"sum", "avg"}
    source, expression = source_field(payload.source_metric, allowed)
    glossary_ids = {term["id"] for term in semantic.glossary["terms"]}
    unknown = sorted(set(payload.glossary_refs) - glossary_ids)
    if unknown:
        raise HTTPException(
            status_code=422, detail=f"Unknown glossary terms: {', '.join(unknown)}"
        )

    def aggregate(metric: dict[str, Any], column: exp.Column) -> str:
        column_sql = column.sql(dialect="duckdb")
        if metric["type"] == "count_distinct":
            return f"COUNT(DISTINCT {column_sql})"
        return f"{metric['type'].upper()}({column_sql})"

    if payload.aggregation == "ratio":
        assert payload.denominator_metric is not None
        denominator, denominator_expression = source_field(payload.denominator_metric, source_types)
        sql = (
            f"1.0 * {aggregate(source, expression)} / "
            f"NULLIF({aggregate(denominator, denominator_expression)}, 0)"
        )
    else:
        sql = f"{payload.aggregation.upper()}({expression.sql(dialect='duckdb')})"
    terminology: dict[str, Any] = {"stakeholder": payload.stakeholder_summary}
    if payload.analyst_guidance:
        terminology["analyst"] = payload.analyst_guidance
    if payload.glossary_refs:
        terminology["glossary_refs"] = payload.glossary_refs
    metric: dict[str, Any] = {
        "name": payload.name,
        "label": payload.label,
        "type": "derived",
        "sql": sql,
    }
    direction = None if payload.aggregation == "ratio" else source.get("direction")
    if direction:
        metric["direction"] = direction
    if payload.owner:
        metric["owner"] = payload.owner
    metric["terminology"] = terminology
    return metric


def files_with_metric(
    semantic: SemanticLoader, model_name: str, metric: dict[str, Any]
) -> tuple[str, dict[str, bytes]]:
    """Return the model file path and the full bundle with ``metric`` appended to the model."""
    try:
        document = copy.deepcopy(semantic.documents[model_name])
        path = semantic.model_paths[model_name]
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Unknown model {model_name}") from exc
    metrics = document["model"].setdefault("metrics", [])
    if any(item.get("name") == metric["name"] for item in metrics):
        raise HTTPException(status_code=409, detail="A metric with this name already exists")
    metrics.append(metric)
    content = yaml.safe_dump(document, sort_keys=False, allow_unicode=True).encode("utf-8")
    return path, {**semantic.source_files, path: content}


def _draft(row: Any) -> Draft:
    definition = row["definition"]
    if isinstance(definition, str):
        definition = json.loads(definition)
    return Draft(
        id=row["id"],
        name=row["metric_name"],
        label=definition.get("label", row["metric_name"]),
        model=row["model_name"],
        status=row["status"],
        yaml=yaml.safe_dump([definition], sort_keys=False, allow_unicode=True),
        definition=definition,
        branch=row["branch"],
        commit=row["commit_sha"],
        created_by=row["owner_id"],
        created_at=row["created_at"],
        submitted_at=row["submitted_at"],
    )


_COLUMNS = (
    "id, owner_id, model_name, metric_name, definition, status, branch, commit_sha, "
    "created_at, submitted_at"
)


async def _load(request: Request, context: SecurityContext, draft_id: uuid.UUID) -> Any:
    async with request.app.state.metadata_engine.connect() as connection:
        row = (
            await connection.execute(
                text(f"SELECT {_COLUMNS} FROM metric_drafts WHERE id = :id AND tenant_id = :t"),
                {"id": draft_id, "t": context.tenant_id},
            )
        ).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="Draft not found")
    return row


@router.post("", status_code=201)
async def create_draft(
    payload: DraftCreate,
    request: Request,
    context: SecurityContext = security_context_dependency,
) -> Draft:
    require_scope(context, "drafts:write")
    semantic = await request.app.state.query_executor.semantic()
    metric = make_metric(semantic, payload)
    files_with_metric(semantic, payload.model, metric)
    draft_id = uuid.uuid4()
    try:
        async with request.app.state.metadata_engine.begin() as connection:
            await ensure_tenant(connection, context.tenant_id)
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
                    "definition": json.dumps(metric),
                },
            )
    except IntegrityError as exc:
        raise HTTPException(
            status_code=409, detail="There is already a draft with this name for this model"
        ) from exc
    return _draft(await _load(request, context, draft_id))


@router.get("")
async def list_drafts(
    request: Request, context: SecurityContext = security_context_dependency
) -> DraftList:
    require_scope(context, "drafts:write")
    async with request.app.state.metadata_engine.connect() as connection:
        rows = await connection.execute(
            text(
                f"SELECT {_COLUMNS} FROM metric_drafts WHERE tenant_id = :t "
                "ORDER BY updated_at DESC LIMIT 200"
            ),
            {"t": context.tenant_id},
        )
        return DraftList(drafts=[_draft(row) for row in rows.mappings()])


@router.delete("/{draft_id}", status_code=204)
async def delete_draft(
    draft_id: uuid.UUID, request: Request, context: SecurityContext = security_context_dependency
) -> Response:
    require_scope(context, "drafts:write")
    row = await _load(request, context, draft_id)
    if row["owner_id"] != context.subject:
        raise HTTPException(status_code=403, detail="Only the author can delete this draft")
    async with request.app.state.metadata_engine.begin() as connection:
        await connection.execute(
            text("DELETE FROM metric_drafts WHERE id = :id"), {"id": draft_id}
        )
    return Response(status_code=204)


@router.post("/{draft_id}/preview")
async def preview_draft(
    draft_id: uuid.UUID,
    request: Request,
    payload: DraftPreview | None = None,
    context: SecurityContext = security_context_dependency,
) -> QueryResult:
    require_scope(context, "drafts:write")
    require_scope(context, "query:execute")
    row = await _load(request, context, draft_id)
    semantic: SemanticLoader = await request.app.state.query_executor.semantic()
    definition = _draft(row).definition
    _, files = files_with_metric(semantic, row["model_name"], definition)
    try:
        overlay = await asyncio.to_thread(
            load_and_validate, files, f"{semantic.semantic_version}+draft.{draft_id}"
        )
    except ModelValidationError as exc:
        raise HTTPException(status_code=422, detail=f"The draft is not valid: {exc}") from exc
    if payload and payload.intent:
        if payload.intent.model != row["model_name"]:
            raise HTTPException(status_code=422, detail="Preview must use the draft's model")
        intent = payload.intent.model_copy(update={"metrics": [row["metric_name"]]})
    else:
        model = overlay.get_model(row["model_name"])["model"]
        time_dimension = model.get("default_time_dimension")
        intent = QueryIntent(
            model=row["model_name"],
            metrics=[row["metric_name"]],
            dimensions=[QueryDimension(name=time_dimension)] if time_dimension else [],
            limit=120,
        )
    executor = request.app.state.query_executor.with_semantic(overlay)
    try:
        return await run_interactive(executor, intent, context, "metric_draft")
    finally:
        await executor.close()


@router.post("/{draft_id}/submit")
async def submit_draft(
    draft_id: uuid.UUID, request: Request, context: SecurityContext = security_context_dependency
) -> DraftSubmission:
    require_scope(context, "drafts:write")
    row = await _load(request, context, draft_id)
    if row["owner_id"] != context.subject:
        raise HTTPException(status_code=403, detail="Only the author can submit this draft")
    state = _state(request)
    repo = state.repo
    try:
        head = await state.sync()
        semantic = await state.load(head)
    except (GitError, ModelValidationError, SemanticBundleUnavailable) as exc:
        raise HTTPException(
            status_code=409, detail=f"The latest version in Git cannot be used: {exc}"
        ) from exc
    definition = _draft(row).definition
    path, files = files_with_metric(semantic, row["model_name"], definition)
    try:
        await asyncio.to_thread(load_and_validate, files)
    except ModelValidationError as exc:
        raise HTTPException(status_code=422, detail=f"The draft is not valid: {exc}") from exc
    branch = f"caliper/drafts/{row['metric_name']}"
    author = context.display_name or context.subject
    message = (
        f"Add metric {row['metric_name']} to {row['model_name']}\n\n"
        f"{definition.get('terminology', {}).get('stakeholder', '')}\n\n"
        f"Proposed-by: {author}\nCaliper-Subject: {context.subject}\n"
    )
    try:
        sha = await asyncio.to_thread(
            repo.commit_files,
            head,
            {path: files[path]},
            message,
            branch,
            author_name=author,
            author_email=f"{context.subject}@users.caliper",
        )
    except GitError as exc:
        raise HTTPException(status_code=503, detail=f"Could not create the commit: {exc}") from exc
    pushed = True
    note = f"Pushed branch {branch}. Open a merge/pull request in your Git host to review it."
    try:
        await asyncio.to_thread(repo.push, branch)
    except GitError as exc:
        pushed = False
        note = f"Saved locally but could not push ({exc}). Download the patch instead."
    async with request.app.state.metadata_engine.begin() as connection:
        await connection.execute(
            text(
                """
                UPDATE metric_drafts
                SET status = 'submitted', branch = :branch, commit_sha = :sha,
                    submitted_at = :now, updated_at = :now
                WHERE id = :id
                """
            ),
            {"branch": branch, "sha": sha, "now": datetime.now(UTC), "id": draft_id},
        )
    return DraftSubmission(
        branch=branch,
        commit=sha,
        pushed=pushed,
        remote=repo.safe_remote if pushed else None,
        message=note,
    )


@router.get("/{draft_id}/patch")
async def download_patch(
    draft_id: uuid.UUID, request: Request, context: SecurityContext = security_context_dependency
) -> Response:
    require_scope(context, "drafts:write")
    row = await _load(request, context, draft_id)
    if not row["commit_sha"]:
        raise HTTPException(status_code=409, detail="Submit the draft first to create a commit")
    try:
        patch = await asyncio.to_thread(_state(request).repo.format_patch, row["commit_sha"])
    except GitError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return Response(
        patch,
        media_type="text/x-patch",
        headers={
            "Content-Disposition": f'attachment; filename="{row["metric_name"]}.patch"'
        },
    )
