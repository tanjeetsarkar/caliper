from datetime import UTC, datetime, timedelta

import jwt
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.api.v1.dashboards import router
from app.gateway.auth import JWTAuthProvider

SECRET = "local-integration-signing-secret-that-is-long-enough"


def _authorization(subject: str, tenant: str) -> dict[str, str]:
    token = jwt.encode(
        {
            "sub": subject,
            "tenant_id": tenant,
            "roles": ["executive"],
            "rls_attributes": {"allowed_org_units": []},
            "scopes": ["dashboard:read", "dashboard:write", "annotation:write"],
            "iat": datetime.now(UTC),
            "exp": datetime.now(UTC) + timedelta(minutes=5),
        },
        SECRET,
        algorithm="HS256",
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.mark.asyncio
async def test_dashboard_and_annotations_are_scoped_persistent_and_expire(
    metadata_engine, authorization
) -> None:
    app = FastAPI()
    app.state.metadata_engine = metadata_engine
    app.state.auth = JWTAuthProvider(SECRET)
    app.include_router(router)
    owner = _authorization("owner", "acme_corp")
    colleague = _authorization("colleague", "acme_corp")
    other_tenant = _authorization("outsider", "globex_inc")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        created = await client.post(
            "/api/v1/dashboards",
            headers=owner,
            json={"title": "Saved view", "definition": {"filters": {"region": "north"}}},
        )
        assert created.status_code == 201
        dashboard = created.json()
        dashboard_id = dashboard["id"]
        owner_list = (await client.get("/api/v1/dashboards", headers=owner)).json()
        colleague_list = (await client.get("/api/v1/dashboards", headers=colleague)).json()
        read_only = authorization(subject="owner", scopes=["dashboard:read"])
        read_only_list = (await client.get("/api/v1/dashboards", headers=read_only)).json()
        assert owner_list[0]["can_edit"] is True
        assert colleague_list[0]["can_edit"] is False
        assert read_only_list[0]["can_edit"] is False
        updated = await client.put(
            f"/api/v1/dashboards/{dashboard_id}",
            headers=owner,
            json={"title": "Updated view", "definition": {"filters": {"region": "west"}}},
        )
        assert updated.status_code == 200
        assert updated.json()["definition"]["filters"]["region"] == "west"
        rejected = await client.put(
            f"/api/v1/dashboards/{dashboard_id}",
            headers=colleague,
            json={"title": "Not mine", "definition": {}},
        )
        assert rejected.status_code == 404
        assert (await client.get("/api/v1/dashboards", headers=other_tenant)).json() == []

        payload = {
            "dashboard_id": dashboard_id,
            "target": {"metric": "revenue", "region": "west"},
            "note": "The west region changed.",
            "filter_context": {"region": "west"},
        }
        added = await client.post("/api/v1/annotations", headers=owner, json=payload)
        assert added.status_code == 201
        notes = await client.get(
            f"/api/v1/dashboards/{dashboard_id}/annotations", headers=colleague
        )
        assert notes.status_code == 200
        assert notes.json()[0]["note"] == payload["note"]
        assert notes.json()[0]["dashboard_id"] == dashboard_id
        assert notes.json()[0]["filter_context"] == payload["filter_context"]
        assert (
            await client.get(f"/api/v1/dashboards/{dashboard_id}/annotations", headers=other_tenant)
        ).status_code == 404
        assert (
            await client.post("/api/v1/annotations", headers=other_tenant, json=payload)
        ).status_code == 404

        async with metadata_engine.begin() as connection:
            await connection.execute(
                text(
                    "UPDATE dashboards SET expires_at = NOW() - INTERVAL '1 second' WHERE id = :id"
                ),
                {"id": dashboard_id},
            )
        assert (await client.get("/api/v1/dashboards", headers=owner)).json() == []
        assert (
            await client.get(f"/api/v1/dashboards/{dashboard_id}/annotations", headers=owner)
        ).status_code == 404
        assert (
            await client.post("/api/v1/annotations", headers=owner, json=payload)
        ).status_code == 404
        assert (
            await client.put(
                f"/api/v1/dashboards/{dashboard_id}",
                headers=owner,
                json={"title": "Expired", "definition": {}},
            )
        ).status_code == 404
