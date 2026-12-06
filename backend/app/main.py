import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.adapters.registry import WarehouseRegistry
from app.api.mcp_server import create_mcp_app
from app.api.v1.admin import router as admin_router
from app.api.v1.auth import router as auth_router
from app.api.v1.catalog import router as catalog_router
from app.api.v1.charts import router as charts_router
from app.api.v1.dashboards import router as dashboards_router
from app.api.v1.drafts import router as drafts_router
from app.api.v1.exports import router as exports_router
from app.api.v1.query import router as query_router
from app.api.v1.versions import router as versions_router
from app.config import Settings, get_settings
from app.core.contracts import GlossaryTerm, QueryIntent, QueryResult, SecurityContext
from app.core.errors import SemanticBundleUnavailable
from app.demo import seed_demo
from app.gateway.auth import ClaimMapping, JWTAuthProvider, OIDCConfig
from app.gitrepo import GitError, GitRepo, seed_bare_repository
from app.router.executor import QueryExecutor
from app.router.job_queue import PostgresJobQueue, run_worker
from app.semantic.state import SemanticState

settings = get_settings()
logger = logging.getLogger(__name__)


def build_repo(config: Settings) -> GitRepo:
    """The semantic Git repository. Local mode without a URL uses a seeded demo repository."""
    remote = config.semantic_repo_url
    cache = Path(config.semantic_repo_cache)
    if not remote:
        demo = cache.parent / "semantic-demo.git"
        if seed_bare_repository(
            demo, config.semantic_dir, root=config.semantic_root, branch=config.semantic_repo_branch
        ):
            logger.info("Created demo semantic repository at %s", demo)
        remote = str(demo.resolve())
    token = config.git_https_token
    return GitRepo(
        cache,
        remote,
        branch=config.semantic_repo_branch,
        root=config.semantic_root,
        author_name=config.git_author_name,
        author_email=config.git_author_email,
        ssh_key_path=config.git_ssh_key_path,
        https_username=config.git_https_username,
        https_token=token.get_secret_value() if token else None,
    )


def build_auth(config: Settings) -> JWTAuthProvider:
    mapping = ClaimMapping(
        tenant_claim=config.oidc_tenant_claim,
        default_tenant=config.oidc_default_tenant,
        roles_claim=config.oidc_roles_claim,
        role_prefix=config.oidc_role_prefix,
        default_role=config.oidc_default_role,  # type: ignore[arg-type]
        org_units_claim=config.oidc_org_units_claim,
        name_claim=config.oidc_name_claim,
    )
    oidc = (
        OIDCConfig(issuer=config.oidc_issuer, audience=config.oidc_audience)
        if config.oidc_issuer
        else None
    )
    return JWTAuthProvider(
        config.jwt_secret.get_secret_value(),
        config.jwt_algorithm,
        mapping=mapping,
        oidc=oidc,
        allow_local_tokens=config.environment == "local",
    )


async def _periodic_sync(state: SemanticState, interval: int) -> None:
    while True:
        await asyncio.sleep(interval)
        try:
            await state.sync()
        except GitError as exc:
            logger.warning("Scheduled Git sync failed: %s", exc)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    config: Settings = app.state.settings
    engine = create_async_engine(config.metadata_db_url, pool_pre_ping=True)
    app.state.metadata_engine = engine
    state = SemanticState(build_repo(config), engine)
    await state.start(demo=not config.semantic_repo_url)
    app.state.semantic_state = state
    registry = WarehouseRegistry(
        duckdb_path=config.duckdb_path,
        environment=config.environment,
        chaos_latency_ms=config.chaos_latency_ms,
    )
    app.state.warehouse_registry = registry
    app.state.query_executor = QueryExecutor(state, registry, engine)
    if config.environment == "local":
        await seed_demo(engine)
    app.state.job_queue = PostgresJobQueue(engine)
    await app.state.job_queue.recover()
    tasks = [asyncio.create_task(run_worker(app.state.job_queue, app.state.query_executor))]
    tasks[0].add_done_callback(_report_worker_exit)
    if config.semantic_sync_interval:
        tasks.append(asyncio.create_task(_periodic_sync(state, config.semantic_sync_interval)))
    try:
        async with mcp_app.router.lifespan_context(mcp_app):
            yield
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await app.state.query_executor.close()
        await registry.close()
        await engine.dispose()


def _report_worker_exit(worker: asyncio.Task[None]) -> None:
    if not worker.cancelled() and worker.exception() is not None:
        logger.error("Background query worker exited: %r", worker.exception())


class CaliperFastAPI(FastAPI):
    def openapi(self) -> dict[str, object]:
        if self.openapi_schema is not None:
            return self.openapi_schema
        schema = get_openapi(title=self.title, version=self.version, routes=self.routes)
        components = schema.setdefault("components", {})
        component_schemas = components.setdefault("schemas", {})
        contracts: tuple[type[BaseModel], ...] = (
            QueryIntent,
            QueryResult,
            SecurityContext,
            GlossaryTerm,
        )
        for contract in contracts:
            contract_schema = contract.model_json_schema(
                ref_template="#/components/schemas/{model}"
            )
            definitions = contract_schema.pop("$defs", {})
            component_schemas.update(definitions)
            component_schemas[contract.__name__] = contract_schema
        self.openapi_schema = schema
        return schema


app = CaliperFastAPI(title="Caliper API", version="0.2.0", lifespan=lifespan)
app.state.settings = settings
app.state.auth = build_auth(settings)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Trace-ID"],
    expose_headers=["X-Trace-ID"],
)
for api_router in (
    auth_router,
    catalog_router,
    query_router,
    exports_router,
    charts_router,
    dashboards_router,
    drafts_router,
    versions_router,
    admin_router,
):
    app.include_router(api_router)
mcp_app = create_mcp_app(app)
app.mount("/mcp", mcp_app)


@app.exception_handler(SemanticBundleUnavailable)
async def semantic_bundle_unavailable(
    request: Request, exc: SemanticBundleUnavailable
) -> JSONResponse:
    logger.warning("Semantic layer unavailable: %s", exc)
    return JSONResponse(
        status_code=503, content={"detail": "The semantic layer is unavailable"}
    )


@app.get("/healthz")
async def healthz() -> JSONResponse:
    checks: dict[str, str] = {}
    engine: AsyncEngine = app.state.metadata_engine
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except SQLAlchemyError:
        checks["database"] = "unavailable"
    state: SemanticState = app.state.semantic_state
    try:
        checks["semantic_version"] = (await state.current()).semantic_version[:12]
    except (SemanticBundleUnavailable, SQLAlchemyError) as exc:
        checks["semantic_version"] = f"unavailable: {type(exc).__name__}"
    healthy = checks["database"] == "ok" and not checks["semantic_version"].startswith(
        "unavailable"
    )
    return JSONResponse(
        status_code=200 if healthy else 503,
        content={"status": "ok" if healthy else "degraded", "checks": checks},
    )


if settings.static_dir:
    _static = Path(settings.static_dir).resolve()

    @app.get("/{path:path}", include_in_schema=False)
    async def single_page_app(path: str) -> Response:
        if path.startswith(("api/", "mcp")):
            raise HTTPException(status_code=404)
        candidate = (_static / path).resolve()
        if path and candidate.is_file() and candidate.is_relative_to(_static):
            return FileResponse(candidate)
        index = _static / "index.html"
        if not index.is_file():
            raise HTTPException(status_code=404, detail="The web app has not been built")
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
