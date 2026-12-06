import asyncio
from copy import deepcopy
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text


@pytest.mark.asyncio
async def test_refresh_code_is_single_use_and_runs_as_the_issuing_user(
    query_app, metadata_engine, authorization
):
    headers = authorization(
        subject="sheet-user",
        roles=["regional_manager"],
        allowed_org_units=["BRANCH_401"],
        scopes=["query:execute", "spreadsheet:refresh"],
    )
    intent = {
        "model": "orders",
        "metrics": ["revenue"],
        "dimensions": [{"name": "region"}],
        "limit": 20,
    }
    async with AsyncClient(
        transport=ASGITransport(app=query_app), base_url="http://test"
    ) as client:
        direct = await client.post("/api/v1/query/execute", headers=headers, json=intent)
        assert direct.status_code == 200
        issued = await client.post(
            "/api/v1/spreadsheets/refresh-code", headers=headers, json=intent
        )
        assert issued.status_code == 201
        assert issued.headers["cache-control"] == "no-store"
        code = issued.json()["code"]
        expires = datetime.fromisoformat(issued.json()["expires_at"].replace("Z", "+00:00"))
        assert datetime.now(UTC) < expires <= datetime.now(UTC) + timedelta(seconds=60)
        async with metadata_engine.connect() as connection:
            stored = (
                await connection.execute(
                    text(
                        "SELECT code_hash, security_context::text, intent::text "
                        "FROM spreadsheet_refresh_codes"
                    )
                )
            ).one()
        assert all(code not in str(value) for value in stored)

        first, replay = await asyncio.gather(
            client.post("/api/v1/spreadsheets/refresh", json={"code": code}),
            client.post("/api/v1/spreadsheets/refresh", json={"code": code}),
        )
        assert sorted([first.status_code, replay.status_code]) == [200, 401]
        result = first if first.status_code == 200 else replay
        table = result.json()
        data = direct.json()["data"]
        assert table["rows"] == [
            [data["columns"][column["name"]][index] for column in data["schema"]]
            for index in range(data["row_count"])
        ]
        assert table["semantic_version"] == direct.json()["provenance"]["semantic_version"]
        assert table["generation"] == direct.json()["provenance"]["freshness_generation"]
        assert result.headers["cache-control"] == "no-store"
        assert (
            await client.post("/api/v1/spreadsheets/refresh", json={"code": code})
        ).status_code == 401
    async with metadata_engine.connect() as connection:
        count = await connection.execute(
            text("SELECT COUNT(*) FROM product_events WHERE event_type='spreadsheet_refresh'")
        )
        assert count.scalar_one() == 1


@pytest.mark.asyncio
async def test_refresh_rejects_expired_codes_and_missing_scopes(
    query_app, metadata_engine, authorization
):
    intent = {"model": "orders", "metrics": ["revenue"], "limit": 10}
    authorized = authorization(scopes=["query:execute", "spreadsheet:refresh"])
    no_sheet = authorization(scopes=["query:execute"])
    no_query = authorization(scopes=["spreadsheet:refresh"])
    async with AsyncClient(
        transport=ASGITransport(app=query_app), base_url="http://test"
    ) as client:
        assert (
            await client.post("/api/v1/spreadsheets/refresh-code", headers=no_sheet, json=intent)
        ).status_code == 403
        assert (
            await client.post("/api/v1/spreadsheets/refresh-code", headers=no_query, json=intent)
        ).status_code == 403
        assert (
            await client.post(
                "/api/v1/spreadsheets/refresh-code",
                headers=authorized,
                json={**intent, "limit": 5001},
            )
        ).status_code == 422
        code = (
            await client.post("/api/v1/spreadsheets/refresh-code", headers=authorized, json=intent)
        ).json()["code"]
        async with metadata_engine.begin() as connection:
            await connection.execute(
                text("UPDATE spreadsheet_refresh_codes SET expires_at=NOW() - INTERVAL '1 second'")
            )
        assert (
            await client.post("/api/v1/spreadsheets/refresh", json={"code": code})
        ).status_code == 401


@pytest.mark.asyncio
async def test_refresh_escapes_spreadsheet_formulas(query_app, authorization):
    class Warehouse:
        async def execute_cancellable(self, sql, parameters):
            return [{"region": " \t=2+2", "order_count": 1}]

    executor = query_app.state.query_executor
    previous = executor._warehouse
    executor._warehouse = Warehouse()
    headers = authorization(scopes=["query:execute", "spreadsheet:refresh"])
    intent = {
        "model": "orders",
        "metrics": ["order_count"],
        "dimensions": [{"name": "region"}],
        "limit": 20,
    }
    try:
        async with AsyncClient(
            transport=ASGITransport(app=query_app), base_url="http://test"
        ) as client:
            code = (
                await client.post(
                    "/api/v1/spreadsheets/refresh-code", headers=headers, json=intent
                )
            ).json()["code"]
            refreshed = await client.post("/api/v1/spreadsheets/refresh", json={"code": code})
            assert refreshed.status_code == 200
            assert refreshed.json()["rows"] == [["' \t=2+2", 1]]
    finally:
        executor._warehouse = previous


@pytest.mark.asyncio
async def test_refresh_rejects_a_changed_semantic_version(query_app, authorization):
    headers = authorization(scopes=["query:execute", "spreadsheet:refresh"])
    intent = {"model": "orders", "metrics": ["revenue"], "limit": 10}
    executor = query_app.state.query_executor
    previous = executor._semantic
    try:
        async with AsyncClient(
            transport=ASGITransport(app=query_app), base_url="http://test"
        ) as client:
            code = (
                await client.post(
                    "/api/v1/spreadsheets/refresh-code", headers=headers, json=intent
                )
            ).json()["code"]
            changed = deepcopy(previous)
            changed.semantic_version = "sha256:different"
            executor._semantic = changed
            response = await client.post("/api/v1/spreadsheets/refresh", json={"code": code})
            assert response.status_code == 422
            assert "semantic version changed" in response.json()["detail"]
            assert (
                await client.post("/api/v1/spreadsheets/refresh", json={"code": code})
            ).status_code == 401
    finally:
        executor._semantic = previous


@pytest.mark.asyncio
async def test_office_script_cors_is_restricted_to_single_use_refresh(query_app, authorization):
    headers = authorization(scopes=["query:execute", "spreadsheet:refresh"])
    origin = "https://office-script-runtime.example"
    async with AsyncClient(
        transport=ASGITransport(app=query_app), base_url="http://test"
    ) as client:
        preflight = await client.options(
            "/api/v1/spreadsheets/refresh",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "content-type",
            },
        )
        assert preflight.status_code == 200
        assert preflight.headers["access-control-allow-origin"] == "*"
        rejected = await client.options(
            "/api/v1/spreadsheets/refresh",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "authorization",
            },
        )
        assert rejected.status_code == 400
        issued = await client.post(
            "/api/v1/spreadsheets/refresh-code",
            headers=headers,
            json={
                "model": "orders",
                "metrics": ["order_count"],
                "dimensions": [{"name": "region"}],
                "limit": 20,
            },
        )
        assert issued.status_code == 201
        refreshed = await client.post(
            "/api/v1/spreadsheets/refresh",
            headers={"Origin": origin},
            json={"code": issued.json()["code"]},
        )
        assert refreshed.status_code == 200, refreshed.text
        assert refreshed.headers["access-control-allow-origin"] == "*"
        assert refreshed.headers["cache-control"] == "no-store"
        error = await client.post(
            "/api/v1/spreadsheets/refresh", headers={"Origin": origin}, json={"code": "invalid"}
        )
        assert error.status_code == 401
        assert error.headers["access-control-allow-origin"] == "*"
        other = await client.get("/api/v1/slo", headers={"Origin": origin})
        assert "access-control-allow-origin" not in other.headers
