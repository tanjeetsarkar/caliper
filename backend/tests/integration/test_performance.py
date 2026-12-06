import math
import platform
import time
import uuid
from copy import deepcopy
from datetime import date, timedelta

import duckdb
import pytest
from httpx import AsyncClient
from sqlalchemy import text


def _p95(values: list[float]) -> float:
    return sorted(values)[math.ceil(len(values) * 0.95) - 1]


@pytest.mark.asyncio
async def test_rollup_and_interactive_cache_latency(
    live_query_server, query_app, metadata_engine, seeded_database, authorization
) -> None:
    subject = f"latency_{uuid.uuid4().hex}"
    headers = authorization(subject=subject)
    base = {
        "model": "cohort_performance",
        "metrics": ["cohort_loss_or_churn_rate", "active_volume"],
        "dimensions": [{"name": "origin_month"}, {"name": "__cohort_age__"}],
        "execution_options": {"allow_stale_cache": False},
    }
    cold_api: list[float] = []
    warehouse: list[float] = []
    cached_api: list[float] = []
    raw_api: list[float] = []
    raw_warehouse: list[float] = []
    last_body = base
    async with AsyncClient(base_url=live_query_server, timeout=15) as client:
        for index in range(-5, 50):
            last_body = {
                **base,
                "as_of_date": (date(2025, 6, 1) + timedelta(days=index)).isoformat(),
            }
            started = time.perf_counter()
            response = await client.post("/api/v1/query/execute", headers=headers, json=last_body)
            elapsed = (time.perf_counter() - started) * 1000
            assert response.status_code == 200, response.text
            result = response.json()
            assert result["provenance"]["served_via_rollup"]
            assert result["provenance"]["cache_status"] == "miss"
            if index >= 0:
                cold_api.append(elapsed)
                warehouse.append(result["provenance"]["execution_ms"])

        for _ in range(50):
            started = time.perf_counter()
            response = await client.post("/api/v1/query/execute", headers=headers, json=last_body)
            cached_api.append((time.perf_counter() - started) * 1000)
            assert response.status_code == 200, response.text
            assert response.json()["provenance"]["cache_status"] == "hit_fresh"

        executor = query_app.state.query_executor
        raw_semantic = deepcopy(await executor.semantic())
        raw_semantic.models["cohort_performance"]["model"]["rollup_table"] = None
        raw_executor = executor.with_semantic(raw_semantic)
        query_app.state.query_executor = raw_executor
        try:
            for index in range(-5, 50):
                body = {
                    **base,
                    "as_of_date": (date(2025, 6, 1) + timedelta(days=index)).isoformat(),
                }
                started = time.perf_counter()
                response = await client.post("/api/v1/query/execute", headers=headers, json=body)
                elapsed = (time.perf_counter() - started) * 1000
                assert response.status_code == 200, response.text
                result = response.json()
                assert not result["provenance"]["served_via_rollup"]
                assert result["provenance"]["cache_status"] == "miss"
                if index >= 0:
                    raw_api.append(elapsed)
                    raw_warehouse.append(result["provenance"]["execution_ms"])
        finally:
            query_app.state.query_executor = executor
            await raw_executor.close()

    async with metadata_engine.connect() as connection:
        audit = await connection.execute(
            text("SELECT compile_ms FROM query_audit_logs WHERE subject_id = :subject"),
            {"subject": subject},
        )
        compile_ms = [float(value) for value in audit.scalars()]
    with duckdb.connect(str(seeded_database), read_only=True) as connection:
        facts = connection.execute("SELECT COUNT(*) FROM fct_account_monthly_snapshots").fetchone()[
            0
        ]
        rollups = connection.execute("SELECT COUNT(*) FROM rollup_cohort_additive").fetchone()[0]
    executor = query_app.state.query_executor
    semantic = await executor.semantic()
    model = semantic.get_model("cohort_performance")
    watermark = await executor._read_watermark(
        semantic, model, await executor.warehouse_for(semantic, model)
    )
    generation = watermark[0] if watermark else "unknown"
    semantic_version = semantic.semantic_version
    print(
        f"Environment: {platform.system()} {platform.machine()}, "
        f"Python {platform.python_version()}, "
        f"DuckDB {duckdb.__version__}; facts={facts}, rollup_rows={rollups}, "
        f"generation={generation}, semantic_version={semantic_version}. "
        "Five distinct warmups per cold class; 50 cold rollup and 50 raw HTTP requests "
        "with distinct as-of dates; 50 HTTP cache hits; sequential, nearest-rank p95. "
        "Raw baseline disables rollup routing in an isolated test executor."
    )
    print(
        f"p95 warehouse rollup={_p95(warehouse):.1f}ms; HTTP rollup={_p95(cold_api):.1f}ms; "
        f"HTTP cache={_p95(cached_api):.1f}ms; warehouse raw={_p95(raw_warehouse):.1f}ms; "
        f"HTTP raw={_p95(raw_api):.1f}ms; compile={_p95(compile_ms):.1f}ms."
    )
    assert _p95(warehouse) < 100
    assert _p95(cold_api) < 100
    assert _p95(cached_api) <= 250
    assert _p95(raw_api) <= 3000
    assert _p95(compile_ms) < 40
