"""Download query results as CSV."""

import csv
import io
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.api.dependencies import require_scope, security_context_dependency
from app.api.v1._run import run_interactive
from app.core.contracts import QueryIntent, QueryJob, SecurityContext
from app.router.job_queue import PostgresJobQueue

router = APIRouter(prefix="/api/v1", tags=["exports"])
MAX_INTERACTIVE_ROWS = 5000


def csv_cell(value: Any) -> str:
    """Neutralise values a spreadsheet would otherwise run as a formula."""
    if value is None:
        return ""
    text_value = str(value)
    if isinstance(value, str) and (
        text_value.lstrip().startswith(("=", "+", "-", "@"))
        or text_value.lstrip(" ").startswith(("\t", "\r", "\n"))
    ):
        return "'" + text_value
    return text_value


@router.post("/exports/csv", response_model=None, responses={202: {"model": QueryJob}})
async def export_csv(
    intent: QueryIntent,
    request: Request,
    response: Response,
    context: SecurityContext = security_context_dependency,
) -> Response | QueryJob:
    require_scope(context, "exports:csv")
    require_scope(context, "query:execute")
    background = intent.execution_options.priority == "background"
    if intent.limit > MAX_INTERACTIVE_ROWS and not background:
        raise HTTPException(
            status_code=422,
            detail=f"Exports above {MAX_INTERACTIVE_ROWS} rows run in the background",
        )
    export_intent = intent.model_copy(
        update={
            "source_surface": "csv_export",
            "execution_options": intent.execution_options.model_copy(
                update={"allow_stale_cache": False}
            ),
        }
    )
    if background:
        request_id = intent.client_request_id or str(uuid.uuid4())
        export_intent = export_intent.model_copy(update={"client_request_id": request_id})
        queue: PostgresJobQueue = request.app.state.job_queue
        try:
            semantic = await request.app.state.query_executor.semantic()
            job_id = await queue.enqueue(
                export_intent, context, semantic_version=semantic.semantic_version
            )
        except ValueError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except IntegrityError as exc:
            raise HTTPException(status_code=409, detail="Export request ID already exists") from exc
        except SQLAlchemyError as exc:
            raise HTTPException(status_code=503, detail="Export job queue is unavailable") from exc
        response.status_code = 202
        return QueryJob(job_id=job_id, request_id=request_id, status="queued")
    result = await run_interactive(
        request.app.state.query_executor, export_intent, context, "csv_export"
    )
    if result.data.truncated:
        raise HTTPException(
            status_code=422,
            detail="The result hit the row limit; raise the limit or add filters before exporting",
        )
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\r\n")
    schema = result.data.schema_
    writer.writerow([csv_cell(column.label or column.name) for column in schema])
    for index in range(result.data.row_count):
        writer.writerow([csv_cell(result.data.columns[column.name][index]) for column in schema])
    return Response(
        output.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{intent.model}.csv"'},
    )
