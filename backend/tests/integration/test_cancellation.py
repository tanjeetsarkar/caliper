import asyncio
import os
import time
import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import text

from app.adapters.postgres_adapter import PostgresAdapter


class _SlowPostgresWarehouse:
    def __init__(self, adapter, delay_seconds: float) -> None:
        self.adapter = adapter
        self.delay_seconds = delay_seconds
        self.prefix = f"caliper_cancel_{uuid.uuid4().hex}"
        self.started = 0
        self.interrupted = 0
        self.completed = 0

    async def execute_cancellable(self, sql, parameters):
        index = self.started
        self.started += 1
        try:
            rows = await self.adapter.execute_cancellable(
                f"SELECT pg_sleep({self.delay_seconds}) AS {self.prefix}_{index}, 1 AS order_count",
                {},
            )
        except asyncio.CancelledError:
            self.interrupted += 1
            raise
        self.completed += 1
        return rows


async def _active_pid(engine, marker: str) -> int | None:
    async with engine.connect() as connection:
        result = await connection.execute(
            text(
                "SELECT pid FROM pg_stat_activity "
                "WHERE state = 'active' AND query LIKE :marker AND pid <> pg_backend_pid()"
            ),
            {"marker": f"%{marker}%"},
        )
        return result.scalar_one_or_none()


async def _wait_for_active(engine, marker: str) -> int:
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        pid = await _active_pid(engine, marker)
        if pid is not None:
            return pid
        await asyncio.sleep(0.01)
    raise AssertionError(f"database query did not start: {marker}")


async def _wait_for_interruption(engine, marker: str, warehouse, expected: int) -> None:
    deadline = time.monotonic() + min(1.7, warehouse.delay_seconds * 0.85)
    while time.monotonic() < deadline:
        if warehouse.interrupted >= expected and await _active_pid(engine, marker) is None:
            return
        await asyncio.sleep(0.01)
    raise AssertionError(f"started database query did not stop after disconnect: {marker}")


@pytest.mark.asyncio
async def test_rapid_filter_disconnects_interrupt_started_database_queries(
    query_app, live_query_server, metadata_engine, authorization
) -> None:
    chaos_ms = int(os.environ.get("CHAOS_LATENCY_MS", "2000"))
    assert chaos_ms >= 2000
    dsn = metadata_engine.url.set(drivername="postgresql").render_as_string(hide_password=False)
    adapter = await PostgresAdapter.connect(dsn, min_size=1, max_size=5)
    warehouse = _SlowPostgresWarehouse(adapter, chaos_ms / 1000)
    query_app.state.query_executor._warehouse = warehouse
    subject = f"cancel_{uuid.uuid4().hex}"
    headers = authorization(subject=subject)
    base = {
        "model": "orders",
        "metrics": ["order_count"],
        "execution_options": {"timeout_ms": 10000},
    }

    def body(value: str) -> dict:
        return {
            **base,
            "filters": [{"dimension": "region", "operator": "eq", "values": [value]}],
            "client_request_id": str(uuid.uuid4()),
        }

    try:
        async with AsyncClient(base_url=live_query_server, timeout=15) as client:
            first = asyncio.create_task(
                client.post("/api/v1/query/execute", headers=headers, json=body("shared"))
            )
            shared_marker = f"{warehouse.prefix}_0"
            await _wait_for_active(metadata_engine, shared_marker)
            second = asyncio.create_task(
                client.post("/api/v1/query/execute", headers=headers, json=body("shared"))
            )
            await asyncio.sleep(0.2)
            first.cancel()
            await asyncio.gather(first, return_exceptions=True)
            await asyncio.sleep(0.2)
            assert await _active_pid(metadata_engine, shared_marker) is not None
            response = await second
            assert response.status_code == 200
            assert response.json()["provenance"]["cache_status"] == "coalesced"
            assert warehouse.started == 1 and warehouse.interrupted == 0

            attempts = 20
            for index in range(attempts):
                marker = f"{warehouse.prefix}_{index + 1}"
                pending = asyncio.create_task(
                    client.post(
                        "/api/v1/query/execute",
                        headers=headers,
                        json=body(f"filter-{index}"),
                    )
                )
                await _wait_for_active(metadata_engine, marker)
                pending.cancel()
                await asyncio.gather(pending, return_exceptions=True)
                await _wait_for_interruption(metadata_engine, marker, warehouse, index + 1)

            latest = await client.post(
                "/api/v1/query/execute", headers=headers, json=body("latest")
            )
            assert latest.status_code == 200
            assert latest.json()["data"]["columns"]["order_count"] == [1]
            assert warehouse.started == attempts + 2
            assert warehouse.interrupted / attempts > 0.95
            assert warehouse.completed == 2
            async with metadata_engine.connect() as connection:
                audit = await connection.execute(
                    text(
                        "SELECT status, COUNT(*) AS count FROM query_audit_logs "
                        "WHERE subject_id = :subject GROUP BY status"
                    ),
                    {"subject": subject},
                )
                assert {row.status: row.count for row in audit} == {
                    "cancelled": attempts + 1,
                    "completed": 2,
                }
                telemetry = await connection.execute(
                    text(
                        "SELECT event_type, COUNT(*) AS count FROM product_events "
                        "WHERE subject_id=:subject "
                        "AND attributes->>'measurement'='warehouse_interrupt_v2' "
                        "GROUP BY event_type"
                    ),
                    {"subject": subject},
                )
                assert {row.event_type: row.count for row in telemetry} == {
                    "client_aborted": attempts + 1,
                    "warehouse_cancelled": attempts,
                }
            print(
                f"Started and disconnected: {attempts}; actual database interruptions: "
                f"{warehouse.interrupted}; efficiency: {warehouse.interrupted / attempts:.1%}."
            )
    finally:
        await adapter.close()
