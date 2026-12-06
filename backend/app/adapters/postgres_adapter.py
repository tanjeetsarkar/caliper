import asyncio
import logging
import re
from collections.abc import Sequence
from typing import Any

import asyncpg
from sqlglot import parse_one

from app.core.cancellation import record_warehouse_interruption

_NAMED_PARAMETER = re.compile(r"%\(([A-Za-z_][A-Za-z0-9_]*)\)s")
logger = logging.getLogger(__name__)


class PostgresAdapter:
    def __init__(self, dsn: str, pool: asyncpg.Pool) -> None:
        self._dsn = dsn
        self._pool = pool

    @classmethod
    async def connect(cls, dsn: str, min_size: int = 1, max_size: int = 10) -> "PostgresAdapter":
        pool = await asyncpg.create_pool(dsn, min_size=min_size, max_size=max_size)
        return cls(dsn, pool)

    async def execute_cancellable(
        self, sql: str, parameters: dict[str, Any]
    ) -> list[dict[str, Any]]:
        postgres_sql, values = self._prepare(sql, parameters)
        async with self._pool.acquire() as connection:
            backend_pid = await connection.fetchval("SELECT pg_backend_pid()")
            query = asyncio.create_task(connection.fetch(postgres_sql, *values))
            try:
                records = await asyncio.shield(query)
            except asyncio.CancelledError:
                signalled = False
                try:
                    cancel_connection = await asyncpg.connect(self._dsn, timeout=2)
                    try:
                        signalled = await cancel_connection.fetchval(
                            "SELECT pg_cancel_backend($1)", backend_pid, timeout=2
                        )
                    finally:
                        await cancel_connection.close(timeout=2)
                except (
                    OSError,
                    TimeoutError,
                    asyncpg.PostgresError,
                    asyncpg.InterfaceError,
                ) as exc:
                    logger.warning(
                        "Warehouse cancellation control connection failed (%s)",
                        type(exc).__name__,
                    )
                if not signalled and not query.done():
                    logger.warning("Warehouse interruption was not confirmed; cancelling query")
                    query.cancel()
                outcome = await asyncio.gather(query, return_exceptions=True)
                if signalled and isinstance(outcome[0], asyncpg.QueryCanceledError):
                    record_warehouse_interruption()
                raise
        return [dict(record) for record in records]

    async def close(self) -> None:
        await self._pool.close()

    @staticmethod
    def _prepare(sql: str, parameters: dict[str, Any]) -> tuple[str, Sequence[Any]]:
        ast = parse_one(sql, read="duckdb")
        postgres_sql = ast.sql(dialect="postgres")
        values: list[Any] = []
        index_by_name: dict[str, int] = {}

        def replace_parameter(match: re.Match[str]) -> str:
            name = match.group(1)
            if name not in parameters:
                raise ValueError(f"compiled query is missing parameter {name}")
            if name not in index_by_name:
                values.append(parameters[name])
                index_by_name[name] = len(values)
            return f"${index_by_name[name]}"

        rendered = _NAMED_PARAMETER.sub(replace_parameter, postgres_sql)
        return rendered, values
