from collections.abc import Awaitable, Callable, Mapping
from typing import Any, Protocol, runtime_checkable

from app.core.contracts import QueryIntent, QueryResult, SecurityContext


class CacheStore(Protocol):
    async def get(self, key: str) -> QueryResult | None: ...
    async def set(self, key: str, value: QueryResult, ttl_seconds: int) -> None: ...


class JobQueue(Protocol):
    async def enqueue(self, payload: dict[str, Any], priority: str) -> str: ...


@runtime_checkable
class WarehouseAdapter(Protocol):
    async def execute_cancellable(
        self, sql: str, parameters: dict[str, Any]
    ) -> list[dict[str, Any]]: ...


class WarehouseResolver(Protocol):
    async def adapter_for(
        self, source_name: str | None, config: Mapping[str, Any]
    ) -> WarehouseAdapter: ...


class AuthProvider(Protocol):
    def authenticate(self, token: str) -> SecurityContext: ...


QueryHandler = Callable[[QueryIntent, SecurityContext], Awaitable[QueryResult]]
