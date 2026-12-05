from collections.abc import Awaitable, Callable
from typing import Any, Protocol

from app.core.contracts import QueryIntent, QueryResult, SecurityContext


class CacheStore(Protocol):
    async def get(self, key: str) -> QueryResult | None: ...
    async def set(self, key: str, value: QueryResult, ttl_seconds: int) -> None: ...


class JobQueue(Protocol):
    async def enqueue(self, payload: dict[str, Any], priority: str) -> str: ...


class WarehouseAdapter(Protocol):
    def execute(self, sql: str, parameters: dict[str, Any]) -> list[dict[str, Any]]: ...
    async def execute_cancellable(
        self, sql: str, parameters: dict[str, Any]
    ) -> list[dict[str, Any]]: ...
    def close(self) -> None: ...


class AuthProvider(Protocol):
    def authenticate(self, token: str) -> SecurityContext: ...


class GitDraftProvider(Protocol):
    async def create_draft(self, model_yaml: str, title: str) -> str: ...


QueryHandler = Callable[[QueryIntent, SecurityContext], Awaitable[QueryResult]]
