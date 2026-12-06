"""Open warehouse connections for the data sources declared in project.yaml.

``project.yaml`` (in Git) says *which* data sources exist and which adapter
they use. Connection details are secrets, so they come from the environment:
``CALIPER_DS_<NAME>_URL`` (for example ``CALIPER_DS_PRIMARY_WAREHOUSE_URL``).
A DuckDB source without a URL falls back to ``DUCKDB_PATH`` for the demo.
"""

import asyncio
import os
import re
from collections.abc import Mapping
from typing import Any

import asyncpg

from app.adapters.chaos_wrapper import ChaosWarehouseAdapter
from app.adapters.duckdb_adapter import DuckDBAdapter
from app.adapters.postgres_adapter import PostgresAdapter
from app.core.errors import ModelValidationError
from app.core.protocols import WarehouseAdapter

DEFAULT_SOURCE = "default"
SUPPORTED_ADAPTERS = ("duckdb", "postgres")


def env_var_for(source_name: str) -> str:
    return f"CALIPER_DS_{re.sub(r'[^A-Za-z0-9]', '_', source_name).upper()}_URL"


class WarehouseRegistry:
    def __init__(
        self,
        *,
        duckdb_path: str,
        environment: str = "local",
        chaos_latency_ms: int = 0,
        env: Mapping[str, str] | None = None,
    ) -> None:
        self._duckdb_path = duckdb_path
        self._environment = environment
        self._chaos_latency_ms = chaos_latency_ms
        self._env = env if env is not None else os.environ
        self._adapters: dict[str, DuckDBAdapter | PostgresAdapter] = {}
        self._lock = asyncio.Lock()

    def describe(self, source_name: str, config: Mapping[str, Any]) -> dict[str, Any]:
        """Connection summary that is safe to show to administrators (no secrets)."""
        variable = env_var_for(source_name)
        return {
            "name": source_name,
            "adapter": config.get("adapter", "duckdb"),
            "description": str(config.get("description") or ""),
            "env_var": variable,
            "configured": bool(self._env.get(variable))
            or config.get("adapter", "duckdb") == "duckdb",
            "watermark_table": config.get("watermark_table"),
        }

    async def adapter_for(
        self, source_name: str | None, config: Mapping[str, Any]
    ) -> WarehouseAdapter:
        name = source_name or DEFAULT_SOURCE
        async with self._lock:
            adapter = self._adapters.get(name)
            if adapter is None:
                adapter = await self._open(name, config)
                self._adapters[name] = adapter
        if self._chaos_latency_ms:
            return ChaosWarehouseAdapter(adapter, self._chaos_latency_ms, self._environment)
        return adapter

    async def test(self, source_name: str, config: Mapping[str, Any]) -> None:
        adapter = await self._open(source_name, config)
        try:
            await adapter.execute_cancellable("SELECT 1 AS ok", {})
        finally:
            await _close(adapter)

    async def close(self) -> None:
        adapters = list(self._adapters.values())
        self._adapters.clear()
        for adapter in adapters:
            await _close(adapter)

    async def _open(
        self, name: str, config: Mapping[str, Any]
    ) -> DuckDBAdapter | PostgresAdapter:
        kind = config.get("adapter", "duckdb")
        url = self._env.get(env_var_for(name), "").strip()
        if kind == "duckdb":
            path = url.removeprefix("duckdb:///").removeprefix("duckdb://") or self._duckdb_path
            if not os.path.isfile(path):
                raise ModelValidationError(
                    f"DuckDB file for data source '{name}' was not found: {path}"
                )
            return DuckDBAdapter(path, read_only=True)
        if kind == "postgres":
            if not url:
                raise ModelValidationError(
                    f"Set {env_var_for(name)} to connect data source '{name}'"
                )
            dsn = re.sub(r"^postgresql\+\w+://", "postgresql://", url)
            try:
                return await PostgresAdapter.connect(dsn)
            except (OSError, ValueError, asyncpg.PostgresError, asyncpg.InterfaceError) as exc:
                raise ModelValidationError(
                    f"Cannot connect to data source '{name}': {type(exc).__name__}"
                ) from exc
        raise ModelValidationError(
            f"Data source '{name}' uses unsupported adapter '{kind}' "
            f"(supported: {', '.join(SUPPORTED_ADAPTERS)})"
        )


async def _close(adapter: DuckDBAdapter | PostgresAdapter) -> None:
    if isinstance(adapter, PostgresAdapter):
        await adapter.close()
    else:
        adapter.close()
