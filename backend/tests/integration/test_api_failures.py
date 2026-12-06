import asyncio
from types import SimpleNamespace

import duckdb
import pytest
from fastapi import Response
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.api.v1.query import execute_query
from app.core.contracts import QueryIntent, SecurityContext


@pytest.mark.asyncio
async def test_query_completion_does_not_hang_if_disconnect_check_swallows_cancellation() -> None:
    entered = asyncio.Event()
    finish = asyncio.Event()
    result = object()

    async def is_disconnected() -> bool:
        entered.set()
        if finish.is_set():
            return True
        try:
            await asyncio.sleep(0.2)
        except asyncio.CancelledError:
            return False
        return False

    async def execute(intent, context, trace_id, *, cancellation):
        await entered.wait()
        return result

    request = SimpleNamespace(
        headers={},
        is_disconnected=is_disconnected,
        app=SimpleNamespace(state=SimpleNamespace(query_executor=SimpleNamespace(execute=execute))),
    )
    intent = QueryIntent(model="orders", metrics=["order_count"])
    context = SecurityContext(
        subject="owner", tenant_id="acme_corp", scopes=frozenset({"query:execute"})
    )
    pending = asyncio.create_task(execute_query(intent, request, Response(), context))
    try:
        done, _ = await asyncio.wait((pending,), timeout=0.5)
        assert pending in done, "query hung while stopping its disconnect monitor"
        assert pending.result() is result
    finally:
        finish.set()
        if not pending.done():
            await asyncio.wait_for(pending, timeout=1)


@pytest.mark.asyncio
async def test_query_errors_return_traces_and_persist_failure_audits(
    query_app, metadata_engine, authorization
) -> None:
    class Warehouse:
        async def execute_cancellable(self, sql, parameters):
            if "source_table" in parameters:  # freshness watermark lookup
                return await demo.execute_cancellable(sql, parameters)
            if "timeout" in parameters.values():
                await asyncio.sleep(0.2)
            raise duckdb.Error("test warehouse failure")

    demo = query_app.state.demo_warehouse
    executor = query_app.state.query_executor
    executor._warehouse = Warehouse()
    headers = authorization(subject="failure-cases")
    body = {
        "model": "orders",
        "metrics": ["order_count"],
        "filters": [{"dimension": "region", "operator": "eq", "values": ["timeout"]}],
        "execution_options": {"timeout_ms": 30},
    }
    async with AsyncClient(
        transport=ASGITransport(app=query_app), base_url="http://test"
    ) as client:
        timeout = await client.post(
            "/api/v1/query/execute",
            headers={**headers, "X-Trace-ID": "timeout-trace"},
            json={**body, "client_request_id": "timeout-request"},
        )
        assert timeout.status_code == 504
        assert timeout.json()["detail"]["trace_id"] == "timeout-trace"
        failed = await client.post(
            "/api/v1/query/execute",
            headers={**headers, "X-Trace-ID": "failed-trace"},
            json={
                **body,
                "client_request_id": "failed-request",
                "filters": [{"dimension": "region", "operator": "eq", "values": ["failed"]}],
                "execution_options": {"timeout_ms": 1000},
            },
        )
        assert failed.status_code == 503
        assert failed.json()["detail"]["trace_id"] == "failed-trace"
        invalid = await client.post(
            "/api/v1/query/execute",
            headers={**headers, "X-Trace-ID": "invalid-trace"},
            json={
                **body,
                "client_request_id": "invalid-request",
                "metrics": ["missing_metric"],
            },
        )
        assert invalid.status_code == 422
        assert invalid.json()["detail"]["trace_id"] == "invalid-trace"

    async with metadata_engine.connect() as connection:
        rows = await connection.execute(
            text(
                "SELECT request_id, status, trace_id, total_ms, details "
                "FROM query_audit_logs WHERE subject_id = 'failure-cases'"
            )
        )
        records = {row.request_id: row for row in rows}
        assert {key: value.status for key, value in records.items()} == {
            "timeout-request": "timeout",
            "failed-request": "failed",
            "invalid-request": "failed",
        }
        assert records["timeout-request"].total_ms >= 30
        assert "compile_ms" in records["timeout-request"].details["timing_unavailable"]


@pytest.mark.asyncio
async def test_audit_store_failure_during_error_returns_explicit_503(
    query_app, authorization
) -> None:
    class BrokenEngine:
        def begin(self):
            raise SQLAlchemyError("audit is unavailable")

    query_app.state.query_executor._metadata_engine = BrokenEngine()
    async with AsyncClient(
        transport=ASGITransport(app=query_app, raise_app_exceptions=False),
        base_url="http://test",
    ) as client:
        response = await client.post(
            "/api/v1/query/execute",
            headers={**authorization(), "X-Trace-ID": "audit-trace"},
            json={"model": "orders", "metrics": ["missing_metric"]},
        )
    assert response.status_code == 503
    assert response.json()["detail"] == {
        "message": "Query audit persistence failed",
        "trace_id": "audit-trace",
    }
