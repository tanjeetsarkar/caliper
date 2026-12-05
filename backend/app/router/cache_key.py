import hashlib
import json
from datetime import date, datetime
from typing import Any

from app.core.contracts import QueryIntent, SecurityContext


def build_cache_key(
    *,
    dialect: str,
    semantic_version: str,
    intent: QueryIntent,
    context: SecurityContext,
    sql: str,
    parameters: dict[str, Any],
    freshness_generation: str,
) -> str:
    payload = {
        "dialect": dialect,
        "semantic_version": semantic_version,
        "tenant_id": context.tenant_id,
        "subject": context.subject,
        "roles": sorted(context.roles),
        "allowed_org_units": sorted(context.allowed_org_units),
        "scopes": sorted(context.scopes),
        "pii_unmasked": context.can_unmask_pii,
        "as_of_date": intent.as_of_date,
        "compiled_sql": sql,
        "parameters": parameters,
        "freshness_generation": freshness_generation,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=_json_value)
    return "qres:" + hashlib.sha256(encoded.encode()).hexdigest()


def sql_fingerprint(sql: str) -> str:
    return "sha256:" + hashlib.sha256(sql.encode()).hexdigest()


def _json_value(value: object) -> str:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    raise TypeError(f"unsupported cache-key value: {type(value).__name__}")
