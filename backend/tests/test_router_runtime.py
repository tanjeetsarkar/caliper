import asyncio
import json
import shutil
import threading
from datetime import UTC, date, datetime, timedelta
from typing import Any

import duckdb
import pytest
from pydantic import ValidationError

from app.adapters.duckdb_adapter import DuckDBAdapter, _DuckDBExecution
from app.adapters.postgres_adapter import PostgresAdapter
from app.core.cancellation import CancellationObservation, warehouse_cancellation
from app.core.contracts import QueryIntent, SecurityContext
from app.router.cache_key import build_cache_key
from app.router.executor import FreshnessUnavailableError, QueryExecutor
from app.router.memory_cache import InMemoryLRUCache, SingleFlight


class _AuditConnection:
    def __init__(self, records: list[dict[str, Any]]) -> None:
        self.records = records

    async def execute(self, statement, values: dict[str, Any]) -> None:
        self.records.append(values)


class _AuditTransaction:
    def __init__(self, records: list[dict[str, Any]]) -> None:
        self.connection = _AuditConnection(records)

    async def __aenter__(self) -> _AuditConnection:
        return self.connection

    async def __aexit__(self, *args: object) -> None:
        return None


class _AuditEngine:
    def __init__(self) -> None:
        self.records: list[dict[str, Any]] = []

    def begin(self) -> _AuditTransaction:
        return _AuditTransaction(self.records)


def test_executor_serves_rollup_and_cache_with_fresh_provenance(
    semantic_loader, seeded_database
) -> None:
    async def run() -> None:
        adapter = DuckDBAdapter(seeded_database, read_only=True)
        engine = _AuditEngine()
        executor = QueryExecutor(semantic_loader, adapter, engine)
        intent = QueryIntent(
            model="cohort_performance",
            metrics=["cohort_loss_or_churn_rate", "active_volume"],
            dimensions=[{"name": "origin_month"}, {"name": "__cohort_age__"}],
            as_of_date=date(2025, 11, 30),
        )
        context = SecurityContext(subject="analyst", tenant_id="acme_corp")
        first = await executor.execute(intent, context)
        second = await executor.execute(
            intent.model_copy(update={"client_request_id": "request-2"}), context
        )
        assert first.provenance.served_via_rollup
        assert first.provenance.freshness_status == "fresh"
        assert first.state_classification == "data_present"
        assert first.data.row_count > 0
        definitions = {
            item.name: item.formula_human for item in first.provenance.metric_definitions
        }
        assert definitions["active_volume"] == "SUM(cohort_performance.current_balance_usd)"
        assert definitions["cohort_loss_or_churn_rate"] == (
            "SUM(cohort_performance.impaired_or_churned_value) / "
            "NULLIF(SUM(cohort_performance.originated_value), 0)"
        )
        assert first.request_id != second.request_id
        assert second.provenance.cache_status == "hit_fresh"
        assert engine.records[0]["cache_status"] == "miss"
        assert engine.records[1]["cache_status"] == "hit_fresh"
        assert json.loads(engine.records[0]["details"])["compiled_sql_hash"].startswith("sha256:")
        adapter.close()

    asyncio.run(run())


def test_executor_serves_stale_cache_while_refreshing_generation(
    semantic_loader, seeded_database, tmp_path
) -> None:
    database = tmp_path / "stale.duckdb"
    shutil.copy2(seeded_database, database)

    async def run() -> None:
        adapter = DuckDBAdapter(database, read_only=True)
        executor = QueryExecutor(semantic_loader, adapter, _AuditEngine())
        intent = QueryIntent(
            model="cohort_performance",
            metrics=["cohort_loss_or_churn_rate", "active_volume"],
            dimensions=[{"name": "origin_month"}, {"name": "__cohort_age__"}],
            as_of_date=date(2025, 11, 30),
        )
        context = SecurityContext(subject="analyst", tenant_id="acme_corp")
        original = await executor.execute(intent, context)
        adapter.close()

        with duckdb.connect(str(database)) as connection:
            connection.execute(
                """
                UPDATE caliper_ingestion_watermarks
                SET generation = 'generation-2', rollup_generation = 'generation-2',
                    published_at = CURRENT_TIMESTAMP
                WHERE source_table = 'fct_account_monthly_snapshots'
                """
            )

        refreshed_adapter = DuckDBAdapter(database, read_only=True)
        executor._warehouse = refreshed_adapter
        stale = await executor.execute(intent, context)
        assert stale.state_classification == "syncing_stale"
        assert stale.provenance.cache_status == "hit_stale"
        assert stale.provenance.freshness_generation == original.provenance.freshness_generation
        refresh_tasks = tuple(executor._refresh_tasks)
        assert refresh_tasks
        refresh_results = await asyncio.gather(*refresh_tasks, return_exceptions=True)
        assert refresh_results == [None]
        fresh = await executor.execute(intent, context)
        assert fresh.provenance.cache_status == "hit_fresh"
        assert fresh.provenance.freshness_generation == "generation-2"
        refreshed_adapter.close()

    asyncio.run(run())


def test_stale_refresh_coalesces_and_missing_watermark_fails_closed(
    semantic_loader, seeded_database
) -> None:
    class Warehouse:
        def __init__(self) -> None:
            self.executions = 0

        async def execute_cancellable(self, sql, parameters):
            self.executions += 1
            value = self.executions
            await asyncio.sleep(0.1)
            return [{"order_count": value}]

    async def run() -> None:
        warehouse = Warehouse()
        executor = QueryExecutor(semantic_loader, warehouse, _AuditEngine())
        generation = "first"
        published = datetime.now(UTC)
        async def watermark(*_args):
            return generation, published, False

        executor._read_watermark = watermark
        context = SecurityContext(subject="analyst", tenant_id="acme_corp")
        intent = QueryIntent(model="orders", metrics=["order_count"])
        await executor.execute(intent, context)
        generation = "second"
        stale = await asyncio.gather(*(executor.execute(intent, context) for _ in range(20)))
        assert all(result.provenance.cache_status == "hit_stale" for result in stale)
        await asyncio.gather(*tuple(executor._refresh_tasks))
        assert warehouse.executions == 2
        fresh = await executor.execute(intent, context)
        assert fresh.data.columns["order_count"] == [2]
        assert fresh.provenance.freshness_generation == "second"

        async def missing(*_args):
            raise FreshnessUnavailableError("missing watermark")

        executor._read_watermark = missing
        with pytest.raises(FreshnessUnavailableError, match="missing watermark"):
            await executor.execute(intent, context)

    asyncio.run(run())


def test_executor_distinguishes_empty_aggregate_from_zero(semantic_loader, seeded_database) -> None:
    async def run() -> None:
        adapter = DuckDBAdapter(seeded_database, read_only=True)
        executor = QueryExecutor(semantic_loader, adapter, _AuditEngine())
        context = SecurityContext(subject="analyst", tenant_id="acme_corp")
        intent = QueryIntent.model_validate(
            {
                "model": "orders",
                "metrics": ["order_count"],
                "filters": [
                    {"dimension": "region", "operator": "eq", "values": ["no-such-region"]}
                ],
            }
        )
        empty = await executor.execute(intent, context)
        assert empty.state_classification == "true_zero_empty"
        assert empty.data.row_count == 0
        assert empty.data.columns["order_count"] == []
        adapter.close()

    asyncio.run(run())


def test_query_rejects_changed_generation_during_execution(
    semantic_loader, seeded_database
) -> None:
    class Warehouse:
        async def execute_cancellable(self, sql, parameters):
            return [{"order_count": 1}]

    async def run() -> None:
        executor = QueryExecutor(semantic_loader, Warehouse(), _AuditEngine())
        published = datetime.now(UTC)
        watermarks = iter(
            [
                ("first", published, False),
                ("second", published, False),
                ("second", published, False),
                ("second", published, False),
            ]
        )
        async def watermark(*_args):
            return next(watermarks)

        executor._read_watermark = watermark
        intent = QueryIntent(model="orders", metrics=["order_count"])
        context = SecurityContext(subject="analyst", tenant_id="acme_corp")
        with pytest.raises(FreshnessUnavailableError, match="changed during"):
            await executor.execute(intent, context)
        result = await executor.execute(intent, context)
        assert result.provenance.freshness_generation == "second"
        assert result.provenance.cache_status == "miss"

    asyncio.run(run())


def test_watermark_rejects_future_publication(semantic_loader, tmp_path) -> None:
    database = tmp_path / "future.duckdb"
    with duckdb.connect(str(database)) as connection:
        connection.execute(
            """
            CREATE TABLE caliper_ingestion_watermarks (
                source_table VARCHAR, generation VARCHAR, published_at TIMESTAMPTZ,
                rollup_table VARCHAR, rollup_generation VARCHAR
            )
            """
        )
        connection.execute(
            "INSERT INTO caliper_ingestion_watermarks VALUES (?, ?, ?, NULL, NULL)",
            ["fct_orders", "future", datetime.now(UTC) + timedelta(days=1)],
        )
    adapter = DuckDBAdapter(database)
    try:
        executor = QueryExecutor(semantic_loader, adapter, _AuditEngine())
        model = semantic_loader.get_model("orders")
        with pytest.raises(FreshnessUnavailableError, match="future"):
            asyncio.run(executor._read_watermark(semantic_loader, model, adapter))
    finally:
        adapter.close()


def test_interactive_timeout_has_a_hard_cap() -> None:
    with pytest.raises(ValidationError, match="interactive"):
        QueryIntent.model_validate(
            {
                "model": "orders",
                "metrics": ["revenue"],
                "execution_options": {"timeout_ms": 15001, "priority": "interactive"},
            }
        )
    background = QueryIntent.model_validate(
        {
            "model": "orders",
            "metrics": ["revenue"],
            "execution_options": {"timeout_ms": 120000, "priority": "background"},
        }
    )
    assert background.execution_options.timeout_ms == 120000


def test_singleflight_coalesces_identical_requests_and_tracks_waiters() -> None:
    async def run() -> None:
        flight: SingleFlight[int] = SingleFlight()
        executions = 0

        async def operation() -> int:
            nonlocal executions
            executions += 1
            await asyncio.sleep(0.05)
            return 7

        results = await asyncio.gather(*(flight.run("same-key", operation) for _ in range(50)))
        assert executions == 1
        assert all(value == 7 for value, _ in results)
        assert sum(not coalesced for _, coalesced in results) == 1
        assert sum(coalesced for _, coalesced in results) == 49

    asyncio.run(run())


def test_singleflight_timeout_does_not_cancel_other_waiters(
    semantic_loader, seeded_database
) -> None:
    class SlowWarehouse:
        def __init__(self) -> None:
            self.executions = 0

        async def execute_cancellable(self, sql, parameters):
            self.executions += 1
            await asyncio.sleep(0.15)
            return [{"order_count": 1}]

    async def run() -> None:
        adapter = SlowWarehouse()
        executor = QueryExecutor(semantic_loader, adapter, _AuditEngine())

        async def no_watermark(*_args):
            return None

        executor._read_watermark = no_watermark
        context = SecurityContext(subject="analyst", tenant_id="acme_corp")
        base = {
            "model": "orders",
            "metrics": ["order_count"],
            "execution_options": {"timeout_ms": 40},
        }
        short = QueryIntent.model_validate(base)
        base["execution_options"] = {"timeout_ms": 1000}
        long = QueryIntent.model_validate(base)
        first = asyncio.create_task(executor.execute(short, context))
        await asyncio.sleep(0.01)
        second = asyncio.create_task(executor.execute(long, context))
        results = await asyncio.gather(first, second, return_exceptions=True)
        assert isinstance(results[0], TimeoutError)
        assert not isinstance(results[1], BaseException)
        assert results[1].data.columns["order_count"] == [1]
        assert adapter.executions == 1

    asyncio.run(run())


def test_singleflight_interrupts_operation_after_all_waiters_leave() -> None:
    async def run() -> None:
        flight: SingleFlight[int] = SingleFlight()
        started = asyncio.Event()
        interrupted = asyncio.Event()
        owner_observation = CancellationObservation()
        other_observation = CancellationObservation()

        async def operation() -> int:
            started.set()
            try:
                await asyncio.Event().wait()
            finally:
                interrupted.set()
                owner_observation.warehouse_interrupted = True
            return 1

        first = asyncio.create_task(
            flight.run("shared", operation, cancellation=owner_observation)
        )
        await started.wait()
        second = asyncio.create_task(
            flight.run("shared", operation, cancellation=other_observation)
        )
        await asyncio.sleep(0)
        first.cancel()
        await asyncio.gather(first, return_exceptions=True)
        assert not interrupted.is_set()
        assert not owner_observation.warehouse_interrupted
        second.cancel()
        await asyncio.gather(second, return_exceptions=True)
        assert interrupted.is_set()
        assert other_observation.warehouse_interrupted

    asyncio.run(run())


def test_duckdb_adapter_interrupts_only_cancelled_execution(seeded_database) -> None:
    async def run() -> None:
        adapter = DuckDBAdapter(seeded_database, read_only=True)
        observation = CancellationObservation()
        token = warehouse_cancellation.set(observation)
        long_query = asyncio.create_task(
            adapter.execute_cancellable(
                "SELECT SUM(SQRT(i)) FROM range(1000000000) AS values(i)", {}
            )
        )
        await asyncio.sleep(0.02)
        long_query.cancel()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(long_query, timeout=5)
        warehouse_cancellation.reset(token)
        assert observation.warehouse_interrupted
        rows = await adapter.execute_cancellable("SELECT 42 AS value", {})
        assert rows == [{"value": 42}]
        adapter.close()

    asyncio.run(run())


def test_duckdb_cancellation_waits_for_worker_cleanup(seeded_database, monkeypatch) -> None:
    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()

    def blocked_execute(self, sql, parameters):
        started.set()
        release.wait(timeout=5)
        finished.set()
        return []

    monkeypatch.setattr(_DuckDBExecution, "execute", blocked_execute)

    async def run() -> None:
        adapter = DuckDBAdapter(seeded_database, read_only=True)
        task = asyncio.create_task(adapter.execute_cancellable("SELECT 1", {}))
        await asyncio.to_thread(started.wait, 2)
        task.cancel()
        try:
            await asyncio.sleep(0.05)
            assert not task.done()
        finally:
            release.set()
        with pytest.raises(asyncio.CancelledError):
            await asyncio.wait_for(task, 2)
        assert finished.is_set()
        adapter.close()

    asyncio.run(run())


def test_duckdb_cancellation_before_execution_skips_query(seeded_database) -> None:
    handle = _DuckDBExecution(str(seeded_database), read_only=True)
    handle.cancel()
    with pytest.raises(InterruptedError, match="cancelled"):
        handle.execute("SELECT 1", {})


def test_postgres_cancellation_cleans_up_if_control_connection_fails(monkeypatch, caplog) -> None:
    import asyncpg

    async def run() -> None:
        started = asyncio.Event()
        stopped = asyncio.Event()

        class Connection:
            async def fetchval(self, sql):
                return 42

            async def fetch(self, sql, *values):
                started.set()
                try:
                    await asyncio.Event().wait()
                finally:
                    stopped.set()

        class Acquisition:
            async def __aenter__(self):
                return Connection()

            async def __aexit__(self, *args):
                return None

        class Pool:
            def acquire(self):
                return Acquisition()

        async def fail_connect(*args, **kwargs):
            raise OSError("control connection unavailable")

        monkeypatch.setattr(asyncpg, "connect", fail_connect)
        observation = CancellationObservation()
        token = warehouse_cancellation.set(observation)
        try:
            adapter = PostgresAdapter("postgresql://test", Pool())
            task = asyncio.create_task(adapter.execute_cancellable("SELECT 1", {}))
            await started.wait()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(task, 2)
            assert stopped.is_set()
            assert not observation.warehouse_interrupted
            assert "control connection failed (OSError)" in caplog.text
        finally:
            warehouse_cancellation.reset(token)

    asyncio.run(run())


def test_lru_cache_expires_and_evicts_oldest_entry() -> None:
    async def run() -> None:
        cache: InMemoryLRUCache[int] = InMemoryLRUCache(max_entries=1)
        await cache.set("a", 1, ttl_seconds=1)
        await cache.set("b", 2, ttl_seconds=1)
        assert await cache.get("a") is None
        assert await cache.get("b") == 2
        with pytest.raises(ValueError, match="ttl_seconds"):
            await cache.set("expired", 3, ttl_seconds=0)

    asyncio.run(run())


def test_cache_key_separates_effective_security_context(semantic_loader) -> None:
    model = semantic_loader.get_model("orders")
    del model
    intent = QueryIntent(model="orders", metrics=["revenue"])
    context = SecurityContext(subject="analyst", tenant_id="acme_corp")
    other_tenant = SecurityContext(subject="analyst", tenant_id="globex_inc")
    common = {
        "dialect": "duckdb",
        "semantic_version": "sha256:test",
        "intent": intent,
        "sql": "SELECT 1",
        "parameters": {},
        "freshness_generation": "g1",
    }
    assert build_cache_key(context=context, **common) != build_cache_key(
        context=other_tenant, **common
    )
    for different in (
        context.model_copy(update={"roles": frozenset({"regional_manager"})}),
        context.model_copy(update={"allowed_org_units": frozenset({"BRANCH_401"})}),
        context.model_copy(update={"scopes": frozenset({"pii:unmask"})}),
    ):
        assert build_cache_key(context=context, **common) != build_cache_key(
            context=different, **common
        )
    changed = {**common, "intent": intent.model_copy(update={"as_of_date": date(2025, 1, 1)})}
    assert build_cache_key(context=context, **common) != build_cache_key(context=context, **changed)


def test_postgres_adapter_renders_parameterized_duckdb_sql() -> None:
    sql, values = PostgresAdapter._prepare(
        "SELECT DATEDIFF('month', origin_month, snapshot_month) AS age "
        "FROM cohort WHERE tenant_id = $ctx_tenant AND origin_month IN ($p0, $p1)",
        {"ctx_tenant": "acme", "p0": "2025-01-01", "p1": "2025-02-01"},
    )
    assert "EXTRACT" in sql
    assert "tenant_id = $1" in sql
    assert "origin_month IN ($2, $3)" in sql
    assert values == ["acme", "2025-01-01", "2025-02-01"]


def test_sources_without_watermark_report_unknown_freshness(
    semantic_loader, seeded_database
) -> None:
    files = dict(semantic_loader.source_files)
    files["project.yaml"] = b"data_sources:\n  primary_warehouse:\n    adapter: duckdb\n"
    semantic = type(semantic_loader).from_files(files)

    async def run() -> None:
        adapter = DuckDBAdapter(seeded_database, read_only=True)
        executor = QueryExecutor(semantic, adapter, _AuditEngine())
        context = SecurityContext(subject="analyst", tenant_id="acme_corp")
        intent = QueryIntent(
            model="cohort_performance",
            metrics=["active_volume"],
            dimensions=[{"name": "origin_month"}],
        )
        first = await executor.execute(intent, context)
        second = await executor.execute(intent, context)
        assert first.provenance.freshness_status == "unknown"
        assert first.provenance.data_freshness_at is None
        assert not first.provenance.served_via_rollup
        assert first.state_classification == "data_present"
        assert second.provenance.cache_status == "hit_fresh"
        adapter.close()

    asyncio.run(run())
