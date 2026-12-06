import pytest
from httpx import ASGITransport, AsyncClient


@pytest.mark.asyncio
async def test_reconciliations_require_equivalent_data_scope_and_independent_reviewer(
    query_app, authorization
):
    org = ["BRANCH_401"]
    maker = authorization(
        subject="maker",
        roles=["regional_manager"],
        allowed_org_units=org,
        scopes=["query:execute", "reconciliation:write", "reconciliation:read"],
    )
    other_user = authorization(
        subject="other",
        roles=["regional_manager"],
        allowed_org_units=org,
        scopes=["query:execute", "reconciliation:read"],
    )
    wrong_org = authorization(
        subject="checker",
        roles=["regional_manager", "compliance_checker"],
        allowed_org_units=["BRANCH_402"],
        scopes=["query:execute", "reconciliation:read", "reconciliation:decide"],
    )
    reviewer = authorization(
        subject="checker",
        roles=["regional_manager", "compliance_checker"],
        allowed_org_units=org,
        scopes=["query:execute", "reconciliation:read", "reconciliation:decide"],
    )
    self_reviewer = authorization(
        subject="maker",
        roles=["regional_manager", "compliance_checker"],
        allowed_org_units=org,
        scopes=["query:execute", "reconciliation:read", "reconciliation:decide"],
    )
    without_query = authorization(
        subject="maker", roles=["regional_manager"], allowed_org_units=org,
        scopes=["reconciliation:read"],
    )
    payload = {
        "intent": {"model": "orders", "metrics": ["revenue"], "limit": 1},
        "metric_name": "revenue",
        "legacy_source_label": "Legacy",
        "period_label": "Current",
        "legacy_value": "0",
    }
    async with AsyncClient(
        transport=ASGITransport(app=query_app), base_url="http://test"
    ) as client:
        created = await client.post("/api/v1/reconciliations", headers=maker, json=payload)
        assert created.status_code == 201
        assert created.json()["status"] == "open_discrepancy"
        run_id = created.json()["id"]
        assert len((await client.get("/api/v1/reconciliations", headers=maker)).json()) == 1
        assert (await client.get("/api/v1/reconciliations", headers=other_user)).json() == []
        assert (await client.get("/api/v1/reconciliations", headers=wrong_org)).json() == []
        assert (
            await client.get("/api/v1/reconciliations", headers=without_query)
        ).status_code == 403
        decision = {"note": "The legacy source omitted an order."}
        assert (
            await client.post(
                f"/api/v1/reconciliations/{run_id}/explain",
                headers=wrong_org,
                json=decision,
            )
        ).status_code == 404
        assert (
            await client.post(
                f"/api/v1/reconciliations/{run_id}/explain",
                headers=self_reviewer,
                json=decision,
            )
        ).status_code == 403
        assert len((await client.get("/api/v1/reconciliations", headers=reviewer)).json()) == 1
        explained = await client.post(
            f"/api/v1/reconciliations/{run_id}/explain", headers=reviewer, json=decision
        )
        assert explained.status_code == 200
        readiness = await client.get("/api/v1/reconciliations/readiness", headers=maker)
        assert readiness.json() == {"total": 1, "closed": 1, "match_rate": 1.0, "ready": True}
