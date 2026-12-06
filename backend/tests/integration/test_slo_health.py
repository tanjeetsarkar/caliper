import copy
import json
import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text

from app.api.v1 import phase4
from app.semantic.canary import run_security_canaries


@pytest.mark.asyncio
async def test_slo_uses_tenant_evidence_and_respects_threshold_boundaries(
    query_app, metadata_engine, authorization
) -> None:
    headers = authorization(scopes=["slo:read"])
    dashboard_id = uuid.uuid4()
    sandbox_id = uuid.uuid4()
    inventory = {
        "audience": "executive",
        "tiles": [
            {"id": "orders", "model": "orders", "metrics": ["revenue"]},
            {"id": "unknown", "model": "missing", "metrics": ["unknown"]},
        ],
    }
    sandbox_inventory = {
        "tiles": [{"id": "cohort", "model": "cohort_performance", "metrics": ["active_volume"]}]
    }
    async with AsyncClient(
        transport=ASGITransport(app=query_app), base_url="http://test"
    ) as client:
        empty = (await client.get("/api/v1/slo", headers=headers)).json()
        assert empty["governance"]["semantic_coverage"]["state"] == "unknown"
        assert empty["governance"]["security_canary_pass_rate"]["state"] == "unknown"
        assert empty["adoption"]["spinner_abandonment_rate"]["state"] == "unknown"
        assert empty["adoption"]["dead_tile_ratio"]["state"] == "unknown"

        async with metadata_engine.begin() as connection:
            await connection.execute(
                text(
                    """
                    INSERT INTO dashboards
                        (id, tenant_id, owner_id, title, definition, certification, updated_at)
                    VALUES (:id, 'acme_corp', 'owner', 'Published', CAST(:definition AS JSONB),
                            'operational', NOW() - INTERVAL '70 days')
                    """
                ),
                {"id": dashboard_id, "definition": json.dumps(inventory)},
            )
            await connection.execute(
                text(
                    """
                    INSERT INTO dashboards
                        (id, tenant_id, owner_id, title, definition, certification)
                    VALUES (:id, 'acme_corp', 'owner', 'Sandbox', CAST(:definition AS JSONB),
                            'sandbox')
                    """
                ),
                {"id": sandbox_id, "definition": json.dumps(sandbox_inventory)},
            )
            audits = [
                ("hit_fresh", False, 250, "fresh", "dashboard_tile"),
                ("miss", True, 250, "fresh", "dashboard_tile"),
                ("coalesced", False, 250, "fresh", "dashboard_tile"),
                ("miss", False, 3000, "stale", "dashboard_tile"),
                ("miss", False, 9000, "stale", "csv_export"),
            ]
            await connection.execute(
                text(
                    """
                    INSERT INTO query_audit_logs
                        (id, tenant_id, subject_id, model_name, status, details, source_surface,
                         cache_status, served_via_rollup, total_ms)
                    VALUES (:id, 'acme_corp', 'owner', 'orders', 'completed',
                            CAST(:details AS JSONB), :surface, :cache, :rollup, :total)
                    """
                ),
                [
                    {
                        "id": uuid.uuid4(),
                        "details": json.dumps({"freshness_status": freshness}),
                        "surface": surface,
                        "cache": cache,
                        "rollup": rollup,
                        "total": total,
                    }
                    for cache, rollup, total, freshness, surface in audits
                ],
            )
            events = []

            def event(
                kind: str, attributes: dict, days: int = 0, tenant: str = "acme_corp"
            ) -> None:
                events.append(
                    {
                        "id": uuid.uuid4(),
                        "tenant": tenant,
                        "kind": kind,
                        "attributes": json.dumps(attributes),
                        "days": days,
                    }
                )

            for index in range(50):
                attributes = {
                    "telemetry_schema": "2",
                    "dashboard_id": str(dashboard_id),
                    "session_id": str(uuid.uuid4()),
                    "inventory_supported": True,
                }
                event("dashboard_view", attributes, days=70 if index == 0 else 0)
                event("session_closed", {**attributes, "spinner_active": index == 0})
            event(
                "tile_view",
                {"dashboard_id": str(dashboard_id), "tile_id": "orders", "session_id": "seen"},
            )
            for _ in range(4):
                event("client_aborted", {"measurement": "warehouse_interrupt_v2"})
            for _ in range(3):
                event("warehouse_cancelled", {"measurement": "warehouse_interrupt_v2"})
            for _ in range(7):
                event("csv_export", {})
            event("spinner_abandonment", {})
            event("warehouse_cancelled", {})
            event("csv_export", {}, tenant="globex_inc")
            await connection.execute(
                text(
                    """
                    INSERT INTO product_events
                        (id, tenant_id, subject_id, event_type, source_surface, attributes,
                         created_at)
                    VALUES (:id, :tenant, 'owner', :kind, 'test', CAST(:attributes AS JSONB),
                            NOW() - (:days * INTERVAL '1 day'))
                    """
                ),
                events,
            )

        response = await client.get("/api/v1/slo", headers=headers)
        assert response.status_code == 200, response.text
        health = response.json()
        assert health["system"]["fast_path_ratio"]["value"] == 0.75
        assert health["system"]["fast_path_ratio"]["state"] == "measured"
        assert health["system"]["interactive_slice_p95_ms"]["value"] == 250
        assert health["system"]["interactive_slice_p95_ms"]["state"] == "measured"
        assert health["system"]["live_query_p95_ms"]["value"] == 3000
        assert health["system"]["live_query_p95_ms"]["state"] == "measured"
        assert health["system"]["cancellation_efficiency"]["value"] == 0.75
        assert health["governance"]["semantic_coverage"]["value"] == pytest.approx(2 / 3)
        assert health["governance"]["executive_semantic_coverage"]["value"] == 0.5
        assert health["governance"]["freshness_compliance"]["value"] == 0.75
        assert health["adoption"]["spinner_abandonment_rate"]["value"] == 0.02
        assert health["adoption"]["spinner_abandonment_rate"]["state"] == "breached"
        assert health["adoption"]["dead_tile_ratio"]["value"] == 0.5
        assert health["adoption"]["csv_export_to_view_ratio"]["value"] == 7 / 49
        assert health["adoption"]["csv_export_to_view_ratio"]["state"] == "measured"

        async with metadata_engine.begin() as connection:
            await connection.execute(
                text(
                    """
                    INSERT INTO dashboards (id, tenant_id, owner_id, title, definition)
                    VALUES (:id, 'acme_corp', 'owner', 'Legacy inventory', '{}')
                    """
                ),
                {"id": uuid.uuid4()},
            )
        incomplete = (await client.get("/api/v1/slo", headers=headers)).json()
        assert incomplete["governance"]["semantic_coverage"]["state"] == "unknown"
        assert incomplete["governance"]["semantic_coverage"]["missing_inventories"] == 1
        assert incomplete["adoption"]["dead_tile_ratio"]["state"] == "unknown"


@pytest.mark.asyncio
async def test_session_and_tile_events_are_scoped_validated_and_idempotent(
    query_app, metadata_engine, authorization
) -> None:
    dashboard_id, session_id = uuid.uuid4(), uuid.uuid4()
    definition = {"tiles": [{"id": "orders", "model": "orders", "metrics": ["order_count"]}]}
    async with metadata_engine.begin() as connection:
        await connection.execute(
            text(
                """
                INSERT INTO dashboards (id, tenant_id, owner_id, title, definition)
                VALUES (:id, 'acme_corp', 'owner', 'Dashboard', CAST(:definition AS JSONB))
                """
            ),
            {"id": dashboard_id, "definition": json.dumps(definition)},
        )
    headers = authorization(subject="viewer", scopes=["dashboard:read", "slo:read"])
    other = authorization(tenant="globex_inc", scopes=["dashboard:read"])
    session = {"dashboard_id": str(dashboard_id), "session_id": str(session_id)}
    async with AsyncClient(
        transport=ASGITransport(app=query_app), base_url="http://test"
    ) as client:
        close = {**session, "event_type": "session_closed", "spinner_active": True}
        assert (await client.post("/api/v1/events", headers=headers, json=close)).status_code == 409
        opened = {**session, "event_type": "dashboard_view"}
        assert (await client.post("/api/v1/events", headers=other, json=opened)).status_code == 404
        assert (await client.post("/api/v1/events", headers=headers, json=opened)).json() == {
            "status": "recorded"
        }
        assert (await client.post("/api/v1/events", headers=headers, json=opened)).json() == {
            "status": "already_recorded"
        }
        tile = {**session, "event_type": "tile_view", "tile_id": "orders"}
        invalid = {**tile, "tile_id": "other"}
        assert (
            await client.post("/api/v1/events", headers=headers, json=invalid)
        ).status_code == 422
        assert (await client.post("/api/v1/events", headers=headers, json=tile)).json() == {
            "status": "recorded"
        }
        assert (await client.post("/api/v1/events", headers=headers, json=tile)).json() == {
            "status": "already_recorded"
        }
        assert (await client.post("/api/v1/events", headers=headers, json=close)).json() == {
            "status": "recorded"
        }
        assert (await client.post("/api/v1/events", headers=headers, json=close)).json() == {
            "status": "already_recorded"
        }
        health = (await client.get("/api/v1/slo", headers=headers)).json()
        assert health["adoption"]["spinner_abandonment_rate"]["value"] == 1
        assert health["adoption"]["spinner_abandonment_rate"]["denominator"] == 1
        assert health["adoption"]["spinner_abandonment_rate"]["unclosed_sessions"] == 0


@pytest.mark.asyncio
async def test_first_insight_requires_session_evidence_and_counts_once(
    query_app, metadata_engine, authorization
) -> None:
    dashboard_id = uuid.uuid4()
    async with metadata_engine.begin() as connection:
        await connection.execute(
            text(
                """
                INSERT INTO dashboards (id, tenant_id, owner_id, title, definition)
                VALUES (:id, 'acme_corp', 'owner', 'Dashboard', '{"tiles":[]}')
                """
            ),
            {"id": dashboard_id},
        )
    headers = authorization(subject="viewer", scopes=["dashboard:read", "slo:read"])
    other_subject = authorization(subject="other", scopes=["dashboard:read"])
    session = {"dashboard_id": str(dashboard_id), "session_id": str(uuid.uuid4())}
    insight = {
        **session, "event_type": "insight", "insight_kind": "drilldown", "duration_ms": 1200
    }
    async with AsyncClient(
        transport=ASGITransport(app=query_app), base_url="http://test"
    ) as client:
        legacy = {"event_type": "insight", "duration_ms": 10}
        assert (
            await client.post("/api/v1/events", headers=headers, json=legacy)
        ).status_code == 202
        empty = (await client.get("/api/v1/slo", headers=headers)).json()
        assert empty["adoption"]["time_to_first_insight_median_ms"]["state"] == "unknown"
        assert (
            await client.post("/api/v1/events", headers=headers, json=insight)
        ).status_code == 409
        opened = {**session, "event_type": "dashboard_view"}
        assert (
            await client.post("/api/v1/events", headers=headers, json=opened)
        ).status_code == 202
        assert (
            await client.post("/api/v1/events", headers=other_subject, json=insight)
        ).status_code == 409
        missing_kind = {key: value for key, value in insight.items() if key != "insight_kind"}
        assert (
            await client.post("/api/v1/events", headers=headers, json=missing_kind)
        ).status_code == 422
        short_dwell = {**insight, "insight_kind": "dwell", "duration_ms": 9999}
        assert (
            await client.post("/api/v1/events", headers=headers, json=short_dwell)
        ).status_code == 422
        assert (await client.post("/api/v1/events", headers=headers, json=insight)).json() == {
            "status": "recorded"
        }
        duplicate = {**insight, "insight_kind": "annotation", "duration_ms": 5000}
        assert (await client.post("/api/v1/events", headers=headers, json=duplicate)).json() == {
            "status": "already_recorded"
        }

        second = {**session, "session_id": str(uuid.uuid4())}
        assert (
            await client.post(
                "/api/v1/events", headers=headers, json={**second, "event_type": "dashboard_view"}
            )
        ).status_code == 202
        dwell = {**second, "event_type": "insight", "insight_kind": "dwell", "duration_ms": 10000}
        assert (await client.post("/api/v1/events", headers=headers, json=dwell)).status_code == 202
        health = (await client.get("/api/v1/slo", headers=headers)).json()
        metric = health["adoption"]["time_to_first_insight_median_ms"]
        assert metric["value"] == 5600
        assert metric["sample_size"] == 2
        assert metric["state"] == "measured"


@pytest.mark.asyncio
async def test_security_canary_measures_real_checks_and_reports_failures(
    query_app, semantic_loader, authorization, monkeypatch
) -> None:
    checks = run_security_canaries(semantic_loader)
    assert checks and all(checks.values())
    unsafe = copy.deepcopy(semantic_loader)
    unsafe.models["orders"]["security"]["masked_columns"] = []
    unsafe_checks = run_security_canaries(unsafe)
    assert unsafe_checks["masking"] is False
    assert unsafe_checks["masked_filter_blocked"] is False

    steward = authorization(
        roles=["semantic_steward"], scopes=["slo:canary", "slo:read"]
    )
    reader = authorization(scopes=["slo:read"])
    async with AsyncClient(
        transport=ASGITransport(app=query_app), base_url="http://test"
    ) as client:
        assert (await client.post("/api/v1/slo/security-canary", headers=reader)).status_code == 403
        passed = await client.post("/api/v1/slo/security-canary", headers=steward)
        assert passed.status_code == 201
        assert passed.json()["checks"] == checks
        health = (await client.get("/api/v1/slo", headers=steward)).json()
        assert health["governance"]["security_canary_pass_rate"]["value"] == 1
        monkeypatch.setattr(phase4, "run_security_canaries", lambda _: unsafe_checks)
        failed = await client.post("/api/v1/slo/security-canary", headers=steward)
        assert failed.status_code == 409
        assert failed.json()["status"] == "failed"
        health = (await client.get("/api/v1/slo", headers=steward)).json()
        assert health["governance"]["security_canary_pass_rate"]["value"] == 0.5
        assert health["governance"]["security_canary_pass_rate"]["state"] == "breached"
