from datetime import UTC, datetime, timedelta

import jwt
import pytest
from pydantic import ValidationError

from app.core.contracts import QueryIntent, SecurityContext
from app.core.errors import PolicyViolation
from app.gateway.auth import ClaimMapping, JWTAuthProvider
from app.semantic.compiler import SemanticCompiler

SECRET = "local-canary-signing-secret-that-is-long-enough"


def _token(**overrides: object) -> str:
    claims: dict[str, object] = {
        "sub": "usr_test",
        "tenant_id": "acme_corp",
        "roles": ["regional_manager"],
        "rls_attributes": {"allowed_org_units": ["BRANCH_401"]},
        "scopes": ["query:execute"],
        "iat": datetime.now(UTC),
        "exp": datetime.now(UTC) + timedelta(minutes=5),
    }
    claims.update(overrides)
    return jwt.encode(claims, SECRET, algorithm="HS256")


def test_jwt_context_is_frozen_and_requires_security_claims() -> None:
    provider = JWTAuthProvider(SECRET)
    context = provider.authenticate(_token())
    assert context.tenant_id == "acme_corp"
    assert context.allowed_org_units == frozenset({"BRANCH_401"})
    assert context.expires_at is not None
    assert context.expires_at > datetime.now(UTC)
    with pytest.raises(PolicyViolation, match="tenant claim"):
        provider.authenticate(_token(tenant_id=""))
    with pytest.raises(PolicyViolation, match="invalid or expired"):
        provider.authenticate("invalid")
    with pytest.raises(PolicyViolation, match="invalid.*claims"):
        provider.authenticate(_token(sub="x" * 129))
    with pytest.raises(ValidationError):
        context.tenant_id = "globex_inc"


def test_app_roles_become_scopes_and_other_roles_stay_data_roles() -> None:
    provider = JWTAuthProvider(SECRET)
    viewer = provider.authenticate(_token(scopes=[]))
    assert viewer.app_role == "viewer"
    assert "dashboards:write" not in viewer.scopes
    assert viewer.roles == frozenset({"regional_manager"})

    steward = provider.authenticate(_token(roles=["analyst", "steward", "regional_manager"]))
    assert steward.app_role == "steward"
    assert {"versions:activate", "drafts:write"} <= steward.scopes
    assert "admin:read" not in steward.scopes
    assert steward.roles == frozenset({"regional_manager"})


def test_claim_mapping_supports_prefixed_roles_nested_claims_and_defaults() -> None:
    mapping = ClaimMapping(
        tenant_claim="org.id",
        default_tenant="fallback",
        roles_claim="groups",
        role_prefix="caliper-",
        default_role="analyst",
    )
    provider = JWTAuthProvider(SECRET, mapping=mapping)
    admin = provider.authenticate(_token(org={"id": "acme_corp"}, groups=["caliper-admin"]))
    assert (admin.tenant_id, admin.app_role) == ("acme_corp", "admin")
    default = provider.authenticate(_token(tenant_id=None, groups=["sales"]))
    assert (default.tenant_id, default.app_role) == ("fallback", "analyst")
    assert default.roles == frozenset({"sales"})


def test_local_tokens_are_rejected_when_disabled() -> None:
    provider = JWTAuthProvider(SECRET, allow_local_tokens=False)
    with pytest.raises(PolicyViolation, match="invalid or expired"):
        provider.authenticate(_token())


def test_tenant_isolation_and_filter_values_are_bound(semantic_loader, warehouse) -> None:
    model = semantic_loader.get_model("orders")
    intent = QueryIntent(
        model="orders",
        metrics=["revenue"],
        dimensions=[{"name": "region"}],
        filters=[{"dimension": "region", "operator": "eq", "values": ["north' OR 1=1 --"]}],
    )
    compiler = SemanticCompiler()
    acme = SecurityContext(subject="u1", tenant_id="acme_corp")
    globex = SecurityContext(subject="u2", tenant_id="globex_inc")
    compiled = compiler.compile(model, intent, acme)
    assert "north' OR 1=1 --" not in compiled.sql
    assert compiled.parameters["p0"] == "north' OR 1=1 --"
    assert "(orders.tenant_id = $ctx_tenant_id)" in compiled.sql
    assert warehouse.execute(compiled.sql, compiled.parameters) == []

    totals = []
    for context in (acme, globex):
        query = compiler.compile(
            model,
            QueryIntent(model="orders", metrics=["revenue"]),
            context,
        )
        totals.append(warehouse.execute(query.sql, query.parameters)[0]["revenue"])
    assert totals[0] != totals[1]


def test_masked_dimensions_are_redacted_and_cannot_be_filtered(semantic_loader, warehouse) -> None:
    model = semantic_loader.get_model("orders")
    intent = QueryIntent(
        model="orders",
        metrics=["order_count"],
        dimensions=[{"name": "customer_email"}],
        limit=3,
    )
    compiler = SemanticCompiler()
    masked = compiler.compile(model, intent, SecurityContext(subject="u1", tenant_id="acme_corp"))
    assert warehouse.execute(masked.sql, masked.parameters) == [
        {"customer_email": "***", "order_count": 500000}
    ]

    unmasked = compiler.compile(
        model,
        intent,
        SecurityContext(
            subject="u2",
            tenant_id="acme_corp",
            scopes=frozenset({"pii:unmask"}),
        ),
    )
    rows = warehouse.execute(unmasked.sql, unmasked.parameters)
    assert rows and rows[0]["customer_email"] != "***"

    filtered = QueryIntent(
        model="orders",
        metrics=["order_count"],
        filters=[
            {"dimension": "customer_email", "operator": "eq", "values": ["user@example.test"]}
        ],
    )
    with pytest.raises(PolicyViolation, match="filtering by masked dimension"):
        compiler.compile(model, filtered, SecurityContext(subject="u1", tenant_id="acme_corp"))
