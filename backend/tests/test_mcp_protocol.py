import asyncio
import socket
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import httpx
import jwt
import pytest
import uvicorn
from fastapi import FastAPI
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app.api.mcp_server import create_mcp_app
from app.gateway.auth import JWTAuthProvider

_SECRET = "local-mcp-protocol-test-secret-that-is-long-enough"


class _QueryExecutor:
    def __init__(self, semantic):
        self.semantic = semantic

    async def semantic_for_tenant(self, tenant_id):
        assert tenant_id == "acme_corp"
        return self.semantic

    async def execute(self, intent, context):
        assert intent.source_surface == "mcp_agent"
        assert context.tenant_id == "acme_corp"
        return SimpleNamespace(
            model_dump=lambda **_: {
                "data": {"schema": [{"name": "revenue"}], "columns": {"revenue": [42]}},
                "provenance": {"semantic_version": "test-version"},
            }
        )


@pytest.mark.asyncio
async def test_mcp_streamable_http_client_authenticates_and_calls_governed_tools(
    semantic_loader,
) -> None:
    parent = FastAPI()
    parent.state.auth = JWTAuthProvider(_SECRET)
    parent.state.semantic = semantic_loader
    parent.state.query_executor = _QueryExecutor(semantic_loader)
    mcp_app = create_mcp_app(parent)
    parent.mount("/mcp", mcp_app)

    now = datetime.now(UTC)
    token = jwt.encode(
        {
            "sub": "mcp-user",
            "tenant_id": "acme_corp",
            "roles": ["analyst"],
            "rls_attributes": {"allowed_org_units": []},
            "scopes": ["mcp:connect", "catalog:read", "query:execute"],
            "iat": now,
            "exp": now + timedelta(minutes=5),
        },
        _SECRET,
        algorithm="HS256",
    )
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP)
    sock.bind(("127.0.0.1", 0))
    sock.listen(128)
    sock.setblocking(False)
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(parent, lifespan="off", log_level="error"))
    server_task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        for _ in range(500):
            if server.started:
                break
            await asyncio.sleep(0.01)
        assert server.started
        async with mcp_app.router.lifespan_context(mcp_app):
            async with httpx.AsyncClient() as anonymous_client:
                rejected = await anonymous_client.post(f"http://127.0.0.1:{port}/mcp/", json={})
                assert rejected.status_code == 401
            async with httpx.AsyncClient(
                headers={"Authorization": f"Bearer {token}"},
            ) as http_client:
                async with streamable_http_client(
                    f"http://127.0.0.1:{port}/mcp/",
                    http_client=http_client,
                ) as (read_stream, write_stream, _):
                    async with ClientSession(read_stream, write_stream) as client:
                        await client.initialize()
                        tools = await client.list_tools()
                        assert {tool.name for tool in tools.tools} == {
                            "list_semantic_catalog",
                            "lookup_glossary_term",
                            "run_metric_query",
                        }
                        catalog = await client.call_tool(
                            "list_semantic_catalog",
                            {"search": "orders"},
                        )
                        assert catalog.structuredContent is not None
                        assert catalog.structuredContent["models"][0]["name"] == "orders"
                        glossary = await client.call_tool(
                            "lookup_glossary_term",
                            {"term": "revenue"},
                        )
                        assert glossary.structuredContent is not None
                        assert glossary.structuredContent["id"] == "revenue"
                        result = await client.call_tool(
                            "run_metric_query",
                            {"intent": {"model": "orders", "metrics": ["revenue"]}},
                        )
                        assert result.structuredContent is not None
                        assert result.structuredContent["data"]["columns"]["revenue"] == [42]
    finally:
        server.should_exit = True
        await server_task
        sock.close()
