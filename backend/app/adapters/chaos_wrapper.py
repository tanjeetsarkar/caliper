import asyncio
from typing import Any

from app.core.protocols import WarehouseAdapter


class ChaosWarehouseAdapter:
    def __init__(self, adapter: WarehouseAdapter, latency_ms: int, environment: str) -> None:
        if environment != "local":
            raise ValueError("chaos latency injection is only available in local development")
        if latency_ms < 0:
            raise ValueError("latency_ms cannot be negative")
        self._adapter = adapter
        self._latency_ms = latency_ms

    async def execute_cancellable(
        self, sql: str, parameters: dict[str, object]
    ) -> list[dict[str, Any]]:
        if self._latency_ms:
            await asyncio.sleep(self._latency_ms / 1000)
        return await self._adapter.execute_cancellable(sql, parameters)

    def execute(self, sql: str, parameters: dict[str, object]) -> list[dict[str, object]]:
        return self._adapter.execute(sql, parameters)

    def close(self) -> None:
        self._adapter.close()
