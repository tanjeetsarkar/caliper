import json

from fastapi import APIRouter, Query, Request

from app.api.dependencies import require_scope, security_context_dependency
from app.core.contracts import SecurityContext
from app.semantic.loader import SemanticLoader

router = APIRouter(prefix="/api/v1/catalog", tags=["catalog"])


@router.get("")
async def get_catalog(
    request: Request,
    search: str = Query(default="", max_length=128),
    context: SecurityContext = security_context_dependency,
) -> dict[str, object]:
    require_scope(context, "catalog:read")
    semantic = await request.app.state.query_executor.semantic_for_tenant(context.tenant_id)
    return catalog_payload(semantic, context, search)


def catalog_payload(
    semantic: SemanticLoader, context: SecurityContext, search: str
) -> dict[str, object]:
    needle = search.casefold().strip()
    models: list[dict[str, object]] = []
    for model in semantic.models.values():
        config = model["model"]
        masked = set(model["security"].get("masked_columns", []))
        dimensions = [
            {"name": dimension["name"], "type": dimension.get("type", "string")}
            for dimension in model.get("dimensions", [])
            if context.can_unmask_pii
            or not any(column in dimension.get("sql", "") for column in masked)
        ]
        metrics = [
            {
                "name": metric["name"],
                "label": metric.get("label", metric["name"]),
                "type": metric.get("type", ""),
                "direction": metric.get("direction"),
                "terminology": metric.get("terminology", {}),
            }
            for metric in model.get("metrics", [])
        ]
        entry = {
            "name": config["name"],
            "label": config.get("label", config["name"]),
            "description": config.get("description", ""),
            "owner": config["owner"],
            "certification_tier": config.get("tier", "sandbox"),
            "dimensions": dimensions,
            "metrics": metrics,
        }
        if not needle or needle in json.dumps(entry, sort_keys=True).casefold():
            models.append(entry)

    terms = [
        term
        for term in semantic.glossary["terms"]
        if not needle or needle in json.dumps(term, sort_keys=True).casefold()
    ]
    return {"semantic_version": semantic.semantic_version, "models": models, "glossary": terms}
