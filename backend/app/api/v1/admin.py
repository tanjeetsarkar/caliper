"""Administrator views: a setup checklist and warehouse connections."""

import time
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import text

from app.adapters.registry import WarehouseRegistry
from app.api.dependencies import require_scope, security_context_dependency
from app.config import Settings
from app.core.contracts import SecurityContext
from app.core.errors import ModelValidationError, SemanticBundleUnavailable
from app.semantic.loader import SemanticLoader

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])

DOCS = "docs/"


class SetupCheck(BaseModel):
    id: Literal["warehouse", "git", "sign_in", "metrics", "dashboards"]
    label: str
    ok: bool
    detail: str
    help_url: str


class SetupStatus(BaseModel):
    checks: list[SetupCheck]


class Connection(BaseModel):
    name: str
    adapter: str
    description: str
    env_var: str
    configured: bool


class ConnectionList(BaseModel):
    connections: list[Connection]


class ConnectionTest(BaseModel):
    ok: bool
    message: str
    latency_ms: float | None


def _registry(request: Request) -> WarehouseRegistry:
    registry: WarehouseRegistry = request.app.state.warehouse_registry
    return registry


async def _semantic(request: Request) -> SemanticLoader | None:
    try:
        semantic: SemanticLoader = await request.app.state.query_executor.semantic()
    except (SemanticBundleUnavailable, ModelValidationError):
        return None
    return semantic


async def _test(request: Request, name: str, config: dict[str, object]) -> ConnectionTest:
    started = time.perf_counter()
    try:
        await _registry(request).test(name, config)
    except ModelValidationError as exc:
        return ConnectionTest(ok=False, message=str(exc), latency_ms=None)
    except Exception as exc:  # noqa: BLE001 - surfaced to the admin as a failed test
        return ConnectionTest(
            ok=False, message=f"Connection failed: {type(exc).__name__}", latency_ms=None
        )
    elapsed = round((time.perf_counter() - started) * 1000, 1)
    return ConnectionTest(ok=True, message="Connected", latency_ms=elapsed)


@router.get("/connections")
async def list_connections(
    request: Request, context: SecurityContext = security_context_dependency
) -> ConnectionList:
    require_scope(context, "admin:read")
    semantic = await _semantic(request)
    sources = semantic.data_sources if semantic else {}
    registry = _registry(request)
    return ConnectionList(
        connections=[
            Connection.model_validate(registry.describe(name, config))
            for name, config in sources.items()
        ]
    )


@router.post("/connections/{name}/test")
async def test_connection(
    name: str, request: Request, context: SecurityContext = security_context_dependency
) -> ConnectionTest:
    require_scope(context, "admin:read")
    semantic = await _semantic(request)
    sources = semantic.data_sources if semantic else {}
    if name not in sources:
        raise HTTPException(status_code=404, detail=f"No data source named '{name}'")
    return await _test(request, name, sources[name])


@router.get("/setup")
async def setup_status(
    request: Request, context: SecurityContext = security_context_dependency
) -> SetupStatus:
    require_scope(context, "admin:read")
    settings: Settings = request.app.state.settings
    semantic = await _semantic(request)
    checks: list[SetupCheck] = []

    if semantic is None:
        warehouse = SetupCheck(
            id="warehouse",
            label="Connect your warehouse",
            ok=False,
            detail="Load a semantic version first; it lists the data sources.",
            help_url=DOCS + "guides/connect-warehouse.md",
        )
    else:
        failures = []
        sources = semantic.data_sources
        for name, config in sources.items():
            result = await _test(request, name, config)
            if not result.ok:
                failures.append(f"{name}: {result.message}")
        warehouse = SetupCheck(
            id="warehouse",
            label="Connect your warehouse",
            ok=bool(sources) and not failures,
            detail="; ".join(failures)
            or f"{len(sources)} data source(s) connected: {', '.join(sources)}",
            help_url=DOCS + "guides/connect-warehouse.md",
        )
    checks.append(warehouse)

    state = getattr(request.app.state, "semantic_state", None)
    if state is None:
        git = SetupCheck(
            id="git",
            label="Connect your semantic Git repository",
            ok=False,
            detail="Set SEMANTIC_REPO_URL to the Git repository holding your models.",
            help_url=DOCS + "guides/connect-git.md",
        )
    else:
        live = None
        try:
            live = await state.live_sha()
        except SemanticBundleUnavailable:
            pass
        git = SetupCheck(
            id="git",
            label="Connect your semantic Git repository",
            ok=live is not None,
            detail=(
                f"Tracking {state.repo.safe_remote} (branch {state.repo.branch}); "
                + (f"live version {live[:8]}" if live else "no live version yet")
            ),
            help_url=DOCS + "guides/connect-git.md",
        )
    checks.append(git)

    oidc = settings.auth_mode == "oidc"
    checks.append(
        SetupCheck(
            id="sign_in",
            label="Set up single sign-on",
            ok=oidc or settings.environment == "local",
            detail=(
                f"Signing in with {settings.oidc_issuer}"
                if oidc
                else "Using demo sign-in (local only). Configure OIDC before production."
            ),
            help_url=DOCS + "guides/sign-in.md",
        )
    )

    metric_count = (
        sum(len(model["model"].get("metrics", [])) for model in semantic.models.values())
        if semantic
        else 0
    )
    checks.append(
        SetupCheck(
            id="metrics",
            label="Define your first metrics",
            ok=metric_count > 0,
            detail=(
                f"{metric_count} metric(s) in {len(semantic.models)} model(s)"
                if semantic
                else "No live semantic version could be loaded"
            ),
            help_url=DOCS + "guides/define-metrics.md",
        )
    )

    async with request.app.state.metadata_engine.connect() as connection:
        published = await connection.scalar(
            text(
                "SELECT count(*) FROM dashboards "
                "WHERE tenant_id = :tenant AND status = 'published'"
            ),
            {"tenant": context.tenant_id},
        )
    checks.append(
        SetupCheck(
            id="dashboards",
            label="Publish a dashboard",
            ok=bool(published),
            detail=f"{published or 0} published dashboard(s)",
            help_url=DOCS + "guides/build-dashboards.md",
        )
    )
    return SetupStatus(checks=checks)
