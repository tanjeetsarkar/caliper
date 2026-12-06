import asyncio
import importlib.util
import os
import socket
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import jwt
import pytest
import pytest_asyncio
import uvicorn
from alembic.migration import MigrationContext
from alembic.operations import Operations
from fastapi import FastAPI
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from app.adapters.registry import WarehouseRegistry
from app.api.v1.admin import router as admin_router
from app.api.v1.charts import router as charts_router
from app.api.v1.dashboards import router as dashboards_router
from app.api.v1.drafts import router as drafts_router
from app.api.v1.exports import router as exports_router
from app.api.v1.query import router as query_router
from app.api.v1.versions import router as versions_router
from app.config import Settings
from app.gateway.auth import JWTAuthProvider
from app.gitrepo import GitRepo, seed_bare_repository
from app.router.executor import QueryExecutor
from app.router.job_queue import PostgresJobQueue
from app.semantic.state import SemanticState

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
        "0008_git_refoundation.py",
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
        role="viewer",
        name=None,
    ):
        token = jwt.encode(
            {
                "sub": subject,
                "name": name or subject,
                "tenant_id": tenant,
                "roles": [role, *(roles or ["executive"])],
                "rls_attributes": {"allowed_org_units": allowed_org_units or []},
                "scopes": scopes or [],
                "iat": datetime.now(UTC),
                "exp": datetime.now(UTC) + timedelta(seconds=expires_in),
            },
            TEST_SECRET,
            algorithm="HS256",
        )
        return {"Authorization": f"Bearer {token}"}

    return issue


@pytest.fixture
def semantic_remote(tmp_path):
    """A bare Git repository holding the demo semantic models (the 'remote')."""
    remote = tmp_path / "semantic-remote.git"
    seed_bare_repository(
        remote, Path(__file__).resolve().parents[3] / "semantic_models", root="semantic_models"
    )
    return remote


@pytest_asyncio.fixture
async def query_app(metadata_engine, semantic_loader, seeded_database, semantic_remote, tmp_path):
    app = FastAPI()
    app.state.metadata_engine = metadata_engine
    app.state.auth = JWTAuthProvider(TEST_SECRET)
    app.state.settings = Settings(jwt_secret=TEST_SECRET, duckdb_path=str(seeded_database))
    repo = GitRepo(tmp_path / "semantic-cache.git", str(semantic_remote), root="semantic_models")
    state = SemanticState(repo, metadata_engine, ttl_seconds=0)
    await state.start()
    registry = WarehouseRegistry(duckdb_path=str(seeded_database))
    app.state.semantic_state = state
    app.state.warehouse_registry = registry
    app.state.query_executor = QueryExecutor(state, registry, metadata_engine)
    semantic = await state.current()
    # The real demo warehouse, for fakes that pass freshness-watermark reads through.
    app.state.demo_warehouse = await registry.adapter_for(
        "primary_warehouse", semantic.data_sources["primary_warehouse"]
    )
    app.state.job_queue = PostgresJobQueue(metadata_engine)
    for router in (
        query_router,
        exports_router,
        charts_router,
        dashboards_router,
        drafts_router,
        versions_router,
        admin_router,
    ):
        app.include_router(router)
    try:
        yield app
    finally:
        await app.state.query_executor.close()
        await registry.close()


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
