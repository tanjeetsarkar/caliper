"""Dashboards: charts, text and headers arranged on a 12-column grid, with shared filters.

A dashboard starts as a *draft* that only its owner sees. Publishing it makes it
visible to everyone in the same tenant.
"""

import json
import uuid
from datetime import datetime
from typing import Any, Literal

import yaml
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field, ValidationError, model_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection

from app.api.dependencies import require_scope, security_context_dependency
from app.api.tenants import ensure_tenant
from app.api.v1.charts import Chart, ChartWrite, can_edit, check_query, insert_chart, load_charts
from app.core.contracts import SecurityContext

router = APIRouter(prefix="/api/v1", tags=["dashboards"])

EXPORT_FORMAT = "caliper/dashboard@1"


class FilterDefault(BaseModel):
    preset: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    values: list[str | int | float | bool] | None = None


class DashboardFilter(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=128)
    kind: Literal["time_range", "dimension"]
    dimension: str = Field(min_length=1, max_length=128)
    default: FilterDefault | None = None
    applies_to: list[str] | None = None


class LayoutItem(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    type: Literal["chart", "text", "header"]
    chart_id: uuid.UUID | None = None
    markdown: str | None = Field(default=None, max_length=20000)
    text: str | None = Field(default=None, max_length=256)
    x: int = Field(ge=0, le=11)
    y: int = Field(ge=0, le=10000)
    w: int = Field(ge=1, le=12)
    h: int = Field(ge=1, le=40)

    @model_validator(mode="after")
    def validate_item(self) -> "LayoutItem":
        if self.x + self.w > 12:
            raise ValueError(f"item {self.id} does not fit in the 12-column grid")
        if self.type == "chart" and self.chart_id is None:
            raise ValueError(f"chart item {self.id} needs a chart_id")
        return self


class DashboardTab(BaseModel):
    id: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=128)
    items: list[LayoutItem] = Field(default_factory=list, max_length=200)


def _default_tabs() -> list[DashboardTab]:
    return [DashboardTab(id="main", title="Overview")]


class DashboardDefinition(BaseModel):
    version: Literal[2] = 2
    theme: Literal["default", "colorblind", "high_contrast", "dark"] = "default"
    cross_filter: bool = True
    filters: list[DashboardFilter] = Field(default_factory=list, max_length=20)
    tabs: list[DashboardTab] = Field(default_factory=_default_tabs, min_length=1, max_length=20)

    @model_validator(mode="after")
    def validate_ids(self) -> "DashboardDefinition":
        item_ids = [item.id for tab in self.tabs for item in tab.items]
        groups = {
            "item": item_ids,
            "tab": [tab.id for tab in self.tabs],
            "filter": [item_filter.id for item_filter in self.filters],
        }
        for kind, ids in groups.items():
            if len(set(ids)) != len(ids):
                raise ValueError(f"{kind} ids must be unique")
        known = set(item_ids)
        for item_filter in self.filters:
            unknown = set(item_filter.applies_to or []) - known
            if unknown:
                raise ValueError(
                    f"filter {item_filter.id} targets unknown items {sorted(unknown)}"
                )
        return self

    def chart_ids(self) -> list[uuid.UUID]:
        ids = [item.chart_id for tab in self.tabs for item in tab.items if item.chart_id]
        return list(dict.fromkeys(ids))


class DashboardCreate(BaseModel):
    title: str = Field(min_length=1, max_length=256)
    description: str = Field(default="", max_length=4000)
    definition: DashboardDefinition = Field(default_factory=DashboardDefinition)


class DashboardUpdate(DashboardCreate):
    status: Literal["draft", "published"]


class DashboardSummary(BaseModel):
    id: uuid.UUID
    title: str
    description: str
    status: Literal["draft", "published"]
    owner: str
    can_edit: bool
    updated_at: datetime


class Dashboard(DashboardSummary):
    created_at: datetime
    definition: DashboardDefinition
    charts: list[Chart]


class DashboardList(BaseModel):
    dashboards: list[DashboardSummary]


class DashboardImport(BaseModel):
    yaml: str = Field(min_length=1, max_length=1_000_000)


class AnnotationWrite(BaseModel):
    dashboard_id: uuid.UUID
    target: dict[str, Any]
    note: str = Field(min_length=1, max_length=4000)
    filter_context: dict[str, Any] = Field(default_factory=dict)


_COLUMNS = "id, owner_id, title, description, status, definition, created_at, updated_at"
_VISIBLE = "tenant_id = :tenant AND (status = 'published' OR owner_id = :subject)"


def _summary(row: Any, context: SecurityContext) -> DashboardSummary:
    return DashboardSummary(
        id=row["id"],
        title=row["title"],
        description=row["description"],
        status=row["status"],
        owner=row["owner_id"],
        can_edit=can_edit(row["owner_id"], context, "dashboards:write"),
        updated_at=row["updated_at"],
    )


async def _load(
    connection: AsyncConnection, context: SecurityContext, dashboard_id: uuid.UUID
) -> Dashboard:
    row = (
        await connection.execute(
            text(f"SELECT {_COLUMNS} FROM dashboards WHERE id = :id AND {_VISIBLE}"),
            {"id": dashboard_id, "tenant": context.tenant_id, "subject": context.subject},
        )
    ).mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="Dashboard not found")
    raw = row["definition"]
    definition = DashboardDefinition.model_validate(
        json.loads(raw) if isinstance(raw, str) else raw
    )
    charts = await load_charts(connection, context, definition.chart_ids())
    return Dashboard(
        **_summary(row, context).model_dump(),
        created_at=row["created_at"],
        definition=definition,
        charts=charts,
    )


async def _check_charts(
    connection: AsyncConnection, context: SecurityContext, definition: DashboardDefinition
) -> None:
    wanted = definition.chart_ids()
    found = {chart.id for chart in await load_charts(connection, context, wanted)}
    missing = [str(chart_id) for chart_id in wanted if chart_id not in found]
    if missing:
        raise HTTPException(status_code=422, detail=f"Unknown charts: {', '.join(missing)}")


async def _insert(
    connection: AsyncConnection,
    context: SecurityContext,
    title: str,
    description: str,
    definition: DashboardDefinition,
) -> uuid.UUID:
    dashboard_id = uuid.uuid4()
    await connection.execute(
        text(
            """
            INSERT INTO dashboards
                (id, tenant_id, owner_id, title, description, status, definition)
            VALUES (:id, :tenant, :owner, :title, :description, 'draft',
                    CAST(:definition AS JSONB))
            """
        ),
        {
            "id": dashboard_id,
            "tenant": context.tenant_id,
            "owner": context.subject,
            "title": title,
            "description": description,
            "definition": definition.model_dump_json(),
        },
    )
    return dashboard_id


async def _editable(
    connection: AsyncConnection, context: SecurityContext, dashboard_id: uuid.UUID
) -> Dashboard:
    dashboard = await _load(connection, context, dashboard_id)
    if not dashboard.can_edit:
        raise HTTPException(status_code=403, detail="Only the owner can change this dashboard")
    return dashboard


@router.get("/dashboards")
async def list_dashboards(
    request: Request,
    status: Literal["draft", "published"] | None = None,
    context: SecurityContext = security_context_dependency,
) -> DashboardList:
    require_scope(context, "dashboards:read")
    where = _VISIBLE + (" AND status = :status" if status else "")
    async with request.app.state.metadata_engine.connect() as connection:
        rows = await connection.execute(
            text(f"SELECT {_COLUMNS} FROM dashboards WHERE {where} ORDER BY updated_at DESC"),
            {"tenant": context.tenant_id, "subject": context.subject, "status": status},
        )
        return DashboardList(dashboards=[_summary(row, context) for row in rows.mappings()])


@router.post("/dashboards", status_code=201)
async def create_dashboard(
    payload: DashboardCreate,
    request: Request,
    context: SecurityContext = security_context_dependency,
) -> Dashboard:
    require_scope(context, "dashboards:write")
    async with request.app.state.metadata_engine.begin() as connection:
        await ensure_tenant(connection, context.tenant_id)
        await _check_charts(connection, context, payload.definition)
        dashboard_id = await _insert(
            connection, context, payload.title, payload.description, payload.definition
        )
        return await _load(connection, context, dashboard_id)


@router.get("/dashboards/{dashboard_id}")
async def get_dashboard(
    dashboard_id: uuid.UUID,
    request: Request,
    context: SecurityContext = security_context_dependency,
) -> Dashboard:
    require_scope(context, "dashboards:read")
    async with request.app.state.metadata_engine.connect() as connection:
        return await _load(connection, context, dashboard_id)


@router.put("/dashboards/{dashboard_id}")
async def update_dashboard(
    dashboard_id: uuid.UUID,
    payload: DashboardUpdate,
    request: Request,
    context: SecurityContext = security_context_dependency,
) -> Dashboard:
    require_scope(context, "dashboards:write")
    async with request.app.state.metadata_engine.begin() as connection:
        await _editable(connection, context, dashboard_id)
        await _check_charts(connection, context, payload.definition)
        await connection.execute(
            text(
                """
                UPDATE dashboards
                SET title = :title, description = :description, status = :status,
                    definition = CAST(:definition AS JSONB), updated_at = now()
                WHERE id = :id AND tenant_id = :tenant
                """
            ),
            {
                "id": dashboard_id,
                "tenant": context.tenant_id,
                "title": payload.title,
                "description": payload.description,
                "status": payload.status,
                "definition": payload.definition.model_dump_json(),
            },
        )
        return await _load(connection, context, dashboard_id)


@router.delete("/dashboards/{dashboard_id}", status_code=204)
async def delete_dashboard(
    dashboard_id: uuid.UUID,
    request: Request,
    context: SecurityContext = security_context_dependency,
) -> Response:
    require_scope(context, "dashboards:write")
    async with request.app.state.metadata_engine.begin() as connection:
        await _editable(connection, context, dashboard_id)
        await connection.execute(
            text("DELETE FROM dashboards WHERE id = :id AND tenant_id = :tenant"),
            {"id": dashboard_id, "tenant": context.tenant_id},
        )
    return Response(status_code=204)


@router.post("/dashboards/{dashboard_id}/duplicate", status_code=201)
async def duplicate_dashboard(
    dashboard_id: uuid.UUID,
    request: Request,
    context: SecurityContext = security_context_dependency,
) -> Dashboard:
    require_scope(context, "dashboards:write")
    async with request.app.state.metadata_engine.begin() as connection:
        await ensure_tenant(connection, context.tenant_id)
        source = await _load(connection, context, dashboard_id)
        copy_id = await _insert(
            connection,
            context,
            f"Copy of {source.title}"[:256],
            source.description,
            source.definition,
        )
        return await _load(connection, context, copy_id)


@router.get("/dashboards/{dashboard_id}/export")
async def export_dashboard(
    dashboard_id: uuid.UUID,
    request: Request,
    context: SecurityContext = security_context_dependency,
) -> Response:
    require_scope(context, "dashboards:read")
    async with request.app.state.metadata_engine.connect() as connection:
        dashboard = await _load(connection, context, dashboard_id)
    document = {
        "format": EXPORT_FORMAT,
        "title": dashboard.title,
        "description": dashboard.description,
        "definition": dashboard.definition.model_dump(mode="json", exclude_none=True),
        "charts": [
            {
                "ref": str(chart.id),
                **ChartWrite.model_validate(chart.model_dump()).model_dump(
                    mode="json", exclude_none=True
                ),
            }
            for chart in dashboard.charts
        ],
    }
    filename = "".join(c if c.isalnum() else "-" for c in dashboard.title.lower()).strip("-")
    return Response(
        yaml.safe_dump(document, sort_keys=False, allow_unicode=True),
        media_type="application/yaml",
        headers={
            "Content-Disposition": f'attachment; filename="{filename or "dashboard"}.yaml"'
        },
    )


@router.post("/dashboards/import", status_code=201)
async def import_dashboard(
    payload: DashboardImport,
    request: Request,
    context: SecurityContext = security_context_dependency,
) -> Dashboard:
    require_scope(context, "dashboards:write")
    require_scope(context, "charts:write")
    try:
        document = yaml.safe_load(payload.yaml)
    except yaml.YAMLError as exc:
        raise HTTPException(status_code=422, detail=f"This is not valid YAML: {exc}") from exc
    if not isinstance(document, dict) or document.get("format") != EXPORT_FORMAT:
        raise HTTPException(status_code=422, detail="This file is not a Caliper dashboard export")
    raw_charts = document.get("charts") or []
    if not isinstance(raw_charts, list) or not all(isinstance(c, dict) for c in raw_charts):
        raise HTTPException(status_code=422, detail="'charts' must be a list of charts")
    # Refs may be any text (exports use the old chart ids); stand-in UUIDs let the
    # definition validate before the charts exist.
    placeholders = {str(item.get("ref", "")): str(uuid.uuid4()) for item in raw_charts}
    raw_definition = document.get("definition") or {}
    if isinstance(raw_definition, dict):
        for tab in raw_definition.get("tabs") or []:
            for item in tab.get("items") or [] if isinstance(tab, dict) else []:
                if isinstance(item, dict) and item.get("chart_id") is not None:
                    ref = str(item["chart_id"])
                    if ref not in placeholders:
                        raise HTTPException(
                            status_code=422,
                            detail=f"Item {item.get('id')} uses a chart that is not in the file",
                        )
                    item["chart_id"] = placeholders[ref]
    try:
        charts = [
            (placeholders[str(item.get("ref", ""))], ChartWrite.model_validate(item))
            for item in raw_charts
        ]
        header = DashboardCreate.model_validate(
            {
                "title": document.get("title"),
                "description": document.get("description") or "",
                "definition": raw_definition,
            }
        )
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=f"The export is not valid: {exc}") from exc
    semantic = await request.app.state.query_executor.semantic()
    for _, chart in charts:
        check_query(semantic, chart.query)
    async with request.app.state.metadata_engine.begin() as connection:
        await ensure_tenant(connection, context.tenant_id)
        mapping: dict[str, str] = {}
        for ref, chart in charts:
            mapping[ref] = str(await insert_chart(connection, context, chart))
        definition = header.definition.model_dump(mode="json")
        for tab in definition["tabs"]:
            for item in tab["items"]:
                if item.get("chart_id"):
                    item["chart_id"] = mapping[item["chart_id"]]
        dashboard_id = await _insert(
            connection,
            context,
            header.title,
            header.description,
            DashboardDefinition.model_validate(definition),
        )
        return await _load(connection, context, dashboard_id)


@router.get("/dashboards/{dashboard_id}/annotations")
async def list_annotations(
    dashboard_id: uuid.UUID,
    request: Request,
    context: SecurityContext = security_context_dependency,
) -> list[dict[str, Any]]:
    require_scope(context, "dashboards:read")
    async with request.app.state.metadata_engine.connect() as connection:
        await _load(connection, context, dashboard_id)
        result = await connection.execute(
            text(
                """
                SELECT id, dashboard_id, author_id, target, body AS note, filter_context,
                       created_at
                FROM annotations
                WHERE dashboard_id = :dashboard_id AND tenant_id = :tenant
                ORDER BY created_at
                """
            ),
            {"dashboard_id": dashboard_id, "tenant": context.tenant_id},
        )
        return [dict(row) for row in result.mappings()]


@router.post("/annotations", status_code=201)
async def create_annotation(
    payload: AnnotationWrite,
    request: Request,
    context: SecurityContext = security_context_dependency,
) -> dict[str, Any]:
    require_scope(context, "annotations:write")
    annotation_id = uuid.uuid4()
    async with request.app.state.metadata_engine.begin() as connection:
        await _load(connection, context, payload.dashboard_id)
        await connection.execute(
            text(
                """
                INSERT INTO annotations
                (id, tenant_id, dashboard_id, author_id, target, body, filter_context)
                VALUES (:id, :tenant_id, :dashboard_id, :author_id,
                        CAST(:target AS JSONB), :body, CAST(:filter_context AS JSONB))
                """
            ),
            {
                "id": annotation_id,
                "tenant_id": context.tenant_id,
                "dashboard_id": payload.dashboard_id,
                "author_id": context.subject,
                "target": json.dumps(payload.target),
                "body": payload.note,
                "filter_context": json.dumps(payload.filter_context),
            },
        )
    return {
        "id": annotation_id,
        "dashboard_id": payload.dashboard_id,
        "author_id": context.subject,
        "target": payload.target,
        "note": payload.note,
        "filter_context": payload.filter_context,
    }
