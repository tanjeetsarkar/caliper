import asyncio
import socket

import httpx
import pytest
import uvicorn
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app.api.mcp_server import create_mcp_app


@pytest.mark.asyncio
async def test_real_mcp_client_uses_governed_catalog_glossary_and_query_tools(
    query_app, authorization, semantic_loader
) -> None:
    mcp_app = create_mcp_app(query_app)
    query_app.mount("/mcp", mcp_app)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP)
    sock.bind(("127.0.0.1", 0))
    sock.listen(128)
    sock.setblocking(False)
    port = sock.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(query_app, lifespan="off", log_level="error"))
    server_task = asyncio.create_task(server.serve(sockets=[sock]))
    try:
        for _ in range(500):
            if server.started:
                break
            await asyncio.sleep(0.01)
        assert server.started
        token_headers = authorization(
            subject="mcp-user",
            scopes=["mcp:connect", "catalog:read", "query:execute"],
        )
        live_version = (await query_app.state.query_executor.semantic()).semantic_version
        async with mcp_app.router.lifespan_context(mcp_app):
            async with httpx.AsyncClient(headers=token_headers) as http_client:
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
                        assert catalog.structuredContent["semantic_version"] == live_version
                        assert catalog.structuredContent["models"][0]["name"] == "orders"

                        glossary = await client.call_tool(
                            "lookup_glossary_term",
                            {"term": "revenue"},
                        )
                        assert glossary.structuredContent is not None
                        assert glossary.structuredContent["id"] == "revenue"

                        query = await client.call_tool(
                            "run_metric_query",
                            {
                                "intent": {
                                    "model": "orders",
                                    "metrics": ["revenue"],
                                    "limit": 5,
                                }
                            },
                        )
                        assert query.structuredContent is not None
                        assert query.structuredContent["data"]["schema"][0]["name"] == "revenue"
                        assert (
                            query.structuredContent["provenance"]["semantic_version"]
                            == live_version
                        )
    finally:
        server.should_exit = True
        await server_task
        sock.close()
