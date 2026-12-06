import json
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError, IntegrityError


@pytest.mark.asyncio
async def test_phase2_upgrade_preserves_existing_metadata(
    empty_metadata_engine, apply_migrations
) -> None:
    dashboard_id = uuid.uuid4()
    annotation_id = uuid.uuid4()
    job_id = uuid.uuid4()
    audit_id = uuid.uuid4()
    async with empty_metadata_engine.begin() as connection:
        await connection.run_sync(apply_migrations, ("0001_phase0_metadata.py",))
        await connection.execute(
            text("INSERT INTO tenants (id, name) VALUES ('acme_corp', 'Acme')")
        )
        await connection.execute(
            text(
                "INSERT INTO dashboards (id, tenant_id, owner_id, title, definition) "
                "VALUES (:id, 'acme_corp', 'owner', 'Existing', '{\"filter\":\"north\"}')"
            ),
            {"id": dashboard_id},
        )
        await connection.execute(
            text(
                "INSERT INTO annotations (id, tenant_id, dashboard_id, author_id, target, body) "
                "VALUES (:id, 'acme_corp', :dashboard_id, 'owner', '{\"metric\":\"revenue\"}', "
                "'Keep this note')"
            ),
            {"id": annotation_id, "dashboard_id": dashboard_id},
        )
        await connection.execute(
            text(
                "INSERT INTO async_jobs (id, tenant_id, priority, payload) "
                "VALUES (:id, 'acme_corp', '10', '{\"model\":\"orders\"}')"
            ),
            {"id": job_id},
        )
        await connection.execute(
            text(
                "INSERT INTO query_audit_logs "
                "(id, tenant_id, subject_id, model_name, request_id, status, details) "
                "VALUES (:id, 'acme_corp', 'owner', 'orders', 'old-request', 'completed', "
                '\'{"old":"record"}\')'
            ),
            {"id": audit_id},
        )
        await connection.run_sync(apply_migrations, ("0002_phase2_query_metadata.py",))

        dashboard = (
            await connection.execute(
                text(
                    "SELECT title, definition, certification, expires_at FROM dashboards "
                    "WHERE id=:id"
                ),
                {"id": dashboard_id},
            )
        ).one()
        assert tuple(dashboard) == ("Existing", {"filter": "north"}, "sandbox", None)
        annotation = (
            await connection.execute(
                text("SELECT body, target, filter_context FROM annotations WHERE id=:id"),
                {"id": annotation_id},
            )
        ).one()
        assert tuple(annotation) == ("Keep this note", {"metric": "revenue"}, {})
        job = (
            await connection.execute(
                text(
                    "SELECT status, subject_id, request_id, payload, error_message FROM async_jobs "
                    "WHERE id=:id"
                ),
                {"id": job_id},
            )
        ).one()
        assert tuple(job) == (
            "failed",
            "legacy_unattributed",
            str(job_id),
            {"model": "orders"},
            "Legacy job cannot be safely resumed without an authenticated subject.",
        )
        audit = (
            await connection.execute(
                text(
                    "SELECT request_id, details, semantic_version FROM query_audit_logs "
                    "WHERE id=:id"
                ),
                {"id": audit_id},
            )
        ).one()
        assert tuple(audit) == ("old-request", {"old": "record"}, "unknown")

        async with connection.begin_nested() as savepoint:
            with pytest.raises(IntegrityError):
                await connection.execute(
                    text(
                        "INSERT INTO approval_requests "
                        "(id, tenant_id, maker_user_id, checker_user_id, payload) "
                        "VALUES (:id, 'acme_corp', 'owner', 'owner', '{}')"
                    ),
                    {"id": uuid.uuid4()},
                )
            await savepoint.rollback()


@pytest.mark.asyncio
async def test_phase4_upgrade_preserves_existing_rows_and_freezes_snapshots(
    empty_metadata_engine, apply_migrations
) -> None:
    approval_id = uuid.uuid4()
    snapshot_id = uuid.uuid4()
    reconciliation_id = uuid.uuid4()
    async with empty_metadata_engine.begin() as connection:
        await connection.run_sync(apply_migrations, ("0001_phase0_metadata.py",))
        await connection.execute(
            text("INSERT INTO tenants (id, name) VALUES ('acme_corp', 'Acme')")
        )
        await connection.execute(
            text(
                "INSERT INTO approval_requests "
                "(id, tenant_id, maker_user_id, status, payload) "
                "VALUES (:id, 'acme_corp', 'maker', 'approved', CAST(:payload AS JSONB))"
            ),
            {"id": approval_id, "payload": '{"legacy":true}'},
        )
        await connection.execute(
            text(
                "INSERT INTO frozen_snapshots "
                "(id, tenant_id, model_name, as_of_date, semantic_version, payload, created_by) "
                "VALUES (:id, 'acme_corp', 'orders', '2025-01-01', 'old-version', "
                "CAST(:payload AS JSONB), 'maker')"
            ),
            {"id": snapshot_id, "payload": '{"rows":1}'},
        )
        await connection.execute(
            text(
                "INSERT INTO reconciliation_runs "
                "(id, tenant_id, model_name, status, result) "
                "VALUES (:id, 'acme_corp', 'orders', 'matched', CAST(:result AS JSONB))"
            ),
            {"id": reconciliation_id, "result": '{"legacy":true}'},
        )
        await connection.run_sync(apply_migrations, ("0002_phase2_query_metadata.py",))
        await connection.run_sync(apply_migrations, ("0003_phase4_governance.py",))

        approval = (
            await connection.execute(
                text("SELECT status, payload, artifact_type FROM approval_requests WHERE id=:id"),
                {"id": approval_id},
            )
        ).one()
        assert tuple(approval) == ("approved", {"legacy": True}, "metric_draft")
        reconciliation = (
            await connection.execute(
                text("SELECT status, result, legacy_value FROM reconciliation_runs WHERE id=:id"),
                {"id": reconciliation_id},
            )
        ).one()
        assert tuple(reconciliation) == ("matched", {"legacy": True}, None)
        snapshot = (
            await connection.execute(
                text(
                    "SELECT payload, semantic_version, result_checksum "
                    "FROM frozen_snapshots WHERE id=:id"
                ),
                {"id": snapshot_id},
            )
        ).one()
        assert tuple(snapshot) == ({"rows": 1}, "old-version", None)
        await connection.run_sync(apply_migrations, ("0004_tenant_semantics.py",))
        bundle = (
            await connection.execute(
                text(
                    "SELECT relative_path, semantic_version, approval_id "
                    "FROM tenant_semantic_bundles WHERE tenant_id='acme_corp'"
                )
            )
        ).one()
        assert tuple(bundle) == (".", None, None)

        async with connection.begin_nested() as savepoint:
            with pytest.raises(DBAPIError, match="frozen snapshots are immutable"):
                await connection.execute(
                    text("DELETE FROM frozen_snapshots WHERE id=:id"),
                    {"id": snapshot_id},
                )
            await savepoint.rollback()


@pytest.mark.asyncio
async def test_git_refoundation_turns_tile_dashboards_into_charts(
    empty_metadata_engine, apply_migrations
) -> None:
    dashboard_id = uuid.uuid4()
    legacy = {
        "tiles": [
            {"id": "revenue", "title": "Revenue", "model": "orders", "metrics": ["revenue"]},
            {
                "id": "trend",
                "model": "orders",
                "metrics": ["revenue"],
                "dimensions": [{"name": "order_month"}],
            },
            {"id": "broken"},
        ]
    }
    async with empty_metadata_engine.begin() as connection:
        await connection.run_sync(
            apply_migrations,
            tuple(
                f"000{index}_{name}.py"
                for index, name in enumerate(
                    [
                        "phase0_metadata",
                        "phase2_query_metadata",
                        "phase4_governance",
                        "tenant_semantics",
                        "spreadsheet_codes",
                        "semantic_releases",
                        "observability",
                    ],
                    start=1,
                )
            ),
        )
        await connection.execute(
            text("INSERT INTO tenants (id, name) VALUES ('acme_corp', 'Acme')")
        )
        await connection.execute(
            text(
                "INSERT INTO dashboards (id, tenant_id, owner_id, title, definition) "
                "VALUES (:id, 'acme_corp', 'owner', 'Legacy', CAST(:definition AS JSONB))"
            ),
            {"id": dashboard_id, "definition": json.dumps(legacy)},
        )
        await connection.run_sync(apply_migrations, ("0008_git_refoundation.py",))

        row = (
            await connection.execute(
                text("SELECT status, definition FROM dashboards WHERE id = :id"),
                {"id": dashboard_id},
            )
        ).one()
        items = row.definition["tabs"][0]["items"]
        assert row.definition["version"] == 2
        assert [item["id"] for item in items] == ["revenue", "trend"]
        charts = {
            str(chart.id): chart
            for chart in await connection.execute(
                text("SELECT id, title, viz_type, owner_id FROM charts")
            )
        }
        assert [charts[item["chart_id"]].viz_type for item in items] == ["kpi", "line"]
        assert charts[items[0]["chart_id"]].title == "Revenue"
        assert {chart.owner_id for chart in charts.values()} == {"owner"}
        tables = set(
            (
                await connection.execute(
                    text("SELECT tablename FROM pg_tables WHERE schemaname = current_schema()")
                )
            ).scalars()
        )
        assert {"semantic_state", "version_approvals", "charts"} <= tables
        assert not tables & {"product_events", "semantic_releases", "frozen_snapshots"}
