import json
from typing import Any, cast

from fastapi import HTTPException
from mcp.server.fastmcp import Context, FastMCP
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api.dependencies import require_scope
from app.api.v1.catalog import catalog_payload
from app.core.contracts import QueryIntent, SecurityContext
from app.core.errors import PolicyViolation
from app.router.executor import FreshnessUnavailableError, QueryExecutor
from app.semantic.loader import SemanticLoader


class MCPBearerAuthMiddleware:
    def __init__(self, app: ASGIApp, auth_provider: Any) -> None:
        self.app = app
        self.auth_provider = auth_provider

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = dict(scope.get("headers", []))
        value = headers.get(b"authorization", b"").decode("latin-1")
        scheme, _, token = value.partition(" ")
        if scheme.casefold() != "bearer" or not token:
            await _unauthorized(send, 401, "Bearer token required")
            return
        try:
            context: SecurityContext = self.auth_provider.authenticate(token)
            require_scope(context, "mcp:connect")
        except PolicyViolation as exc:
            await _unauthorized(send, 401, str(exc))
            return
        except HTTPException as exc:
            await _unauthorized(send, exc.status_code, str(exc.detail))
            return
        scope.setdefault("state", {})["security_context"] = context
        await self.app(scope, receive, send)


async def _unauthorized(send: Send, status: int, message: str) -> None:
    body = json.dumps({"detail": message}).encode()
    await send(
        {
            "type": "http.response.start",
            "status": status,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
                (b"www-authenticate", b"Bearer"),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})


def _request_context(ctx: Context[Any, Any, Any]) -> SecurityContext:
    request = ctx.request_context.request
    if request is None:
        raise RuntimeError("MCP request context is unavailable")
    security = request.scope.get("state", {}).get("security_context")
    if not isinstance(security, SecurityContext):
        raise RuntimeError("Authenticated MCP identity is unavailable")
    return security


def create_mcp_app(parent_app: Any) -> Any:
    server = FastMCP(
        name="Caliper",
        instructions="Governed semantic catalog and metric queries.",
        streamable_http_path="/",
        stateless_http=True,
        json_response=True,
    )

    @server.tool()
    async def list_semantic_catalog(
        ctx: Context[Any, Any, Any], search: str = ""
    ) -> dict[str, Any]:
        """List semantic models visible to the authenticated user."""
        context = _request_context(ctx)
        require_scope(context, "catalog:read")
        semantic: SemanticLoader = await parent_app.state.query_executor.semantic_for_tenant(
            context.tenant_id
        )
        if len(search) > 128:
            raise ValueError("search must not exceed 128 characters")
        return catalog_payload(semantic, context, search)

    @server.tool()
    async def lookup_glossary_term(ctx: Context[Any, Any, Any], term: str) -> dict[str, Any]:
        """Look up one exact governed glossary ID, label, or synonym."""
        context = _request_context(ctx)
        require_scope(context, "catalog:read")
        needle = term.strip().casefold()
        if not needle:
            raise ValueError("term must not be empty")
        semantic: SemanticLoader = await parent_app.state.query_executor.semantic_for_tenant(
            context.tenant_id
        )
        match = next(
            (
                item
                for item in semantic.glossary["terms"]
                if needle
                in {
                    item["id"].casefold(),
                    item["label"].casefold(),
                    *(synonym.casefold() for synonym in item.get("synonyms", [])),
                }
            ),
            None,
        )
        if match is None:
            raise ValueError("glossary term not found")
        return cast(dict[str, Any], match)

    @server.tool()
    async def run_metric_query(
        ctx: Context[Any, Any, Any], intent: dict[str, Any]
    ) -> dict[str, Any]:
        """Execute a semantic query through Caliper's canonical secured executor."""
        context = _request_context(ctx)
        require_scope(context, "query:execute")
        query = QueryIntent.model_validate(intent).model_copy(
            update={"source_surface": "mcp_agent"}
        )
        executor: QueryExecutor = parent_app.state.query_executor
        try:
            result = await executor.execute(query, context)
            return result.model_dump(mode="json", by_alias=True)
        except (ValueError, FreshnessUnavailableError):
            raise

    http_app = server.streamable_http_app()
    http_app.add_middleware(MCPBearerAuthMiddleware, auth_provider=parent_app.state.auth)
    http_app.state.fastmcp_server = server
    return http_app
