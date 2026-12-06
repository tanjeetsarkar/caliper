import asyncio
import importlib.util
import os
import socket
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import jwt
import pytest
import pytest_asyncio
import uvicorn
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import FastAPI
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.adapters.duckdb_adapter import DuckDBAdapter
from app.api.spreadsheet_cors import SpreadsheetRefreshCors
from app.api.v1.phase4 import router as phase4_router
from app.api.v1.query import router as query_router
from app.api.v1.releases import router as releases_router
from app.gateway.auth import JWTAuthProvider
from app.router.executor import QueryExecutor
from app.router.job_queue import PostgresJobQueue

TEST_SECRET = "local-integration-signing-secret-that-is-long-enough"


def _upgrade_schema(
    connection,
    migrations=(
        "0001_phase0_metadata.py",
        "0002_phase2_query_metadata.py",
        "0003_phase4_governance.py",
        "0004_tenant_semantics.py",
        "0005_spreadsheet_codes.py",
        "0006_semantic_releases.py",
        "0007_observability.py",
    ),
) -> None:
    versions = Path(__file__).resolve().parents[2] / "alembic" / "versions"
    with Operations.context(MigrationContext.configure(connection)):
        for index, name in enumerate(migrations):
            spec = importlib.util.spec_from_file_location(
                f"caliper_test_migration_{index}", versions / name
            )
            assert spec is not None and spec.loader is not None
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            module.upgrade()


@pytest_asyncio.fixture
async def empty_metadata_engine():
    url = os.environ.get("CALIPER_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set CALIPER_TEST_DATABASE_URL to run PostgreSQL integration tests")
    schema = f"caliper_test_{uuid.uuid4().hex}"
    admin = create_async_engine(url)
    async with admin.begin() as connection:
        await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_async_engine(url, connect_args={"server_settings": {"search_path": schema}})
    try:
        yield engine
    finally:
        await engine.dispose()
        async with admin.begin() as connection:
            await connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        await admin.dispose()


@pytest_asyncio.fixture
async def metadata_engine(empty_metadata_engine):
    async with empty_metadata_engine.begin() as connection:
        await connection.run_sync(_upgrade_schema)
        await connection.execute(
            text(
                "INSERT INTO tenants (id, name) "
                "VALUES ('acme_corp', 'Acme'), ('globex_inc', 'Globex')"
            )
        )
    return empty_metadata_engine


@pytest.fixture
def apply_migrations():
    return _upgrade_schema


@pytest.fixture
def authorization():
    def issue(
        subject="integration",
        tenant="acme_corp",
        roles=None,
        scopes=None,
        expires_in=300,
        allowed_org_units=None,
    ):
        token = jwt.encode(
            {
                "sub": subject,
                "tenant_id": tenant,
                "roles": roles or ["executive"],
                "rls_attributes": {"allowed_org_units": allowed_org_units or []},
                "scopes": scopes or ["query:execute", "catalog:read", "dashboard:read"],
                "iat": datetime.now(UTC),
                "exp": datetime.now(UTC) + timedelta(seconds=expires_in),
            },
            TEST_SECRET,
            algorithm="HS256",
        )
        return {"Authorization": f"Bearer {token}"}

    return issue


@pytest_asyncio.fixture
async def query_app(metadata_engine, semantic_loader, seeded_database):
    app = FastAPI()
    app.add_middleware(SpreadsheetRefreshCors)
    app.state.metadata_engine = metadata_engine
    app.state.auth = JWTAuthProvider(TEST_SECRET)
    app.state.semantic = semantic_loader
    app.state.settings = SimpleNamespace(
        environment="local",
        jwt_secret=SecretStr(TEST_SECRET),
        github_repository=None,
        github_token=None,
        github_webhook_secret=None,
        github_base_branch="main",
        github_semantic_root="semantic_models",
        github_governance_token=None,
        github_check_app_id=None,
    )
    adapter = DuckDBAdapter(seeded_database)
    app.state.query_executor = QueryExecutor(
        semantic_loader, adapter, metadata_engine, seeded_database
    )
    app.state.job_queue = PostgresJobQueue(metadata_engine, semantic_loader.semantic_version)
    app.include_router(query_router)
    app.include_router(phase4_router)
    app.include_router(releases_router)
    try:
        yield app
    finally:
        await app.state.query_executor.close()
        adapter.close()


@pytest_asyncio.fixture
async def live_query_server(query_app):
    query_app.add_api_route("/test-ready", lambda: {"ready": True}, methods=["GET"])
    # Declaring TCP lets asyncio enable TCP_NODELAY on accepted connections.
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP)
    sock.bind(("127.0.0.1", 0))
    sock.listen(128)
    sock.setblocking(False)
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(query_app, lifespan="off", log_level="error"))
    task = asyncio.create_task(server.serve(sockets=[sock]))
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(500):
            if server.started:
                break
            await asyncio.sleep(0.01)
        assert server.started
        async with AsyncClient(base_url=url) as client:
            assert (await client.get("/test-ready")).status_code == 200
        yield url
    finally:
        server.should_exit = True
        await task
        sock.close()
