import hashlib
import hmac
import json
import uuid
from datetime import date

import duckdb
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
        no_query = authorization(
            subject="draft-maker", scopes=["metric_draft:preview", "csv:export"]
        )
        assert (
            await client.post(
                f"/api/v1/drafts/{draft['id']}/preview", headers=no_query, json={"intent": intent}
            )
        ).status_code == 403
        assert (
            await client.post("/api/v1/exports/csv", headers=no_query, json=intent)
        ).status_code == 403
        exported = await client.post(f"/api/v1/drafts/{draft['id']}/export", headers=headers)
        assert exported.status_code == 200
        document = yaml.safe_load(exported.text)
        metric = next(
            item for item in document["model"]["metrics"] if item["name"] == payload["name"]
        )
        assert metric["type"] == "derived"
        assert metric["sql"] == "AVG(orders.amount)"
        assert metric["owner"] == "Finance"


@pytest.mark.asyncio
async def test_ratio_draft_uses_governed_aggregates_and_handles_zero_denominator(
    query_app, authorization
) -> None:
    headers = authorization(
        subject="ratio-maker",
        scopes=[
            "query:execute",
            "metric_draft:create",
            "metric_draft:read",
            "metric_draft:preview",
        ],
    )
    payload = {
        "model": "orders",
        "name": "revenue_per_order",
        "label": "Revenue per order",
        "source_metric": "revenue",
        "aggregation": "ratio",
        "denominator_metric": "order_count",
        "owner": "Finance",
        "stakeholder_summary": "Revenue per order.",
        "analyst_guidance": "Divide total revenue by non-null order count.",
        "glossary_refs": ["revenue", "order_count"],
    }
    intent = {"model": "orders", "metrics": ["revenue", "order_count"], "limit": 1}
    async with AsyncClient(
        transport=ASGITransport(app=query_app), base_url="http://test"
    ) as client:
        missing = {**payload}
        missing.pop("denominator_metric")
        assert (
            await client.post("/api/v1/drafts", headers=headers, json=missing)
        ).status_code == 422
        invalid = {**payload, "denominator_metric": "COUNT(*) OR 1=1"}
        assert (
            await client.post("/api/v1/drafts", headers=headers, json=invalid)
        ).status_code == 422
        created = await client.post("/api/v1/drafts", headers=headers, json=payload)
        assert created.status_code == 201, created.text
        draft_id = created.json()["id"]
        expression = created.json()["definition"]["sql"]
        assert expression == (
            "1.0 * SUM(orders.amount) / NULLIF(COUNT(orders.order_id), 0)"
        )
        zero_denominator = duckdb.sql(
            f"SELECT {expression} FROM (SELECT 10 AS amount, NULL AS order_id) AS orders"
        ).fetchone()
        assert zero_denominator == (None,)
        baseline = await client.post("/api/v1/query/execute", headers=headers, json=intent)
        assert baseline.status_code == 200
        values = baseline.json()["data"]["columns"]
        expected = values["revenue"][0] / values["order_count"][0]
        preview = await client.post(
            f"/api/v1/drafts/{draft_id}/preview", headers=headers, json={"intent": intent}
        )
        assert preview.status_code == 200, preview.text
        assert preview.json()["data"]["columns"]["revenue_per_order"][0] == pytest.approx(expected)
        empty_intent = {
            **intent,
            "filters": [{"dimension": "region", "operator": "eq", "values": ["no-such-region"]}],
        }
        empty = await client.post(
            f"/api/v1/drafts/{draft_id}/preview", headers=headers, json={"intent": empty_intent}
        )
        assert empty.status_code == 200, empty.text
        assert empty.json()["data"]["columns"]["revenue_per_order"] == []


@pytest.mark.asyncio
async def test_snapshot_requires_distinct_checker_and_preserves_exact_result(
    query_app, authorization, metadata_engine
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
        legacy_payload = frozen.json()["payload"]
        legacy_payload["data"]["schema_"] = legacy_payload["data"].pop("schema")
        serialized = json.dumps(legacy_payload, sort_keys=True, separators=(",", ":"))
        legacy_checksum = hashlib.sha256(serialized.encode()).hexdigest()
        legacy_id = uuid.uuid4()
        async with metadata_engine.begin() as connection:
            await connection.execute(
                text(
                    """
                    INSERT INTO frozen_snapshots
                        (id, tenant_id, model_name, as_of_date, semantic_version, payload,
                         created_by, intent, subject_id, roles, allowed_org_units, unmask_allowed,
                         generation, result_checksum, context_fingerprint, approval_id)
                    SELECT :legacy_id, tenant_id, model_name, as_of_date, semantic_version,
                           CAST(:payload AS JSONB), created_by, intent, subject_id, roles,
                           allowed_org_units, unmask_allowed, generation, :checksum,
                           context_fingerprint, approval_id
                    FROM frozen_snapshots WHERE id=:original_id
                    """
                ),
                {
                    "legacy_id": legacy_id,
                    "original_id": uuid.UUID(snapshot_id),
                    "payload": serialized,
                    "checksum": legacy_checksum,
                },
            )
        legacy = await client.get(f"/api/v1/snapshots/{legacy_id}", headers=maker)
        assert legacy.status_code == 200
        assert legacy.json()["payload"]["data"]["schema"][0]["name"] == "revenue"
        assert legacy.json()["result_checksum"] == legacy_checksum


@pytest.mark.asyncio
async def test_github_webhook_rejects_unsigned_or_unapproved_merges(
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
        assert merged.json() == {"status": "rejected"}
        assert repeated.json() == {"status": "rejected"}
        async with query_app.state.metadata_engine.connect() as connection:
            row = (
                await connection.execute(
                    text("SELECT status, official_at FROM metric_drafts WHERE id=:id"),
                    {"id": draft_id},
                )
            ).one()
            assert row.status == "draft"
            assert row.official_at is None
