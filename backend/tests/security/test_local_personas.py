import jwt
import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.mark.parametrize(
    ("persona", "tenant", "expected_scope"),
    [
        ("acme_analyst", "acme_corp", "query:execute"),
        ("globex_analyst", "globex_inc", "query:execute"),
        ("acme_compliance", "acme_corp", "pii:unmask"),
    ],
)
def test_local_personas_issue_scoped_server_signed_tokens(persona, tenant, expected_scope) -> None:
    client = TestClient(app)
    response = client.post(
        "/api/v1/auth/local-token",
        json={"persona": persona, "tenant_id": "untrusted_override"},
    )
    assert response.status_code == 200
    claims = jwt.decode(
        response.json()["access_token"],
        app.state.settings.jwt_secret.get_secret_value(),
        algorithms=[app.state.settings.jwt_algorithm],
    )
    assert claims["tenant_id"] == tenant
    assert expected_scope in claims["scopes"]
    assert claims["sub"].startswith("local_")


def test_local_persona_endpoint_is_disabled_outside_local(monkeypatch) -> None:
    monkeypatch.setattr(app.state.settings, "environment", "production")
    client = TestClient(app)
    response = client.post(
        "/api/v1/auth/local-token",
        json={"persona": "acme_analyst"},
    )
    assert response.status_code == 404


@pytest.mark.parametrize(
    ("persona", "can_write", "can_run_canary"),
    [("acme_executive", True, False), ("acme_compliance", False, True)],
)
def test_session_capabilities_reflect_verified_token_scopes(
    persona, can_write, can_run_canary
) -> None:
    client = TestClient(app)
    token = client.post("/api/v1/auth/local-token", json={"persona": persona}).json()[
        "access_token"
    ]
    response = client.get("/api/v1/auth/capabilities", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert response.json() == {
        "can_create_dashboard": can_write,
        "can_add_annotation": can_write,
        "can_run_security_canary": can_run_canary,
    }
