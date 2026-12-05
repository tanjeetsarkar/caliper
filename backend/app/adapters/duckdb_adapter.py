from pathlib import Path
from typing import Any

import duckdb


class DuckDBAdapter:
    def __init__(self, path: str | Path, read_only: bool = True) -> None:
        self._connection = duckdb.connect(str(path), read_only=read_only)

    def execute(self, sql: str, parameters: dict[str, Any]) -> list[dict[str, Any]]:
        cursor = self._connection.execute(sql, parameters)
        description = cursor.description
        if description is None:
            return []
        names = [column[0] for column in description]
        return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]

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
