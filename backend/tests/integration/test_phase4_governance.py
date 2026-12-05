import hashlib
import hmac
import json
from datetime import date

import pytest
import yaml
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr
from sqlalchemy import text


@pytest.mark.asyncio
async def test_metric_draft_is_owner_scoped_previewable_and_exportable(
    query_app, authorization
) -> None:
    headers = authorization(
        subject="draft-maker",
        scopes=[
            "query:execute",
            "metric_draft:create",
            "metric_draft:read",
            "metric_draft:preview",
        ],
    )
    other_user = authorization(
        subject="other-maker",
        scopes=["metric_draft:create", "metric_draft:read", "metric_draft:preview"],
    )
    payload = {
        "model": "orders",
        "name": "average_order_value_draft",
        "label": "Average order value",
        "source_metric": "revenue",
        "aggregation": "avg",
        "owner": "Finance",
        "stakeholder_summary": "Average order value for the selected period.",
        "analyst_guidance": "Average the order amount at order grain.",
        "glossary_refs": ["revenue"],
    }
    intent = {
        "model": "orders",
        "metrics": ["revenue"],
        "time_range": None,
        "limit": 10,
    }
    async with AsyncClient(
        transport=ASGITransport(app=query_app), base_url="http://test"
    ) as client:
        created = await client.post("/api/v1/drafts", headers=headers, json=payload)
        assert created.status_code == 201
        draft = created.json()
        assert draft["status"] == "draft"

        listing = await client.get("/api/v1/drafts", headers=headers)
        assert listing.json()[0]["name"] == payload["name"]
        assert (await client.get("/api/v1/drafts", headers=other_user)).json() == []
        assert (
            await client.post(
                f"/api/v1/drafts/{draft['id']}/preview", headers=other_user, json={"intent": intent}
            )
        ).status_code == 404

        preview = await client.post(
            f"/api/v1/drafts/{draft['id']}/preview",
            headers=headers,
            json={"intent": intent},
        )
        assert preview.status_code == 200
        assert preview.json()["data"]["schema"][0]["name"] == draft["name"]
        exported = await client.post(f"/api/v1/drafts/{draft['id']}/export", headers=headers)
        assert exported.status_code == 200
        document = yaml.safe_load(exported.text)
        metric = next(
            item for item in document["model"]["metrics"] if item["name"] == payload["name"]
        )
        assert metric["type"] == "derived"
        assert metric["sql"] == "AVG(orders.amount)"


@pytest.mark.asyncio
async def test_snapshot_requires_distinct_checker_and_preserves_exact_result(
    query_app, authorization
) -> None:
    maker = authorization(
        subject="snapshot-maker",
        scopes=["query:execute", "snapshot:create", "snapshot:read"],
    )
    self_checker = authorization(
        subject="snapshot-maker",
        roles=["compliance_checker"],
        scopes=["approval:decide", "approval:read"],
    )
    checker = authorization(
        subject="snapshot-checker",
        roles=["compliance_checker"],
        scopes=["approval:decide", "approval:read", "snapshot:read"],
    )
    intent = {
        "model": "orders",
        "metrics": ["revenue"],
        "as_of_date": date.today().isoformat(),
        "limit": 20,
    }
    async with AsyncClient(
        transport=ASGITransport(app=query_app), base_url="http://test"
    ) as client:
        requested = await client.post(
            "/api/v1/snapshots",
            headers=maker,
            json={"intent": intent},
        )
        assert requested.status_code == 202
        approval_id = requested.json()["approval_id"]
        maker_requests = await client.get("/api/v1/approvals", headers=maker)
        assert [row["id"] for row in maker_requests.json()] == [approval_id]

        denied = await client.post(
            f"/api/v1/approvals/{approval_id}/decision",
            headers=self_checker,
            json={"decision": "approved", "note": "Cannot self-approve."},
        )
        assert denied.status_code == 403
        approved = await client.post(
            f"/api/v1/approvals/{approval_id}/decision",
            headers=checker,
            json={"decision": "approved", "note": "Independent check passed."},
        )
        assert approved.status_code == 200

        snapshots = await client.get("/api/v1/snapshots", headers=maker)
        assert len(snapshots.json()) == 1
        snapshot_id = snapshots.json()[0]["id"]
        frozen = await client.get(f"/api/v1/snapshots/{snapshot_id}", headers=maker)
        assert frozen.status_code == 200
        assert frozen.json()["result_checksum"]
        assert frozen.json()["payload"]["data"]["schema"][0]["name"] == "revenue"
        assert (
            await client.get(f"/api/v1/snapshots/{snapshot_id}", headers=checker)
        ).status_code == 404


@pytest.mark.asyncio
async def test_github_webhook_requires_signature_and_records_merge_idempotently(
    query_app, authorization
) -> None:
    secret = "local-webhook-signing-secret"
    query_app.state.settings.github_repository = "example/caliper"
    query_app.state.settings.github_webhook_secret = SecretStr(secret)
    headers = authorization(
        subject="draft-maker",
        scopes=["metric_draft:create"],
    )
    payload = {
        "model": "orders",
        "name": "webhook_metric_draft",
        "label": "Webhook metric",
        "source_metric": "revenue",
        "aggregation": "sum",
        "owner": "Finance",
        "stakeholder_summary": "A test metric.",
        "analyst_guidance": "Use the governed source.",
        "glossary_refs": ["revenue"],
    }
    async with AsyncClient(
        transport=ASGITransport(app=query_app), base_url="http://test"
    ) as client:
        created = await client.post("/api/v1/drafts", headers=headers, json=payload)
        assert created.status_code == 201
        draft_id = created.json()["id"]
        event = {
            "action": "closed",
            "repository": {"full_name": "example/caliper"},
            "pull_request": {
                "head": {"ref": f"caliper/metric-draft-{draft_id}"},
                "merged": True,
            },
        }
        body = json.dumps(event, separators=(",", ":")).encode()
        webhook_headers = {
            "Content-Type": "application/json",
            "X-GitHub-Event": "pull_request",
            "X-Hub-Signature-256": "sha256=" + "0" * 64,
        }
        rejected = await client.post(
            "/api/v1/github/webhook",
            content=body,
            headers=webhook_headers,
        )
        assert rejected.status_code == 401

        webhook_headers["X-Hub-Signature-256"] = (
            "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        )
        merged = await client.post(
            "/api/v1/github/webhook",
            content=body,
            headers=webhook_headers,
        )
        repeated = await client.post(
            "/api/v1/github/webhook",
            content=body,
            headers=webhook_headers,
        )
        assert merged.json() == {"status": "recorded"}
        assert repeated.json() == {"status": "already_recorded"}
        async with query_app.state.metadata_engine.connect() as connection:
            row = (
                await connection.execute(
                    text("SELECT status, official_at FROM metric_drafts WHERE id=:id"),
                    {"id": draft_id},
                )
            ).one()
            assert row.status == "merged"
            assert row.official_at is not None
