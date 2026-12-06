"""Charts: a saved question (metrics, dimensions, filters) plus how to draw it.

Charts are reusable building blocks; dashboards arrange them on a grid.
"""

import json
import uuid
from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.api.dependencies import require_scope, security_context_dependency
from app.api.tenants import ensure_tenant
from app.core.contracts import (
    ComparisonOptions,
    QueryDimension,
    QueryFilter,
    QueryOrderBy,
    SecurityContext,
    TimeRange,
)
from app.core.errors import ModelValidationError
from app.semantic.loader import SemanticLoader

router = APIRouter(prefix="/api/v1/charts", tags=["charts"])

# Virtual dimension for cohort matrices (months since the cohort started).
COHORT_AGE = "__cohort_age__"

VizType = Literal[
    "kpi", "line", "bar", "area", "pie", "table", "pivot", "cohort", "heatmap", "scatter"
]


class ChartQuery(BaseModel):
    model: str = Field(min_length=1, max_length=128)
    metrics: list[str] = Field(min_length=1, max_length=20)
    dimensions: list[QueryDimension] = Field(default_factory=list, max_length=10)
    time_range: TimeRange | None = None
    comparison: ComparisonOptions = Field(default_factory=ComparisonOptions)
    filters: list[QueryFilter] = Field(default_factory=list, max_length=50)
    order_by: list[QueryOrderBy] = Field(default_factory=list, max_length=10)
    limit: int = Field(default=1000, ge=1, le=10000)


class ChartWrite(BaseModel):
    title: str = Field(min_length=1, max_length=256)
    description: str = Field(default="", max_length=4000)
    viz_type: VizType
    query: ChartQuery
    viz_options: dict[str, Any] = Field(default_factory=dict)


class Chart(ChartWrite):
    id: uuid.UUID
    owner: str
    can_edit: bool
    created_at: datetime
    updated_at: datetime


class ChartList(BaseModel):
    charts: list[Chart]


CHART_COLUMNS = (
    "id, owner_id, title, description, viz_type, query, viz_options, created_at, updated_at"
)


def chart_from_row(row: Any, context: SecurityContext) -> Chart:
    def as_json(value: Any) -> Any:
        return json.loads(value) if isinstance(value, str) else value

    return Chart(
        id=row["id"],
        owner=row["owner_id"],
        title=row["title"],
        description=row["description"],
        viz_type=row["viz_type"],
        query=ChartQuery.model_validate(as_json(row["query"])),
        viz_options=as_json(row["viz_options"]) or {},
        can_edit=can_edit(row["owner_id"], context, "charts:write"),
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


def can_edit(owner: str, context: SecurityContext, scope: str) -> bool:
    return scope in context.scopes and (owner == context.subject or context.app_role == "admin")


def check_query(semantic: SemanticLoader, query: ChartQuery) -> None:
    """Reject charts that refer to metrics or dimensions that do not exist."""
    try:
        model = semantic.get_model(query.model)["model"]
    except ModelValidationError as exc:
        raise HTTPException(status_code=422, detail=f"Unknown model '{query.model}'") from exc
    metrics = {metric["name"] for metric in model.get("metrics", [])}
    dimensions = {dimension["name"] for dimension in model.get("dimensions", [])}
    dimensions.add(COHORT_AGE)
    problems = [f"Unknown metric '{name}'" for name in query.metrics if name not in metrics]
    used = [dimension.name for dimension in query.dimensions]
    used += [item.dimension for item in query.filters]
    if query.time_range:
        used.append(query.time_range.dimension)
    problems += [
        f"Unknown dimension '{name}'" for name in dict.fromkeys(used) if name not in dimensions
    ]
    if problems:
        raise HTTPException(status_code=422, detail="; ".join(problems))


async def insert_chart(
    connection: AsyncConnection, context: SecurityContext, payload: ChartWrite
) -> uuid.UUID:
    chart_id = uuid.uuid4()
    await connection.execute(
        text(
            """
            INSERT INTO charts
                (id, tenant_id, owner_id, title, description, viz_type, query, viz_options)
            VALUES (:id, :tenant, :owner, :title, :description, :viz_type,
                    CAST(:query AS JSONB), CAST(:viz_options AS JSONB))
            """
        ),
        {
            "id": chart_id,
            "tenant": context.tenant_id,
            "owner": context.subject,
            "title": payload.title,
            "description": payload.description,
            "viz_type": payload.viz_type,
            "query": payload.query.model_dump_json(exclude_none=True),
            "viz_options": json.dumps(payload.viz_options),
        },
    )
    return chart_id


async def load_charts(
    connection: AsyncConnection, context: SecurityContext, ids: list[uuid.UUID] | None = None
) -> list[Chart]:
    where = "tenant_id = :tenant"
    params: dict[str, Any] = {"tenant": context.tenant_id}
    if ids is not None:
        if not ids:
            return []
        where += " AND id = ANY(:ids)"
        params["ids"] = ids
    rows = await connection.execute(
        text(f"SELECT {CHART_COLUMNS} FROM charts WHERE {where} ORDER BY updated_at DESC"),
        params,
    )
    return [chart_from_row(row, context) for row in rows.mappings()]


async def _get(connection: AsyncConnection, context: SecurityContext, chart_id: uuid.UUID) -> Chart:
    charts = await load_charts(connection, context, [chart_id])
    if not charts:
        raise HTTPException(status_code=404, detail="Chart not found")
    return charts[0]


@router.get("")
async def list_charts(
    request: Request, context: SecurityContext = security_context_dependency
) -> ChartList:
    require_scope(context, "charts:read")
    async with request.app.state.metadata_engine.connect() as connection:
        return ChartList(charts=await load_charts(connection, context))


@router.post("", status_code=201)
async def create_chart(
    payload: ChartWrite, request: Request, context: SecurityContext = security_context_dependency
) -> Chart:
    require_scope(context, "charts:write")
    check_query(await request.app.state.query_executor.semantic(), payload.query)
    async with request.app.state.metadata_engine.begin() as connection:
        await ensure_tenant(connection, context.tenant_id)
        chart_id = await insert_chart(connection, context, payload)
        return await _get(connection, context, chart_id)


@router.get("/{chart_id}")
async def get_chart(
    chart_id: uuid.UUID, request: Request, context: SecurityContext = security_context_dependency
) -> Chart:
    require_scope(context, "charts:read")
    async with request.app.state.metadata_engine.connect() as connection:
        return await _get(connection, context, chart_id)


@router.put("/{chart_id}")
async def update_chart(
    chart_id: uuid.UUID,
    payload: ChartWrite,
    request: Request,
    context: SecurityContext = security_context_dependency,
) -> Chart:
    require_scope(context, "charts:write")
    check_query(await request.app.state.query_executor.semantic(), payload.query)
    async with request.app.state.metadata_engine.begin() as connection:
        existing = await _get(connection, context, chart_id)
        if not existing.can_edit:
            raise HTTPException(status_code=403, detail="Only the owner can change this chart")
        await connection.execute(
            text(
                """
                UPDATE charts SET title = :title, description = :description,
                    viz_type = :viz_type, query = CAST(:query AS JSONB),
                    viz_options = CAST(:viz_options AS JSONB), updated_at = now()
                WHERE id = :id AND tenant_id = :tenant
                """
            ),
            {
                "id": chart_id,
                "tenant": context.tenant_id,
                "title": payload.title,
                "description": payload.description,
                "viz_type": payload.viz_type,
                "query": payload.query.model_dump_json(exclude_none=True),
                "viz_options": json.dumps(payload.viz_options),
            },
        )
        return await _get(connection, context, chart_id)


@router.delete("/{chart_id}", status_code=204)
async def delete_chart(
    chart_id: uuid.UUID, request: Request, context: SecurityContext = security_context_dependency
) -> Response:
    require_scope(context, "charts:write")
    async with request.app.state.metadata_engine.begin() as connection:
        existing = await _get(connection, context, chart_id)
        if not existing.can_edit:
            raise HTTPException(status_code=403, detail="Only the owner can delete this chart")
        users = await connection.execute(
            text(
                """
                SELECT id, title FROM dashboards
                WHERE tenant_id = :tenant AND jsonb_path_exists(
                    definition, '$.tabs[*].items[*] ? (@.chart_id == $chart)',
                    jsonb_build_object('chart', CAST(:chart AS TEXT)))
                ORDER BY title
                """
            ),
            {"tenant": context.tenant_id, "chart": str(chart_id)},
        )
        dashboards = [{"id": str(row["id"]), "title": row["title"]} for row in users.mappings()]
        if dashboards:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "chart_in_use",
                    "message": "Remove this chart from these dashboards first",
                    "dashboards": dashboards,
                },
            )
        await connection.execute(
            text("DELETE FROM charts WHERE id = :id AND tenant_id = :tenant"),
            {"id": chart_id, "tenant": context.tenant_id},
        )
    return Response(status_code=204)
