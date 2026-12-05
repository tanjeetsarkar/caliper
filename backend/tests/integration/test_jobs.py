import asyncio
import time
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.core.contracts import QueryIntent, SecurityContext
from app.router.job_queue import PostgresJobQueue, run_worker


@pytest.mark.asyncio
async def test_jobs_claim_once_recover_with_fencing_and_enforce_identity(metadata_engine) -> None:
    queue = PostgresJobQueue(metadata_engine, "semantic-test")
    expires_at = datetime.now(UTC) + timedelta(minutes=2)
    owner = SecurityContext(
        subject="owner",
        tenant_id="acme_corp",
        scopes=frozenset({"query:execute"}),
        expires_at=expires_at,
    )
    intent = QueryIntent(
        model="orders",
        metrics=["order_count"],
        execution_options={"priority": "background"},
    )
    job_id = uuid.UUID(await queue.enqueue(intent, owner))
    first, second = await asyncio.gather(queue.claim(), queue.claim())
    job = first or second
    assert job is not None and (first is None or second is None)
    assert job["id"] == job_id
    assert job["attempts"] == 1
    assert job["expires_at"] == expires_at
    assert await queue.get_job(job_id, owner) is not None
    assert await queue.get_job(job_id, owner.model_copy(update={"subject": "other"})) is None
    assert await queue.get_job(job_id, owner.model_copy(update={"tenant_id": "globex_inc"})) is None

    await queue.recover()
    assert (await queue.get_job(job_id, owner))["status"] == "running"
    async with metadata_engine.begin() as connection:
        await connection.execute(
            text("UPDATE async_jobs SET claimed_at = NOW() - INTERVAL '4 minutes' WHERE id = :id"),
            {"id": job_id},
        )
    await queue.recover()
    recovered = await queue.claim()
    assert recovered is not None and recovered["attempts"] == 2
    await queue.complete(job_id, 1, {"obsolete": True})
    assert (await queue.get_job(job_id, owner))["status"] == "running"
    await queue.complete(job_id, 2, {"value": 42})
    completed = await queue.get_job(job_id, owner)
    assert completed["status"] == "completed"
    assert completed["result"] == {"value": 42}


@pytest.mark.asyncio
async def test_job_results_require_the_same_effective_permissions(metadata_engine, caplog) -> None:
    queue = PostgresJobQueue(metadata_engine, "semantic-test")
    expires_at = datetime.now(UTC) + timedelta(minutes=2)
    owner = SecurityContext(
        subject="owner",
        tenant_id="acme_corp",
        roles=frozenset({"executive"}),
        allowed_org_units=frozenset({"north", "south"}),
        scopes=frozenset({"query:execute", "pii:unmask"}),
        expires_at=expires_at,
    )
    intent = QueryIntent(
        model="orders",
        metrics=["order_count"],
        execution_options={"priority": "background"},
    )
    job_id = uuid.UUID(await queue.enqueue(intent, owner))
    job = await queue.claim()
    assert job is not None
    await queue.complete(job_id, job["attempts"], {"value": 42})

    refreshed = owner.model_copy(update={"expires_at": expires_at + timedelta(minutes=1)})
    assert (await queue.get_job(job_id, refreshed))["result"] == {"value": 42}
    for changed in (
        owner.model_copy(update={"roles": frozenset({"analyst"})}),
        owner.model_copy(update={"allowed_org_units": frozenset({"north"})}),
        owner.model_copy(update={"scopes": frozenset({"query:execute"})}),
        owner.model_copy(update={"expires_at": datetime.now(UTC) - timedelta(seconds=1)}),
    ):
        assert await queue.get_job(job_id, changed) is None
    async with metadata_engine.begin() as connection:
        await connection.execute(
            text("UPDATE async_jobs SET payload = payload - 'security_context' WHERE id = :id"),
            {"id": job_id},
        )
    assert await queue.get_job(job_id, owner) is None
    assert "invalid security context" in caplog.text


@pytest.mark.asyncio
async def test_jobs_require_unexpired_authorization(metadata_engine) -> None:
    queue = PostgresJobQueue(metadata_engine, "semantic-test")
    intent = QueryIntent(
        model="orders",
        metrics=["order_count"],
        execution_options={"priority": "background"},
    )
    expired = SecurityContext(
        subject="owner",
        tenant_id="acme_corp",
        scopes=frozenset({"query:execute"}),
        expires_at=datetime.now(UTC) - timedelta(seconds=1),
    )
    with pytest.raises(ValueError, match="unexpired"):
        await queue.enqueue(intent, expired)


@pytest.mark.asyncio
async def test_csv_export_event_is_committed_with_successful_job(metadata_engine) -> None:
    queue = PostgresJobQueue(metadata_engine, "semantic-test")
    owner = SecurityContext(
        subject="exporter",
        tenant_id="acme_corp",
        scopes=frozenset({"query:execute", "csv:export"}),
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    intent = QueryIntent(
        model="orders",
        metrics=["revenue"],
        source_surface="csv_export",
        client_request_id="export-request",
        execution_options={"priority": "background"},
    )
    job_id = uuid.UUID(await queue.enqueue(intent, owner))
    job = await queue.claim()
    assert job is not None
    result = {"data": {"row_count": 2}}
    await queue.complete(
        job_id,
        job["attempts"],
        result,
        export=(owner, intent),
    )

    async with metadata_engine.connect() as connection:
        rows = await connection.execute(
            text(
                "SELECT event_type, tenant_id, subject_id, attributes FROM product_events "
                "WHERE event_type='csv_export'"
            )
        )
        assert [tuple(row) for row in rows] == [
            (
                "csv_export",
                "acme_corp",
                "exporter",
                {"rows": 2, "request_id": intent.client_request_id},
            )
        ]


@pytest.mark.asyncio
async def test_expired_queued_and_abandoned_jobs_are_audited(metadata_engine) -> None:
    queue = PostgresJobQueue(metadata_engine, "semantic-test")
    owner = SecurityContext(
        subject="owner",
        tenant_id="acme_corp",
        scopes=frozenset({"query:execute"}),
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    intent = QueryIntent(
        model="orders",
        metrics=["order_count"],
        client_request_id="expired-queued",
        execution_options={"priority": "background"},
    )
    queued_id = uuid.UUID(await queue.enqueue(intent, owner))
    async with metadata_engine.begin() as connection:
        await connection.execute(
            text("UPDATE async_jobs SET expires_at = NOW() - INTERVAL '1 second' WHERE id = :id"),
            {"id": queued_id},
        )
    assert await queue.claim() is None

    abandoned = intent.model_copy(update={"client_request_id": "expired-running"})
    abandoned_id = uuid.UUID(await queue.enqueue(abandoned, owner))
    assert await queue.claim() is not None
    async with metadata_engine.begin() as connection:
        await connection.execute(
            text(
                "UPDATE async_jobs SET expires_at = NOW() - INTERVAL '1 second', "
                "claimed_at = NOW() - INTERVAL '4 minutes' WHERE id = :id"
            ),
            {"id": abandoned_id},
        )
    await queue.recover()
    async with metadata_engine.connect() as connection:
        result = await connection.execute(
            text(
                "SELECT request_id, status, semantic_version FROM query_audit_logs "
                "ORDER BY request_id"
            )
        )
        assert [tuple(row) for row in result] == [
            ("expired-queued", "timeout", "semantic-test"),
            ("expired-running", "timeout", "semantic-test"),
        ]


@pytest.mark.asyncio
async def test_background_api_is_isolated_from_interactive_queries(
    query_app, metadata_engine, authorization
) -> None:
    class Warehouse:
        def __init__(self) -> None:
            self.started = asyncio.Event()

        async def execute_cancellable(self, sql, parameters):
            if "background" in parameters.values():
                self.started.set()
                await asyncio.sleep(1.5)
            return [{"order_count": 1}]

    warehouse = Warehouse()
    executor = query_app.state.query_executor
    executor._warehouse = warehouse
    worker = asyncio.create_task(run_worker(query_app.state.job_queue, executor))
    owner = {**authorization(subject="background-owner"), "X-Trace-ID": "background-trace"}
    other_user = authorization(subject="other-user")
    other_tenant = authorization(subject="background-owner", tenant="globex_inc")
    changed_role = authorization(subject="background-owner", roles=["analyst"])
    request_id = str(uuid.uuid4())
    base = {
        "model": "orders",
        "metrics": ["order_count"],
        "filters": [{"dimension": "region", "operator": "eq", "values": ["background"]}],
        "client_request_id": request_id,
        "execution_options": {"priority": "background", "timeout_ms": 5000},
    }
    try:
        async with AsyncClient(
            transport=ASGITransport(app=query_app), base_url="http://test"
        ) as client:
            response = await client.post("/api/v1/query/execute", headers=owner, json=base)
            assert response.status_code == 202
            assert response.headers["X-Trace-ID"] == "background-trace"
            assert response.json()["request_id"] == request_id
            job_id = response.json()["job_id"]
            await asyncio.wait_for(warehouse.started.wait(), timeout=5)
            for identity in (other_user, other_tenant, changed_role):
                denied = await client.get(f"/api/v1/query/jobs/{job_id}", headers=identity)
                assert denied.status_code == 404

            interactive = {
                **base,
                "client_request_id": str(uuid.uuid4()),
                "filters": [{"dimension": "region", "operator": "eq", "values": ["interactive"]}],
                "execution_options": {"priority": "interactive", "timeout_ms": 5000},
            }
            started = time.monotonic()
            foreground = await client.post("/api/v1/query/execute", headers=owner, json=interactive)
            assert foreground.status_code == 200
            assert time.monotonic() - started < 1

            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                status = await client.get(f"/api/v1/query/jobs/{job_id}", headers=owner)
                if status.json()["status"] == "completed":
                    break
                await asyncio.sleep(0.05)
            assert status.json()["status"] == "completed"
            assert status.json()["result"]["data"]["columns"]["order_count"] == [1]
            async with metadata_engine.connect() as connection:
                records = await connection.execute(
                    text(
                        "SELECT status, trace_id FROM query_audit_logs "
                        "WHERE request_id = :request_id"
                    ),
                    {"request_id": request_id},
                )
                assert [tuple(row) for row in records] == [("completed", "background-trace")]
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)
