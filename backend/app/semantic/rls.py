import re
from typing import Any

from sqlglot import exp
from sqlglot.errors import ParseError

from app.core.contracts import SecurityContext
from app.core.errors import ModelValidationError

_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def build_rls_predicates(
    model: dict[str, Any], context: SecurityContext
) -> tuple[list[exp.Expression], dict[str, Any]]:
    config = model.get("security")
    if not isinstance(config, dict):
        raise ModelValidationError("model security configuration is required")
    alias = model["model"]["name"]
    predicates: list[exp.Expression] = []
    parameters: dict[str, Any] = {}

    if config.get("require_tenant_isolation"):
        tenant_column = config.get("tenant_column")
        if not isinstance(tenant_column, str) or not _IDENTIFIER.fullmatch(tenant_column):
            raise ModelValidationError("tenant isolation requires a valid tenant_column")
        predicates.append(
            exp.Paren(
                this=exp.column(tenant_column, table=alias).eq(
                    exp.Placeholder(this="ctx_tenant_id")
                )
            )
        )
        parameters["ctx_tenant_id"] = context.tenant_id

    for policy in config.get("rls_policies", []):
        policy_roles = policy.get("applies_to_roles", [])
        if policy.get("name") == "org_hierarchy_scope" and (
            "*" in policy_roles or context.roles.intersection(policy_roles)
        ):
            if not context.allowed_org_units:
                predicates.append(exp.Paren(this=exp.false()))
                continue
            placeholders: list[exp.Expression] = []
            for index, unit in enumerate(sorted(context.allowed_org_units)):
                key = f"ctx_org_unit_{index}"
                parameters[key] = unit
                placeholders.append(exp.Placeholder(this=key))
            org_column = _policy_column(policy.get("sql_predicate"), alias, "org_unit_id")
            predicates.append(exp.Paren(this=exp.In(this=org_column, expressions=placeholders)))

    return predicates, parameters


def _policy_column(predicate: Any, alias: str, expected_column: str) -> exp.Column:
    if not isinstance(predicate, str):
        raise ModelValidationError("RLS policy requires a SQL predicate")
    try:
        parsed = exp.condition(predicate, dialect="duckdb")
    except (ParseError, ValueError, TypeError) as exc:
        raise ModelValidationError(f"invalid RLS policy predicate: {predicate}") from exc
    columns = list(parsed.find_all(exp.Column))
    if len(columns) != 1 or columns[0].name != expected_column:
        raise ModelValidationError(f"RLS policy must reference only {expected_column}")
    placeholders = list(parsed.find_all(exp.Placeholder))
    if len(placeholders) != 1 or placeholders[0].name != "ctx_allowed_org_units":
        raise ModelValidationError("org hierarchy policy must bind ctx_allowed_org_units")
    if isinstance(parsed, exp.In):
        valid_operator = True
    elif isinstance(parsed, exp.EQ):
        valid_operator = any(parsed.find_all(exp.Any))
    else:
        valid_operator = False
    if not valid_operator:
        raise ModelValidationError("org hierarchy policy must use IN or = ANY")
    return exp.column(expected_column, table=alias)


def masked_column_names(model: dict[str, Any], context: SecurityContext) -> list[str]:
    if context.can_unmask_pii:
        return []
    security = model.get("security", {})
    masked = security.get("masked_columns", [])
    if not isinstance(masked, list) or not all(isinstance(item, str) for item in masked):
        raise ModelValidationError("security.masked_columns must be a list of column names")
    return masked
