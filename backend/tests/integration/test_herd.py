import asyncio
import uuid
from collections import Counter

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text


@pytest.mark.asyncio
async def test_fifty_cold_api_requests_execute_the_warehouse_once(
    query_app, metadata_engine, authorization
) -> None:
    class CountingWarehouse:
        def __init__(self, adapter):
            self.adapter = adapter
            self.executions = 0

        async def execute_cancellable(self, sql, parameters):
            if "source_table" in parameters:  # freshness watermark lookup
                return await self.adapter.execute_cancellable(sql, parameters)
            await asyncio.sleep(1)
            self.executions += 1
            return await self.adapter.execute_cancellable(sql, parameters)

    executor = query_app.state.query_executor
    warehouse = CountingWarehouse(query_app.state.demo_warehouse)
    executor._warehouse = warehouse
    subject = f"herd_{uuid.uuid4().hex}"
    headers = authorization(subject=subject)
    body = {
        "model": "orders",
        "metrics": ["order_count"],
        "filters": [{"dimension": "region", "operator": "eq", "values": [subject]}],
        "execution_options": {"timeout_ms": 10000},
    }
    async with AsyncClient(
        transport=ASGITransport(app=query_app), base_url="http://test"
    ) as client:
        responses = await asyncio.gather(
            *(
                client.post(
                    "/api/v1/query/execute",
                    headers=headers,
                    json={**body, "client_request_id": f"{subject}-{index}"},
                )
                for index in range(50)
            )
        )
    assert all(response.status_code == 200 for response in responses)
    assert warehouse.executions == 1
    assert Counter(response.json()["provenance"]["cache_status"] for response in responses) == {
        "miss": 1,
        "coalesced": 49,
    }
    async with metadata_engine.connect() as connection:
        rows = await connection.execute(
            text(
                """
                SELECT cache_status, COUNT(*) AS count
                FROM query_audit_logs WHERE subject_id = :subject
                GROUP BY cache_status
                """
            ),
            {"subject": subject},
        )
        assert {row.cache_status: row.count for row in rows} == {"miss": 1, "coalesced": 49}
    print("50 cold API requests: 1 warehouse execution, 1 miss, 49 coalesced.")
