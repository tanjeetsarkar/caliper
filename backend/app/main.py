import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import duckdb
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.adapters.chaos_wrapper import ChaosWarehouseAdapter
from app.adapters.duckdb_adapter import DuckDBAdapter
from app.api.mcp_server import create_mcp_app
from app.api.spreadsheet_cors import SpreadsheetRefreshCors
from app.api.v1.auth import router as auth_router
from app.api.v1.catalog import router as catalog_router
from app.api.v1.dashboards import router as dashboards_router
from app.api.v1.phase4 import router as phase4_router
from app.api.v1.query import router as query_router
from app.api.v1.releases import router as releases_router
from app.config import get_settings
from app.core.contracts import GlossaryTerm, QueryIntent, QueryResult, SecurityContext
from app.core.errors import SemanticBundleUnavailable
from app.core.protocols import WarehouseAdapter
from app.gateway.auth import JWTAuthProvider
from app.router.executor import QueryExecutor
from app.router.job_queue import PostgresJobQueue, run_worker
from app.semantic.loader import SemanticLoader
from app.semantic.registry import TenantSemanticRegistry

settings = get_settings()
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    semantic = SemanticLoader(settings.semantic_dir).load()
    duckdb_path = Path(settings.duckdb_path)
    if not duckdb_path.is_file():
        raise FileNotFoundError(f"DuckDB warehouse has not been seeded: {duckdb_path}")
    app.state.semantic = semantic
    app.state.metadata_engine = create_async_engine(settings.metadata_db_url, pool_pre_ping=True)
    app.state.warehouse = DuckDBAdapter(duckdb_path, read_only=True)
    query_warehouse: WarehouseAdapter = app.state.warehouse
    if settings.chaos_latency_ms:
        query_warehouse = ChaosWarehouseAdapter(
            query_warehouse, settings.chaos_latency_ms, settings.environment
        )
    async with app.state.metadata_engine.begin() as connection:
        await connection.execute(
            text(
                """
                INSERT INTO tenants (id, name)
                VALUES ('acme_corp', 'Acme Corporation'), ('globex_inc', 'Globex Incorporated')
                ON CONFLICT (id) DO NOTHING
                """
            )
        )
    registry = TenantSemanticRegistry(semantic, app.state.metadata_engine)
    await registry.bootstrap()
    app.state.query_executor = QueryExecutor(
        registry,
        query_warehouse,
        app.state.metadata_engine,
        duckdb_path,
    )
    app.state.job_queue = PostgresJobQueue(app.state.metadata_engine)
    await app.state.job_queue.recover()
    worker = asyncio.create_task(run_worker(app.state.job_queue, app.state.query_executor))
    worker.add_done_callback(_report_worker_exit)
    try:
        async with mcp_app.router.lifespan_context(mcp_app):
            yield
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
        await app.state.query_executor.close()
        app.state.warehouse.close()
        await app.state.metadata_engine.dispose()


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


app = CaliperFastAPI(title="Caliper API", version="0.1.0", lifespan=lifespan)
app.state.settings = settings
app.state.auth = JWTAuthProvider(settings.jwt_secret.get_secret_value(), settings.jwt_algorithm)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "DELETE"],
    allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Trace-ID"],
    expose_headers=["X-Trace-ID"],
)
app.add_middleware(SpreadsheetRefreshCors)
app.include_router(auth_router)
app.include_router(catalog_router)
app.include_router(query_router)
app.include_router(dashboards_router)
app.include_router(phase4_router)
app.include_router(releases_router)
mcp_app = create_mcp_app(app)
app.mount("/mcp", mcp_app)


@app.exception_handler(SemanticBundleUnavailable)
async def semantic_bundle_unavailable(
    request: Request, exc: SemanticBundleUnavailable
) -> JSONResponse:
    logger.warning("Tenant semantic bundle unavailable: %s", exc)
    return JSONResponse(status_code=503, content={"detail": "Tenant semantic bundle unavailable"})


@app.get("/healthz")
async def healthz() -> dict[str, object]:
    engine: AsyncEngine = app.state.metadata_engine
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503, detail="PostgreSQL metadata database is unavailable"
        ) from exc

    path = Path(settings.duckdb_path)
    if not path.is_file():
        raise HTTPException(status_code=503, detail="DuckDB warehouse is unavailable")
    try:
        with duckdb.connect(str(path), read_only=True) as connection:
            counts = {
                table: _fetch_count(connection, table)
                for table in (
                    "fct_orders",
                    "fct_account_monthly_snapshots",
                    "rollup_cohort_additive",
                )
            }
    except duckdb.Error as exc:
        raise HTTPException(status_code=503, detail="DuckDB warehouse is unavailable") from exc
    return {
        "status": "ok",
        "postgres": "ok",
        "duckdb": "ok",
        "row_counts": counts,
        "semantic_version": app.state.semantic.semantic_version,
    }


def _fetch_count(connection: duckdb.DuckDBPyConnection, table: str) -> int:
    result = connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
    if result is None:
        raise RuntimeError(f"count query returned no result for {table}")
    return int(result[0])
