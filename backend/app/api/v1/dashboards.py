import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import text

from app.api.dependencies import require_scope, security_context_dependency
from app.core.contracts import SecurityContext

router = APIRouter(prefix="/api/v1", tags=["dashboards"])


class DashboardWrite(BaseModel):
    title: str = Field(min_length=1, max_length=256)
    definition: dict[str, Any]


class DashboardRead(BaseModel):
    id: uuid.UUID
    owner_id: str
    title: str
    definition: dict[str, Any]
    certification: Literal["sandbox", "operational", "regulated"]
    expires_at: datetime | None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    can_edit: bool


class AnnotationWrite(BaseModel):
    dashboard_id: uuid.UUID
    target: dict[str, Any]
    note: str = Field(min_length=1, max_length=4000)
    filter_context: dict[str, Any] = Field(default_factory=dict)


@router.get("/dashboards")
async def list_dashboards(
    request: Request,
    context: SecurityContext = security_context_dependency,
) -> list[DashboardRead]:
    require_scope(context, "dashboard:read")
    engine = request.app.state.metadata_engine
    async with engine.connect() as connection:
        rows = await connection.execute(
            text(
                """
                SELECT id, owner_id, title, definition, certification, expires_at,
                       created_at, updated_at
                FROM dashboards
                WHERE tenant_id = :tenant_id
                  AND (certification <> 'sandbox' OR expires_at IS NULL OR expires_at > NOW())
                ORDER BY updated_at DESC
                """
            ),
            {"tenant_id": context.tenant_id},
        )
        return [
            DashboardRead.model_validate(
                {
                    **row,
                    "can_edit": row["owner_id"] == context.subject
                    and "dashboard:write" in context.scopes,
                }
            )
            for row in rows.mappings()
        ]


@router.post("/dashboards", status_code=201)
async def create_dashboard(
    payload: DashboardWrite,
    request: Request,
    context: SecurityContext = security_context_dependency,
) -> DashboardRead:
    require_scope(context, "dashboard:write")
    dashboard_id = uuid.uuid4()
    expires_at = datetime.now(UTC) + timedelta(days=30)
    async with request.app.state.metadata_engine.begin() as connection:
        exists = await connection.execute(
            text("SELECT 1 FROM tenants WHERE id = :tenant_id"),
            {"tenant_id": context.tenant_id},
        )
        if exists.first() is None:
            raise HTTPException(status_code=403, detail="Tenant is not provisioned")
        await connection.execute(
            text(
                """
                INSERT INTO dashboards
                (id, tenant_id, owner_id, title, definition, certification, expires_at)
                VALUES (:id, :tenant_id, :owner_id, :title, CAST(:definition AS JSONB),
                        'sandbox', :expires_at)
                """
            ),
            {
                "id": dashboard_id,
                "tenant_id": context.tenant_id,
                "owner_id": context.subject,
                "title": payload.title,
                "definition": json.dumps(payload.definition),
                "expires_at": expires_at,
            },
        )
    return DashboardRead(
        id=dashboard_id,
        owner_id=context.subject,
        title=payload.title,
        definition=payload.definition,
        certification="sandbox",
        expires_at=expires_at,
        can_edit=True,
    )


@router.put("/dashboards/{dashboard_id}")
async def update_dashboard(
    dashboard_id: uuid.UUID,
    payload: DashboardWrite,
    request: Request,
    context: SecurityContext = security_context_dependency,
) -> DashboardRead:
    require_scope(context, "dashboard:write")
    async with request.app.state.metadata_engine.begin() as connection:
        result = await connection.execute(
            text(
                """
                UPDATE dashboards
                SET title = :title, definition = CAST(:definition AS JSONB),
                    updated_at = NOW()
                WHERE id = :id AND tenant_id = :tenant_id AND owner_id = :owner_id
                  AND (certification <> 'sandbox' OR expires_at IS NULL OR expires_at > NOW())
                RETURNING id, owner_id, title, definition, certification, expires_at,
                          created_at, updated_at
                """
            ),
            {
                "id": dashboard_id,
                "tenant_id": context.tenant_id,
                "owner_id": context.subject,
                "title": payload.title,
                "definition": json.dumps(payload.definition),
            },
        )
        row = result.mappings().first()
    if row is None:
        raise HTTPException(status_code=404, detail="Dashboard not found")
    return DashboardRead.model_validate({**row, "can_edit": True})


@router.get("/dashboards/{dashboard_id}/annotations")
async def list_annotations(
    dashboard_id: uuid.UUID,
    request: Request,
    context: SecurityContext = security_context_dependency,
) -> list[dict[str, Any]]:
    require_scope(context, "dashboard:read")
    async with request.app.state.metadata_engine.connect() as connection:
        dashboard = await connection.execute(
            text(
                """
                SELECT 1 FROM dashboards
                WHERE id = :id AND tenant_id = :tenant_id
                  AND (certification <> 'sandbox' OR expires_at IS NULL OR expires_at > NOW())
                """
            ),
            {"id": dashboard_id, "tenant_id": context.tenant_id},
        )
        if dashboard.first() is None:
            raise HTTPException(status_code=404, detail="Dashboard not found")
        result = await connection.execute(
            text(
                """
                SELECT a.id, a.dashboard_id, a.author_id, a.target, a.body AS note,
                       a.filter_context, a.created_at
                FROM annotations a
                JOIN dashboards d ON d.id = a.dashboard_id
                WHERE a.dashboard_id = :dashboard_id AND d.tenant_id = :tenant_id
                  AND (d.certification <> 'sandbox' OR d.expires_at IS NULL OR d.expires_at > NOW())
                ORDER BY a.created_at
                """
            ),
            {"dashboard_id": dashboard_id, "tenant_id": context.tenant_id},
        )
        return [dict(row) for row in result.mappings()]


@router.post("/annotations", status_code=201)
async def create_annotation(
    payload: AnnotationWrite,
    request: Request,
    context: SecurityContext = security_context_dependency,
) -> dict[str, Any]:
    require_scope(context, "annotation:write")
    annotation_id = uuid.uuid4()
    async with request.app.state.metadata_engine.begin() as connection:
        dashboard = await connection.execute(
            text(
                """
                SELECT 1 FROM dashboards
                WHERE id = :id AND tenant_id = :tenant_id
                  AND (certification <> 'sandbox' OR expires_at IS NULL OR expires_at > NOW())
                FOR SHARE
                """
            ),
            {"id": payload.dashboard_id, "tenant_id": context.tenant_id},
        )
        if dashboard.first() is None:
            raise HTTPException(status_code=404, detail="Dashboard not found")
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
