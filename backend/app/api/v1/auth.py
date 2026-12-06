from datetime import UTC, datetime, timedelta
from typing import Literal

import jwt
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from app.api.dependencies import security_context_dependency
from app.core.contracts import SecurityContext

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

PersonaName = Literal["acme_analyst", "acme_executive", "globex_analyst", "acme_compliance"]


class LocalTokenRequest(BaseModel):
    persona: PersonaName


class SessionCapabilities(BaseModel):
    can_create_dashboard: bool
    can_add_annotation: bool
    can_run_security_canary: bool = False


_PERSONAS: dict[str, dict[str, object]] = {
    "acme_analyst": {
        "tenant_id": "acme_corp",
        "sub": "local_acme_analyst",
        "roles": ["regional_manager"],
        "allowed_org_units": ["BRANCH_401", "BRANCH_402", "BRANCH_403", "BRANCH_404"],
        "scopes": [
            "query:execute",
            "catalog:read",
            "dashboard:read",
            "dashboard:write",
            "annotation:write",
            "metric_draft:create",
            "metric_draft:read",
            "metric_draft:preview",
            "csv:export",
            "spreadsheet:refresh",
            "snapshot:create",
            "snapshot:read",
            "reconciliation:write",
            "reconciliation:read",
            "slo:read",
            "mcp:connect",
        ],
    },
    "acme_executive": {
        "tenant_id": "acme_corp",
        "sub": "local_acme_executive",
        "roles": ["executive"],
        "allowed_org_units": [],
        "scopes": [
            "query:execute",
            "catalog:read",
            "dashboard:read",
            "dashboard:write",
            "annotation:write",
            "metric_draft:create",
            "metric_draft:read",
            "metric_draft:preview",
            "csv:export",
            "spreadsheet:refresh",
            "snapshot:create",
            "snapshot:read",
            "reconciliation:write",
            "reconciliation:read",
            "slo:read",
            "mcp:connect",
        ],
    },
    "globex_analyst": {
        "tenant_id": "globex_inc",
        "sub": "local_globex_analyst",
        "roles": ["regional_manager"],
        "allowed_org_units": ["BRANCH_401", "BRANCH_402", "BRANCH_403", "BRANCH_404"],
        "scopes": [
            "query:execute",
            "catalog:read",
            "dashboard:read",
            "dashboard:write",
            "annotation:write",
            "metric_draft:create",
            "metric_draft:read",
            "metric_draft:preview",
            "csv:export",
            "spreadsheet:refresh",
            "snapshot:create",
            "snapshot:read",
            "reconciliation:write",
            "reconciliation:read",
            "slo:read",
            "mcp:connect",
        ],
    },
    "acme_compliance": {
        "tenant_id": "acme_corp",
        "sub": "local_acme_compliance",
        "roles": ["compliance_checker", "semantic_steward"],
        "allowed_org_units": [],
        "scopes": [
            "query:execute",
            "catalog:read",
            "dashboard:read",
            "metric_draft:read",
            "approval:read",
            "approval:decide",
            "semantic:activate",
            "slo:canary",
            "snapshot:read",
            "reconciliation:read",
            "reconciliation:decide",
            "slo:read",
            "csv:export",
            "spreadsheet:refresh",
            "mcp:connect",
            "pii:unmask",
        ],
    },
}


@router.get("/capabilities")
async def session_capabilities(
    context: SecurityContext = security_context_dependency,
) -> SessionCapabilities:
    return SessionCapabilities(
        can_create_dashboard="dashboard:write" in context.scopes,
        can_add_annotation="annotation:write" in context.scopes,
        can_run_security_canary=(
            "slo:canary" in context.scopes and "semantic_steward" in context.roles
        ),
    )


@router.post("/local-token")
async def issue_local_token(payload: LocalTokenRequest, request: Request) -> dict[str, object]:
    settings = request.app.state.settings
    if settings.environment != "local":
        raise HTTPException(status_code=404, detail="Not found")
    now = datetime.now(UTC)
    persona = _PERSONAS[payload.persona]
    claims = {
        "sub": persona["sub"],
        "tenant_id": persona["tenant_id"],
        "roles": persona["roles"],
        "rls_attributes": {"allowed_org_units": persona["allowed_org_units"]},
        "scopes": persona["scopes"],
        "iat": now,
        "exp": now + timedelta(minutes=15),
    }
    token = jwt.encode(
        claims,
        settings.jwt_secret.get_secret_value(),
        algorithm=settings.jwt_algorithm,
    )
    return {"access_token": token, "token_type": "bearer", "expires_in": 900}
