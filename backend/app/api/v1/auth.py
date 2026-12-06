"""Sign-in configuration, demo sign-in and "who am I" for the web app."""

from datetime import UTC, datetime, timedelta
from typing import Literal

import jwt
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from app.api.dependencies import security_context_dependency
from app.core.contracts import AppRole, SecurityContext

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

PersonaId = Literal["viewer", "analyst", "steward", "admin", "globex_analyst"]


class Persona(BaseModel):
    id: PersonaId
    label: str
    role: AppRole
    description: str


class OIDCSettings(BaseModel):
    issuer: str
    client_id: str | None
    scopes: str
    audience: str | None


class AuthConfig(BaseModel):
    mode: Literal["local", "oidc"]
    personas: list[Persona]
    oidc: OIDCSettings | None


class LocalTokenRequest(BaseModel):
    persona: PersonaId


class LocalToken(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int


class Capabilities(BaseModel):
    subject: str
    display_name: str | None
    tenant_id: str
    role: AppRole
    roles: list[str]
    scopes: list[str]


_ACME_UNITS = ["BRANCH_401", "BRANCH_402", "BRANCH_403", "BRANCH_404"]
PERSONAS: dict[str, tuple[Persona, dict[str, object]]] = {
    "viewer": (
        Persona(
            id="viewer",
            label="Vera Viewer",
            role="viewer",
            description="Opens published dashboards and explores metrics.",
        ),
        {"tenant_id": "acme_corp", "roles": ["viewer", "executive"], "org_units": []},
    ),
    "analyst": (
        Persona(
            id="analyst",
            label="Ana Analyst",
            role="analyst",
            description="Builds charts and dashboards and proposes new metrics.",
        ),
        {
            "tenant_id": "acme_corp",
            "roles": ["analyst", "regional_manager"],
            "org_units": _ACME_UNITS,
        },
    ),
    "steward": (
        Persona(
            id="steward",
            label="Sam Steward",
            role="steward",
            description="Reviews metric changes and decides which version is live.",
        ),
        {"tenant_id": "acme_corp", "roles": ["steward"], "org_units": [], "pii": True},
    ),
    "admin": (
        Persona(
            id="admin",
            label="Ada Admin",
            role="admin",
            description="Connects warehouses, Git and sign-in; checks system health.",
        ),
        {"tenant_id": "acme_corp", "roles": ["admin"], "org_units": []},
    ),
    "globex_analyst": (
        Persona(
            id="globex_analyst",
            label="Gil (Globex analyst)",
            role="analyst",
            description="An analyst in another company; sees only Globex data.",
        ),
        {
            "tenant_id": "globex_inc",
            "roles": ["analyst", "regional_manager"],
            "org_units": _ACME_UNITS,
        },
    ),
}


@router.get("/config")
async def auth_config(request: Request) -> AuthConfig:
    settings = request.app.state.settings
    if settings.auth_mode == "oidc":
        return AuthConfig(
            mode="oidc",
            personas=[],
            oidc=OIDCSettings(
                issuer=settings.oidc_issuer,
                client_id=settings.oidc_client_id,
                scopes=settings.oidc_scopes,
                audience=settings.oidc_audience,
            ),
        )
    return AuthConfig(
        mode="local", personas=[persona for persona, _ in PERSONAS.values()], oidc=None
    )


@router.get("/capabilities")
async def capabilities(context: SecurityContext = security_context_dependency) -> Capabilities:
    return Capabilities(
        subject=context.subject,
        display_name=context.display_name,
        tenant_id=context.tenant_id,
        role=context.app_role,
        roles=sorted(context.roles),
        scopes=sorted(context.scopes),
    )


@router.post("/local-token")
async def issue_local_token(payload: LocalTokenRequest, request: Request) -> LocalToken:
    settings = request.app.state.settings
    if settings.environment != "local" or settings.auth_mode != "local":
        raise HTTPException(status_code=404, detail="Demo sign-in is disabled")
    persona, details = PERSONAS[payload.persona]
    now = datetime.now(UTC)
    claims = {
        "sub": f"local_{persona.id}",
        "name": persona.label,
        "tenant_id": details["tenant_id"],
        "roles": details["roles"],
        "rls_attributes": {"allowed_org_units": details["org_units"]},
        "scopes": ["pii:unmask"] if details.get("pii") else [],
        "iat": now,
        "exp": now + timedelta(hours=8),
    }
    token = jwt.encode(
        claims, settings.jwt_secret.get_secret_value(), algorithm=settings.jwt_algorithm
    )
    return LocalToken(access_token=token, expires_in=8 * 3600)
