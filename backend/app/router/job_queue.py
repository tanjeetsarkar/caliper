import asyncio
import json
import logging
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from app.core.contracts import QueryIntent, SecurityContext
from app.router.executor import QueryExecutor

logger = logging.getLogger(__name__)


class PostgresJobQueue:
    def __init__(self, engine: AsyncEngine, semantic_version: str | None = None) -> None:
        self._engine = engine
        self._semantic_version = semantic_version

    async def enqueue(
        self,
        intent: QueryIntent,
        context: SecurityContext,
        trace_id: str | None = None,
        *,
        semantic_version: str | None = None,
    ) -> str:
        job_id = uuid.uuid4()
        request_id = intent.client_request_id or str(uuid.uuid4())
        intent = intent.model_copy(update={"client_request_id": request_id})
        now = datetime.now(UTC)
        if (
            context.expires_at is None
            or context.expires_at.tzinfo is None
            or context.expires_at <= now
        ):
            raise ValueError("background job requires unexpired authorization")
        version = semantic_version or self._semantic_version
        if not version:
            raise ValueError("background job requires a tenant semantic version")
        payload = json.dumps(
            {
                "intent": intent.model_dump(mode="json"),
                "security_context": context.model_dump(mode="json"),
                "semantic_version": version,
                "trace_id": trace_id or request_id,
            }
        )
        async with self._engine.begin() as connection:
            await connection.execute(
                text(
                    """
                    INSERT INTO async_jobs
                    (id, tenant_id, subject_id, request_id, priority, status, payload, expires_at)
                    VALUES (:id, :tenant_id, :subject_id, :request_id, '10', 'queued',
                            CAST(:payload AS JSONB), :expires_at)
                    """
                ),
                {
                    "id": job_id,
                    "tenant_id": context.tenant_id,
                    "subject_id": context.subject,
                    "request_id": request_id,
                    "payload": payload,
                    "expires_at": min(now + timedelta(minutes=15), context.expires_at),
                },
            )
        return str(job_id)

    async def claim(self) -> dict[str, Any] | None:
        async with self._engine.begin() as connection:
            await self._expire_queued(connection)
            result = await connection.execute(
                text(
                    """
                    SELECT id, tenant_id, subject_id, request_id, payload, expires_at, attempts
                    FROM async_jobs
                    WHERE status = 'queued' AND expires_at > NOW()
                    ORDER BY priority, created_at
                    FOR UPDATE SKIP LOCKED
                    LIMIT 1
                    """
                )
            )
            row = result.mappings().first()
            if row is None:
                return None
            await connection.execute(
                text(
                    """
                    UPDATE async_jobs SET status = 'running', started_at = NOW(),
                        attempts = attempts + 1, claimed_at = NOW()
                    WHERE id = :id
                    """
                ),
                {"id": row["id"]},
            )
            job = dict(row)
            job["attempts"] += 1
            return job

    async def recover(self) -> None:
        async with self._engine.begin() as connection:
            await connection.execute(
                text(
                    """
                    UPDATE async_jobs
                    SET status = 'queued', error_message = NULL, started_at = NULL,
                        claimed_at = NULL, completed_at = NULL
                    WHERE status = 'running'
                      AND (claimed_at IS NULL OR claimed_at <= NOW() - INTERVAL '3 minutes')
                    """
                )
            )
            await self._expire_queued(connection)

    async def complete(
        self,
        job_id: uuid.UUID,
        attempt: int,
        result: dict[str, Any],
        *,
        export: tuple[SecurityContext, QueryIntent] | None = None,
    ) -> None:
        await self._set_terminal(job_id, attempt, "completed", result=result, export=export)

    async def fail(self, job_id: uuid.UUID, attempt: int, message: str) -> None:
        await self._set_terminal(job_id, attempt, "failed", error_message=message[:2000])

    async def requeue(self, job_id: uuid.UUID, attempt: int) -> None:
        async with self._engine.begin() as connection:
            await connection.execute(
                text(
                    """
                    UPDATE async_jobs
                    SET status = 'queued', error_message = NULL, claimed_at = NULL,
                        started_at = NULL, completed_at = NULL
                    WHERE id = :id AND status = 'running' AND attempts = :attempt
                    """
                ),
                {"id": job_id, "attempt": attempt},
            )
            await self._expire_queued(connection)

    @staticmethod
    async def _expire_queued(connection: AsyncConnection) -> None:
        await connection.execute(
            text(
                """
                WITH expired AS (
                    UPDATE async_jobs
                    SET status = 'failed',
                        error_message = 'Background job expired before execution.',
                        completed_at = NOW()
                    WHERE status = 'queued' AND expires_at <= NOW()
                    RETURNING tenant_id, subject_id, request_id, payload, created_at, error_message
                )
                INSERT INTO query_audit_logs
                    (id, trace_id, tenant_id, subject_id, source_surface, model_name,
                     semantic_version, as_of_date, request_id, cache_status, served_via_rollup,
                     status, compile_ms, warehouse_ms, total_ms, rows_returned, details)
                SELECT gen_random_uuid(), COALESCE(payload ->> 'trace_id', request_id),
                    tenant_id, subject_id,
                    COALESCE(payload -> 'intent' ->> 'source_surface', 'api'),
                    COALESCE(payload -> 'intent' ->> 'model', 'unknown'),
                    COALESCE(payload ->> 'semantic_version', 'unknown'),
                    CAST(payload -> 'intent' ->> 'as_of_date' AS DATE),
                    request_id, 'miss', FALSE, 'timeout', 0, 0,
                    CAST(LEAST(2147483647, GREATEST(0,
                        EXTRACT(EPOCH FROM (NOW() - created_at)) * 1000)) AS INTEGER),
                    0, jsonb_build_object('error', error_message)
                FROM expired
                """
            )
        )

    async def _set_terminal(
        self,
        job_id: uuid.UUID,
        attempt: int,
        status: str,
        result: dict[str, Any] | None = None,
        error_message: str | None = None,
        export: tuple[SecurityContext, QueryIntent] | None = None,
    ) -> None:
        async with self._engine.begin() as connection:
            updated = await connection.execute(
                text(
                    """
                    UPDATE async_jobs
                    SET status = :status, result = CAST(:result AS JSONB),
                        error_message = :error_message, completed_at = NOW()
                    WHERE id = :id AND status = 'running' AND attempts = :attempt
                    """
                ),
                {
                    "id": job_id,
                    "attempt": attempt,
                    "status": status,
                    "result": json.dumps(result) if result is not None else None,
                    "error_message": error_message,
                },
            )
            if updated.rowcount and export is not None:
                context, intent = export
                await connection.execute(
                    text(
                        """
                        INSERT INTO product_events
                            (id, tenant_id, subject_id, event_type, model_name, source_surface,
                             attributes)
                        VALUES (:id, :tenant, :subject, 'csv_export', :model, 'csv_export',
                                CAST(:attributes AS JSONB))
                        """
                    ),
                    {
                        "id": uuid.uuid4(),
                        "tenant": context.tenant_id,
                        "subject": context.subject,
                        "model": intent.model,
                        "attributes": json.dumps(
                            {
                                "rows": (result or {}).get("data", {}).get("row_count", 0),
                                "request_id": intent.client_request_id,
                            }
                        ),
                    },
                )

    async def get_job(self, job_id: uuid.UUID, context: SecurityContext) -> dict[str, Any] | None:
        async with self._engine.connect() as connection:
            result = await connection.execute(
                text(
                    """
                    SELECT id, request_id, status, result, error_message, created_at,
                           completed_at, expires_at, payload
                    FROM async_jobs
                    WHERE id = :id AND tenant_id = :tenant_id AND subject_id = :subject_id
                    """
                ),
                {
                    "id": job_id,
                    "tenant_id": context.tenant_id,
                    "subject_id": context.subject,
                },
            )
            row = result.mappings().first()
        if row is None:
            return None
        now = datetime.now(UTC)
        if (
            row["expires_at"] is None
            or row["expires_at"] <= now
            or context.expires_at is None
            or context.expires_at.tzinfo is None
            or context.expires_at <= now
        ):
            return None
        job = dict(row)
        payload = job.pop("payload")
        try:
            if isinstance(payload, str):
                payload = json.loads(payload)
            original_context = SecurityContext.model_validate(payload["security_context"])
        except (KeyError, TypeError, ValueError):
            logger.warning("Background job %s has an invalid security context", job_id)
            return None
        if (
            original_context.expires_at is None
            or original_context.expires_at.tzinfo is None
            or original_context.expires_at <= now
            or original_context.model_dump(exclude={"expires_at"})
            != context.model_dump(exclude={"expires_at"})
        ):
            return None
        return job


async def run_worker(queue: PostgresJobQueue, executor: QueryExecutor) -> None:
    next_recovery = asyncio.get_running_loop().time() + 30
    while True:
        if asyncio.get_running_loop().time() >= next_recovery:
            await queue.recover()
            next_recovery = asyncio.get_running_loop().time() + 30
        job = await queue.claim()
        if job is None:
            await asyncio.sleep(0.25)
            continue
        job_id = job["id"]
        attempt = job["attempts"]
        intent = None
        context = None
        trace_id = job["request_id"]
        started = time.perf_counter()
        try:
            payload = job["payload"]
            if isinstance(payload, str):
                payload = json.loads(payload)
            if isinstance(payload.get("trace_id"), str):
                trace_id = payload["trace_id"]
            intent = QueryIntent.model_validate(payload["intent"])
            context = SecurityContext.model_validate(payload["security_context"])
            semantic_version = payload.get("semantic_version")
            if not isinstance(semantic_version, str) or not semantic_version:
                raise ValueError("background job semantic version is missing")
            if (
                context.subject != job["subject_id"]
                or context.tenant_id != job["tenant_id"]
                or "query:execute" not in context.scopes
                or context.expires_at is None
                or context.expires_at.tzinfo is None
                or context.expires_at <= datetime.now(UTC)
                or job["expires_at"] <= datetime.now(UTC)
            ):
                raise ValueError("background job authorization is invalid or expired")
            remaining = (job["expires_at"] - datetime.now(UTC)).total_seconds()
            result = await asyncio.wait_for(
                executor.execute(
                    intent, context, trace_id, expected_semantic_version=semantic_version
                ),
                timeout=max(remaining, 0),
            )
        except asyncio.CancelledError:
            await queue.requeue(job_id, attempt)
            raise
        except Exception as exc:
            logger.exception("Background query job %s failed", job_id)
            if intent is not None and context is not None:
                status = "timeout" if isinstance(exc, TimeoutError) else "failed"
                await executor.record_failure(
                    intent,
                    context,
                    trace_id,
                    status,
                    str(exc) or "Background query timed out.",
                    (time.perf_counter() - started) * 1000,
                )
            await queue.fail(job_id, attempt, str(exc) or "Background query timed out.")
        else:
            await queue.complete(
                job_id,
                attempt,
                result.model_dump(mode="json", by_alias=True),
                export=(
                    (context, intent)
                    if context is not None
                    and intent is not None
                    and intent.source_surface == "csv_export"
                    else None
                ),
            )
