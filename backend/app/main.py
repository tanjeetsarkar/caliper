from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import duckdb
from fastapi import FastAPI, HTTPException
from fastapi.openapi.utils import get_openapi
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.config import get_settings
from app.core.contracts import GlossaryTerm, QueryIntent, QueryResult, SecurityContext
from app.semantic.loader import SemanticLoader

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    semantic = SemanticLoader(settings.semantic_dir).load()
    duckdb_path = Path(settings.duckdb_path)
    if not duckdb_path.is_file():
        raise FileNotFoundError(f"DuckDB warehouse has not been seeded: {duckdb_path}")
    app.state.semantic = semantic
    app.state.metadata_engine = create_async_engine(settings.metadata_db_url, pool_pre_ping=True)
    yield
    await app.state.metadata_engine.dispose()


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
