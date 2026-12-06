"""Run a query on behalf of an API endpoint and translate failures into HTTP errors."""

import uuid

import asyncpg
import duckdb
from fastapi import HTTPException
from sqlalchemy.exc import SQLAlchemyError

from app.core.contracts import QueryIntent, QueryResult, SecurityContext
from app.core.errors import (
    ModelValidationError,
    PolicyViolation,
    SemanticBundleUnavailable,
    UnknownSemanticFieldError,
)
from app.router.executor import FreshnessUnavailableError, QueryExecutor


async def run_interactive(
    executor: QueryExecutor,
    intent: QueryIntent,
    context: SecurityContext,
    source_surface: str,
) -> QueryResult:
    intent = intent.model_copy(
        update={
            "client_request_id": str(uuid.uuid4()),
            "execution_options": intent.execution_options.model_copy(
                update={"allow_stale_cache": False, "priority": "interactive"}
            ),
            "source_surface": source_surface,
        }
    )
    try:
        return await executor.execute(intent, context)
    except PolicyViolation as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (ModelValidationError, UnknownSemanticFieldError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail="The query took too long") from exc
    except (FreshnessUnavailableError, SemanticBundleUnavailable) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except SQLAlchemyError as exc:
        raise HTTPException(status_code=503, detail="The metadata database is unavailable") from exc
    except (duckdb.Error, asyncpg.PostgresError, OSError) as exc:
        raise HTTPException(status_code=503, detail="The warehouse query failed") from exc
