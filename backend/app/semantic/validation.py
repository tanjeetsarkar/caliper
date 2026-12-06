"""Check that a semantic bundle can be served before it goes live.

Loading already validates the YAML structure. This step additionally compiles
every metric (alone and with each dimension) under a synthetic security context,
so broken SQL expressions, unknown fields or missing tenant filters are caught
before anybody can query them.
"""

from app.core.contracts import QueryIntent, SecurityContext
from app.core.errors import (
    CaliperError,
    ModelValidationError,
)
from app.semantic.compiler import SemanticCompiler
from app.semantic.loader import SemanticLoader

_CONTEXT = SecurityContext(subject="caliper-validation", tenant_id="__caliper_validation")


def validate_bundle(semantic: SemanticLoader) -> list[str]:
    """Return human-readable problems; an empty list means the bundle is servable."""
    compiler = SemanticCompiler()
    problems: list[str] = []
    for name, model in semantic.models.items():
        metrics = [metric["name"] for metric in model["metrics"]]
        if not metrics:
            problems.append(f"{name}: defines no metrics")
            continue
        dimensions = [dimension["name"] for dimension in model["dimensions"]]
        simple = [m["name"] for m in model["metrics"] if m.get("type") != "locked_ratio"]
        cohorts = model["model"].get("cohorts")
        origin = cohorts.get("origin_dimension") if isinstance(cohorts, dict) else None
        for metric in model["metrics"]:
            shape = [origin, "__cohort_age__"] if metric.get("type") == "locked_ratio" else []
            problem = _try_compile(
                compiler, model, name, [metric["name"]], [item for item in shape if item]
            )
            if problem:
                problems.append(problem)
        for dimension in dimensions if simple else []:
            problem = _try_compile(compiler, model, name, simple[:1], [dimension])
            if problem:
                problems.append(problem)
        security = model["model"].get("security") or {}
        if security.get("require_tenant_isolation"):
            compiled = compiler.compile(
                model, QueryIntent(model=name, metrics=metrics[:1]), _CONTEXT
            )
            if compiled.parameters.get("ctx_tenant_id") != _CONTEXT.tenant_id:
                problems.append(
                    f"{name}: tenant isolation is required but no tenant filter applies"
                )
    return problems


def _try_compile(
    compiler: SemanticCompiler,
    model: dict[str, object],
    name: str,
    metrics: list[str],
    dimensions: list[str],
) -> str | None:
    try:
        intent = QueryIntent(
            model=name, metrics=metrics, dimensions=[{"name": item} for item in dimensions]
        )
        compiler.compile(model, intent, _CONTEXT)
    except (CaliperError, ValueError) as exc:
        target = f"{metrics[0]} by {', '.join(dimensions)}" if dimensions else metrics[0]
        return f"{name}: {target} cannot be compiled: {exc}"
    return None


def load_and_validate(files: dict[str, bytes], version: str | None = None) -> SemanticLoader:
    semantic = SemanticLoader.from_files(files, version)
    problems = validate_bundle(semantic)
    if problems:
        raise ModelValidationError("; ".join(problems[:10]))
    return semantic
