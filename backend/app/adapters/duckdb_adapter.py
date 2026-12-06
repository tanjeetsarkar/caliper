import asyncio
import threading
from pathlib import Path
from typing import Any

import duckdb

from app.core.cancellation import record_warehouse_interruption


class DuckDBAdapter:
    def __init__(self, path: str | Path, read_only: bool = True) -> None:
        self._path = str(path)
        self._read_only = read_only
        self._connection = duckdb.connect(self._path, read_only=read_only)

    def execute(self, sql: str, parameters: dict[str, Any]) -> list[dict[str, Any]]:
        cursor = self._connection.execute(sql, parameters)
        description = cursor.description
        if description is None:
            return []
        names = [column[0] for column in description]
        return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]

    async def execute_cancellable(
        self, sql: str, parameters: dict[str, Any]
    ) -> list[dict[str, Any]]:
        handle = _DuckDBExecution(self._path, self._read_only)
        task = asyncio.create_task(asyncio.to_thread(handle.execute, sql, parameters))
        try:
            return await asyncio.shield(task)
        except asyncio.CancelledError:
            while not task.done():
                handle.cancel()
                await asyncio.wait((task,), timeout=0.01)
            outcome = await asyncio.gather(task, return_exceptions=True)
            if isinstance(outcome[0], duckdb.InterruptException):
                record_warehouse_interruption()
            raise

    def row_counts(self) -> dict[str, int]:
        tables = ("fct_orders", "fct_account_monthly_snapshots", "rollup_cohort_additive")
        counts: dict[str, int] = {}
        for table in tables:
            row = self._connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()
            if row is None:
                raise RuntimeError(f"count query returned no result for {table}")
            counts[table] = int(row[0])
        return counts

    def close(self) -> None:
        self._connection.close()


class _DuckDBExecution:
    def __init__(self, path: str, read_only: bool) -> None:
        self._path = path
        self._read_only = read_only
        self._lock = threading.Lock()
        self._connection: duckdb.DuckDBPyConnection | None = None
        self._cancel_requested = False

    def execute(self, sql: str, parameters: dict[str, Any]) -> list[dict[str, Any]]:
        connection = duckdb.connect(self._path, read_only=self._read_only)
        try:
            with self._lock:
                if self._cancel_requested:
                    raise InterruptedError("DuckDB execution cancelled before query start")
                self._connection = connection
            cursor = connection.execute(sql, parameters)
            description = cursor.description
            if description is None:
                return []
            names = [column[0] for column in description]
            return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]
        finally:
            with self._lock:
                self._connection = None
            connection.close()

    def cancel(self) -> None:
        with self._lock:
            self._cancel_requested = True
            if self._connection is not None:
                self._connection.interrupt()
