import asyncio
import shutil
import socket
import uuid

import httpx
import pytest
import pytest_asyncio
import uvicorn
import yaml
from httpx import ASGITransport, AsyncClient
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import text

from app.api.mcp_server import create_mcp_app
from app.api.v1.catalog import router as catalog_router
from app.core.errors import SemanticBundleUnavailable
from app.router.job_queue import run_worker
from app.semantic.loader import SemanticLoader
from app.semantic.registry import TenantSemanticRegistry, tenant_bundle_path


@pytest_asyncio.fixture
async def tenant_registry(tmp_path, metadata_engine, semantic_loader):
    root = tmp_path / "semantic_models"
    shutil.copytree(semantic_loader.root, root, ignore=shutil.ignore_patterns("tenants"))
    baseline = SemanticLoader(root).load()
    registry = TenantSemanticRegistry(baseline, metadata_engine)
    await registry.bootstrap()
    return registry, root


def _tenant_bundle(root, tenant, mutate):
    destination = root / tenant_bundle_path(tenant)
    shutil.copytree(root, destination, ignore=shutil.ignore_patterns("tenants"))
    path = destination / "models" / "orders.yaml"
    document = yaml.safe_load(path.read_text(encoding="utf-8"))
    mutate(document["model"])
    path.write_text(yaml.safe_dump(document, sort_keys=False), encoding="utf-8")
    return SemanticLoader(destination).load()


async def _activate(metadata_engine, tenant, bundle, *, status="approved", path=None):
    approval_id = uuid.uuid4()
    draft_id = uuid.uuid4()
    async with metadata_engine.begin() as connection:
        await connection.execute(
            text(
                """
                INSERT INTO approval_requests
                    (id, tenant_id, maker_user_id, checker_user_id, status,
                     payload, artifact_type, artifact_digest)
                VALUES (:id, :tenant, 'maker', 'checker', :status, '{}',
                        'semantic_model', :digest)
                """
            ),
            {
                "id": approval_id,
                "tenant": tenant,
                "status": status,
                "digest": bundle.semantic_version.removeprefix("sha256:"),
            },
        )
        await connection.execute(
            text(
                """
                INSERT INTO metric_drafts
                    (id, tenant_id, owner_id, model_name, metric_name, definition, status)
                VALUES (:id, :tenant, 'maker', 'orders', :name, '{}', 'merged')
                """
            ),
            {"id": draft_id, "tenant": tenant, "name": f"test_{draft_id.hex}"},
        )
        await connection.execute(
            text(
                """
                INSERT INTO semantic_releases
                    (draft_id, tenant_id, approval_id, base_version, candidate_version,
                     source_files, checked_head, checked_at, merge_commit, activated_at)
                VALUES (:draft, :tenant, :approval, 'old-version', :candidate, '{}',
                        :head, NOW(), :merge, NOW())
                """
            ),
            {
                "draft": draft_id,
                "tenant": tenant,
                "approval": approval_id,
                "candidate": bundle.semantic_version,
                "head": "a" * 40,
                "merge": "b" * 40,
            },
        )
        await connection.execute(
            text(
                """
                UPDATE tenant_semantic_bundles
                SET relative_path=:path, semantic_version=:version, approval_id=:approval
                WHERE tenant_id=:tenant
                """
            ),
            {
                "path": path or tenant_bundle_path(tenant),
                "version": bundle.semantic_version,
                "approval": approval_id,
                "tenant": tenant,
            },
        )
    return approval_id


def _double_revenue(model):
    metric = next(item for item in model["metrics"] if item["name"] == "revenue")
    metric.update(label="Tenant revenue", type="derived", sql="SUM(orders.amount) * 2")


@pytest.mark.asyncio
async def test_tenant_versions_isolate_catalog_query_cache_and_queued_jobs(
    tenant_registry, query_app, metadata_engine, authorization
):
    registry, root = tenant_registry
    executor = query_app.state.query_executor
    previous_semantic = executor._semantic
    executor._semantic = registry
    query_app.include_router(catalog_router)
    headers_a = authorization(subject="same-user", tenant="acme_corp")
    headers_b = authorization(subject="same-user", tenant="globex_inc")
    intent = {"model": "orders", "metrics": ["revenue"], "limit": 10}
    try:
        async with AsyncClient(
            transport=ASGITransport(app=query_app), base_url="http://test"
        ) as client:
            before_a = (await client.post("/api/v1/query/execute", headers=headers_a, json=intent))
            before_b = (await client.post("/api/v1/query/execute", headers=headers_b, json=intent))
            assert before_a.status_code == before_b.status_code == 200
            queued = await client.post(
                "/api/v1/query/execute",
                headers=headers_a,
                json={**intent, "execution_options": {"priority": "background"}},
            )
            assert queued.status_code == 202
            bundle = _tenant_bundle(root, "acme_corp", _double_revenue)
            await _activate(metadata_engine, "acme_corp", bundle)

            catalog_a = (await client.get("/api/v1/catalog", headers=headers_a)).json()
            catalog_b = (await client.get("/api/v1/catalog", headers=headers_b)).json()
            assert catalog_a["semantic_version"] == bundle.semantic_version
            assert catalog_b["semantic_version"] == registry.baseline.semantic_version
            orders_a = next(model for model in catalog_a["models"] if model["name"] == "orders")
            orders_b = next(model for model in catalog_b["models"] if model["name"] == "orders")
            assert next(m for m in orders_a["metrics"] if m["name"] == "revenue")["label"] == (
                "Tenant revenue"
            )
            assert next(m for m in orders_b["metrics"] if m["name"] == "revenue")["label"] == (
                "Revenue"
            )

            after_a = await client.post("/api/v1/query/execute", headers=headers_a, json=intent)
            after_b = await client.post("/api/v1/query/execute", headers=headers_b, json=intent)
            assert after_a.status_code == after_b.status_code == 200
            assert after_a.json()["data"]["columns"]["revenue"][0] == pytest.approx(
                before_a.json()["data"]["columns"]["revenue"][0] * 2
            )
            assert after_a.json()["provenance"]["semantic_version"] == bundle.semantic_version
            assert after_b.json()["data"] == before_b.json()["data"]
            assert after_b.json()["provenance"]["cache_status"] == "hit_fresh"

            worker = asyncio.create_task(run_worker(query_app.state.job_queue, executor))
            try:
                for _ in range(100):
                    job = await client.get(
                        f"/api/v1/query/jobs/{queued.json()['job_id']}", headers=headers_a
                    )
                    if job.json()["status"] == "failed":
                        break
                    await asyncio.sleep(0.03)
                assert job.json()["status"] == "failed"
                assert "semantic version changed" in job.json()["error_message"]
            finally:
                worker.cancel()
                await asyncio.gather(worker, return_exceptions=True)
    finally:
        executor._semantic = previous_semantic


@pytest.mark.asyncio
async def test_tenant_bundle_requires_independent_approval_and_pinned_content(
    tenant_registry, metadata_engine
):
    registry, root = tenant_registry
    bundle = _tenant_bundle(root, "acme_corp", _double_revenue)
    approval_id = await _activate(metadata_engine, "acme_corp", bundle, status="pending")
    with pytest.raises(SemanticBundleUnavailable, match="not independently approved"):
        await registry.get("acme_corp")
    async with metadata_engine.begin() as connection:
        await connection.execute(
            text("UPDATE approval_requests SET status='approved' WHERE id=:id"),
            {"id": approval_id},
        )
    loaded = await registry.get("acme_corp")
    assert loaded.semantic_version == bundle.semantic_version
    (bundle.root / "models" / "orders.yaml").write_text("model: {}", encoding="utf-8")
    assert await registry.get("acme_corp") is loaded
    with pytest.raises(SemanticBundleUnavailable, match="invalid"):
        await TenantSemanticRegistry(registry.baseline, metadata_engine).get("acme_corp")
    async with metadata_engine.begin() as connection:
        await connection.execute(
            text("UPDATE approval_requests SET status='rejected' WHERE id=:id"),
            {"id": approval_id},
        )
    with pytest.raises(SemanticBundleUnavailable, match="not independently approved"):
        await registry.get("acme_corp")


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["tenant_boundary", "masked_column", "subquery"])
async def test_tenant_bundles_cannot_weaken_platform_security(
    tenant_registry, metadata_engine, change
):
    registry, root = tenant_registry

    def mutate(model):
        if change == "tenant_boundary":
            model["security"]["require_tenant_isolation"] = False
        elif change == "masked_column":
            model["security"]["masked_columns"] = []
        else:
            metric = next(item for item in model["metrics"] if item["name"] == "revenue")
            metric.update(
                type="derived",
                sql="SUM(orders.amount) + (SELECT SUM(amount) FROM fct_orders)",
            )

    bundle = _tenant_bundle(root, "acme_corp", mutate)
    await _activate(metadata_engine, "acme_corp", bundle)
    with pytest.raises(SemanticBundleUnavailable, match="invalid"):
        await registry.get("acme_corp")


@pytest.mark.asyncio
async def test_tenant_cannot_point_to_another_tenants_bundle(tenant_registry, metadata_engine):
    registry, root = tenant_registry
    bundle = _tenant_bundle(root, "globex_inc", _double_revenue)
    await _activate(
        metadata_engine, "acme_corp", bundle, path=tenant_bundle_path("globex_inc")
    )
    with pytest.raises(SemanticBundleUnavailable, match="path is invalid"):
        await registry.get("acme_corp")


@pytest.mark.asyncio
async def test_real_mcp_client_matches_tenant_catalog_query_and_masking(
    tenant_registry, query_app, metadata_engine, authorization
):
    registry, root = tenant_registry
    bundle = _tenant_bundle(root, "acme_corp", _double_revenue)
    await _activate(metadata_engine, "acme_corp", bundle)
    executor = query_app.state.query_executor
    previous_semantic = executor._semantic
    executor._semantic = registry
    query_app.include_router(catalog_router)
    mcp_app = create_mcp_app(query_app)
    query_app.mount("/mcp", mcp_app)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP)
    sock.bind(("127.0.0.1", 0))
    sock.listen(128)
    sock.setblocking(False)
    server = uvicorn.Server(uvicorn.Config(query_app, lifespan="off", log_level="error"))
    server_task = asyncio.create_task(server.serve(sockets=[sock]))
    base_url = f"http://127.0.0.1:{sock.getsockname()[1]}"
    try:
        for _ in range(500):
            if server.started:
                break
            await asyncio.sleep(0.01)
        assert server.started
        async with mcp_app.router.lifespan_context(mcp_app):
            async with httpx.AsyncClient(base_url=base_url) as anonymous:
                assert (await anonymous.post("/mcp/", json={})).status_code == 401
                expired = authorization(scopes=["mcp:connect"], expires_in=-1)
                assert (await anonymous.post("/mcp/", headers=expired, json={})).status_code == 401
            versions = {}
            for tenant in ("acme_corp", "globex_inc"):
                headers = authorization(
                    subject="mcp-comparison",
                    tenant=tenant,
                    scopes=["mcp:connect", "catalog:read", "query:execute"],
                )
                intent = {
                    "model": "orders",
                    "metrics": ["revenue", "order_count"],
                    "dimensions": [{"name": "customer_email"}],
                    "tenant_id": "acme_corp",
                    "limit": 5,
                }
                async with httpx.AsyncClient(base_url=base_url, headers=headers) as http_client:
                    catalog_response = await http_client.get("/api/v1/catalog?search=orders")
                    api_result = await http_client.post("/api/v1/query/execute", json=intent)
                    assert catalog_response.status_code == api_result.status_code == 200
                    async with streamable_http_client(
                        f"{base_url}/mcp/", http_client=http_client
                    ) as (read_stream, write_stream, _):
                        async with ClientSession(read_stream, write_stream) as client:
                            await client.initialize()
                            catalog = await client.call_tool(
                                "list_semantic_catalog", {"search": "orders"}
                            )
                            assert catalog.structuredContent == catalog_response.json()
                            query = await client.call_tool("run_metric_query", {"intent": intent})
                            assert query.structuredContent is not None
                            assert query.structuredContent["data"] == api_result.json()["data"]
                            assert query.structuredContent["data"]["columns"]["customer_email"] == [
                                "***"
                            ]
                            version = query.structuredContent["provenance"]["semantic_version"]
                            versions[tenant] = version
                            assert version == catalog.structuredContent["semantic_version"]
                            forbidden = {
                                **intent,
                                "filters": [{
                                    "dimension": "customer_email",
                                    "operator": "eq",
                                    "values": ["a@example.invalid"],
                                }],
                            }
                            denied_api = await http_client.post(
                                "/api/v1/query/execute", json=forbidden
                            )
                            denied_mcp = await client.call_tool(
                                "run_metric_query", {"intent": forbidden}
                            )
                            assert denied_api.status_code == 403
                            assert denied_mcp.isError
            assert versions == {
                "acme_corp": bundle.semantic_version,
                "globex_inc": registry.baseline.semantic_version,
            }
    finally:
        server.should_exit = True
        await server_task
        sock.close()
        executor._semantic = previous_semantic
