import jwt
import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.mark.parametrize(
    ("persona", "tenant", "role", "scope"),
    [
        ("viewer", "acme_corp", "viewer", "dashboards:read"),
        ("analyst", "acme_corp", "analyst", "drafts:write"),
        ("steward", "acme_corp", "steward", "versions:activate"),
        ("admin", "acme_corp", "admin", "admin:read"),
        ("globex_analyst", "globex_inc", "analyst", "charts:write"),
    ],
)
def test_local_personas_issue_role_based_server_signed_tokens(persona, tenant, role, scope) -> None:
    client = TestClient(app)
    response = client.post(
        "/api/v1/auth/local-token",
        json={"persona": persona, "tenant_id": "untrusted_override"},
    )
    assert response.status_code == 200
    token = response.json()["access_token"]
    claims = jwt.decode(
        token,
        app.state.settings.jwt_secret.get_secret_value(),
        algorithms=[app.state.settings.jwt_algorithm],
    )
    assert claims["tenant_id"] == tenant
    assert claims["sub"] == f"local_{persona}"
    capabilities = client.get(
        "/api/v1/auth/capabilities", headers={"Authorization": f"Bearer {token}"}
    ).json()
    assert capabilities["role"] == role
    assert capabilities["tenant_id"] == tenant
    assert scope in capabilities["scopes"]


def test_auth_config_lists_demo_personas_in_local_mode() -> None:
    body = TestClient(app).get("/api/v1/auth/config").json()
    assert body["mode"] == "local"
    assert [persona["id"] for persona in body["personas"]][:4] == [
        "viewer",
        "analyst",
        "steward",
        "admin",
    ]


def test_local_persona_endpoint_is_disabled_outside_local(monkeypatch) -> None:
    monkeypatch.setattr(app.state.settings, "environment", "production")
    response = TestClient(app).post("/api/v1/auth/local-token", json={"persona": "analyst"})
    assert response.status_code == 404


def test_missing_permission_explains_the_required_role() -> None:
    client = TestClient(app)
    token = client.post("/api/v1/auth/local-token", json={"persona": "viewer"}).json()[
        "access_token"
    ]
    response = client.post(
        "/api/v1/drafts",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "model": "orders",
            "name": "avg_revenue",
            "label": "Average revenue",
            "aggregation": "avg",
            "source_metric": "revenue",
            "stakeholder_summary": "Average order value.",
        },
    )
    assert response.status_code == 403
    detail = response.json()["detail"]
    assert detail["code"] == "forbidden"
    assert "analyst" in detail["message"]
