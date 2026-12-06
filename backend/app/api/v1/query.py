import asyncio
import re
import time
import uuid

import asyncpg
import duckdb
from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.api.dependencies import require_scope, security_context_dependency
from app.core.cancellation import CancellationObservation
from app.core.contracts import QueryIntent, QueryJob, QueryResult, SecurityContext
from app.core.errors import (
    ModelValidationError,
    PolicyViolation,
    SemanticBundleUnavailable,
    UnknownSemanticFieldError,
)
from app.router.executor import FreshnessUnavailableError, QueryExecutor
from app.router.job_queue import PostgresJobQueue

router = APIRouter(prefix="/api/v1/query", tags=["query"])
_TRACE_ID = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


@router.post(
    "/execute",
    response_model=QueryResult | QueryJob,
    responses={202: {"model": QueryJob, "description": "Background query accepted"}},
)
async def execute_query(
    intent: QueryIntent,
    request: Request,
    response: Response,
    context: SecurityContext = security_context_dependency,
) -> QueryResult | QueryJob:
    started = time.perf_counter()
    require_scope(context, "query:execute")
    request_id = intent.client_request_id or str(uuid.uuid4())
    intent = intent.model_copy(update={"client_request_id": request_id})
    supplied_trace = request.headers.get("x-trace-id")
    if supplied_trace is not None and not _TRACE_ID.fullmatch(supplied_trace):
        raise HTTPException(status_code=400, detail="Invalid X-Trace-ID")
    trace_id = supplied_trace or str(uuid.uuid4())
    response.headers["X-Trace-ID"] = trace_id
    executor: QueryExecutor = request.app.state.query_executor
    if intent.execution_options.priority == "background":
        queue: PostgresJobQueue = request.app.state.job_queue
        try:
            semantic = await executor.semantic_for_tenant(context.tenant_id)
            job_id = await queue.enqueue(
                intent, context, trace_id, semantic_version=semantic.semantic_version
            )
        except SemanticBundleUnavailable as exc:
            raise HTTPException(
                status_code=503,
                detail={"message": "Tenant semantic bundle unavailable", "trace_id": trace_id},
            ) from exc
        except IntegrityError as exc:
            raise HTTPException(
                status_code=409,
                detail={
                    "message": "Background job conflicts with existing metadata",
                    "trace_id": trace_id,
                },
            ) from exc
        except SQLAlchemyError as exc:
            raise HTTPException(
                status_code=503,
                detail={"message": "Background job queue is unavailable", "trace_id": trace_id},
            ) from exc
        except ValueError as exc:
            raise HTTPException(
                status_code=403, detail={"message": str(exc), "trace_id": trace_id}
            ) from exc
        response.status_code = 202
        return QueryJob(
            job_id=job_id,
            request_id=request_id,
            status="queued",
        )
    cancellation = CancellationObservation()
    query_task: asyncio.Task[QueryResult] = asyncio.create_task(
        executor.execute(intent, context, trace_id, cancellation=cancellation)
    )
    stop_disconnect = asyncio.Event()
    disconnect_task = asyncio.create_task(_wait_for_disconnect(request, stop_disconnect))
    try:
        done, _ = await asyncio.wait(
            (query_task, disconnect_task), return_when=asyncio.FIRST_COMPLETED
        )
        if query_task not in done and disconnect_task in done and disconnect_task.result():
            query_task.cancel()
            await asyncio.gather(query_task, return_exceptions=True)
            await _record_failure(
                request,
                intent,
                context,
                trace_id,
                "cancelled",
                "Client disconnected",
                started,
                warehouse_interrupted=cancellation.warehouse_interrupted,
            )
            raise HTTPException(status_code=499, detail="Client disconnected")
    finally:
        # Starlette's disconnect check can consume task cancellation.
        stop_disconnect.set()
        if not query_task.done():
            query_task.cancel()
            await asyncio.gather(query_task, return_exceptions=True)
        await disconnect_task
    try:
        result = await query_task
    except TimeoutError as exc:
        await _record_failure(
            request, intent, context, trace_id, "timeout", "Query timed out", started
        )
        raise HTTPException(
            status_code=504,
            detail={"message": "Query timed out", "trace_id": trace_id},
        ) from exc
    except (FreshnessUnavailableError, SemanticBundleUnavailable) as exc:
        await _record_failure(request, intent, context, trace_id, "failed", str(exc), started)
        raise HTTPException(
            status_code=503, detail={"message": str(exc), "trace_id": trace_id}
        ) from exc
    except PolicyViolation as exc:
        await _record_failure(request, intent, context, trace_id, "failed", str(exc), started)
        raise HTTPException(
            status_code=403, detail={"message": str(exc), "trace_id": trace_id}
        ) from exc
    except (ModelValidationError, UnknownSemanticFieldError, ValueError) as exc:
        await _record_failure(request, intent, context, trace_id, "failed", str(exc), started)
        raise HTTPException(
            status_code=422, detail={"message": str(exc), "trace_id": trace_id}
        ) from exc
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503,
            detail={"message": "Query audit persistence failed", "trace_id": trace_id},
        ) from exc
    except (duckdb.Error, asyncpg.PostgresError) as exc:
        await _record_failure(request, intent, context, trace_id, "failed", str(exc), started)
        raise HTTPException(
            status_code=503,
            detail={"message": "Warehouse query failed", "trace_id": trace_id},
        ) from exc
    return result


async def _record_failure(
    request: Request,
    intent: QueryIntent,
    context: SecurityContext,
    trace_id: str,
    status: str,
    message: str,
    started: float,
    *,
    warehouse_interrupted: bool = False,
) -> None:
    executor: QueryExecutor = request.app.state.query_executor
    try:
        await executor.record_failure(
            intent, context, trace_id, status, message, (time.perf_counter() - started) * 1000
        )
    except SQLAlchemyError as exc:
        raise HTTPException(
            status_code=503,
            detail={"message": "Query audit persistence failed", "trace_id": trace_id},
        ) from exc
    if status == "cancelled":
        try:
            async with request.app.state.metadata_engine.begin() as connection:
                await connection.execute(
                    text(
                        """
                        INSERT INTO product_events
                            (id, tenant_id, subject_id, event_type, model_name, source_surface,
                             attributes)
                        VALUES
                            (:aborted_id, :tenant, :subject, 'client_aborted', :model, :surface,
                             jsonb_build_object('measurement', 'warehouse_interrupt_v2',
                                                'trace_id', CAST(:trace_id AS TEXT)))
                        """
                    ),
                    {
                        "aborted_id": uuid.uuid4(),
                        "tenant": context.tenant_id,
                        "subject": context.subject,
                        "model": intent.model,
                        "surface": intent.source_surface,
                        "trace_id": trace_id,
                    },
                )
                if warehouse_interrupted:
                    await connection.execute(
                        text(
                            """
                            INSERT INTO product_events
                                (id, tenant_id, subject_id, event_type, model_name, source_surface,
                                 attributes)
                            VALUES
                                (:id, :tenant, :subject, 'warehouse_cancelled', :model, :surface,
                                 jsonb_build_object('measurement', 'warehouse_interrupt_v2',
                                                    'trace_id', CAST(:trace_id AS TEXT)))
                            """
                        ),
                        {
                            "id": uuid.uuid4(),
                            "tenant": context.tenant_id,
                            "subject": context.subject,
                            "model": intent.model,
                            "surface": intent.source_surface,
                            "trace_id": trace_id,
                        },
                    )
        except SQLAlchemyError as exc:
            raise HTTPException(
                status_code=503,
                detail={
                    "message": "Cancellation telemetry persistence failed",
                    "trace_id": trace_id,
                },
            ) from exc


@router.get("/jobs/{job_id}", response_model=QueryJob)
async def get_query_job(
    job_id: uuid.UUID,
    request: Request,
    context: SecurityContext = security_context_dependency,
) -> QueryJob:
    require_scope(context, "query:execute")
    queue: PostgresJobQueue = request.app.state.job_queue
    row = await queue.get_job(job_id, context)
    if row is None:
        raise HTTPException(status_code=404, detail="Query job not found")
    result = QueryResult.model_validate(row["result"]) if row.get("result") else None
    return QueryJob(
        job_id=str(row["id"]),
        request_id=row["request_id"],
        status=row["status"],
        result=result,
        error_message=row.get("error_message"),
        created_at=row.get("created_at"),
        completed_at=row.get("completed_at"),
    )


async def _wait_for_disconnect(request: Request, stop: asyncio.Event) -> bool:
    while not stop.is_set():
        if await request.is_disconnected():
            return True
        try:
            await asyncio.wait_for(stop.wait(), timeout=0.1)
        except TimeoutError:
            continue
    return False
