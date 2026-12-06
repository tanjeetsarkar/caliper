"""Git-only re-foundation: charts, dashboards v2, live semantic version, slimmer governance.

Removes tables whose features moved out of Caliper (GitHub releases, spreadsheet
refresh codes, frozen snapshots, reconciliation, product telemetry, per-tenant
semantic bundles) and adds the tables behind the simplified workflow.
"""

import json
import uuid

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0008_git_refoundation"
down_revision = "0007_observability"
branch_labels = None
depends_on = None

_TIME_DIMENSIONS = ("date", "month", "time", "day", "week")


def upgrade() -> None:
    op.execute("DROP TABLE IF EXISTS product_events")
    op.execute("DROP TABLE IF EXISTS spreadsheet_refresh_codes")
    op.execute("DROP TABLE IF EXISTS tenant_semantic_bundles")
    op.execute(
        "DROP TRIGGER IF EXISTS semantic_release_artifact_immutable ON semantic_releases"
    )
    op.execute("DROP FUNCTION IF EXISTS protect_semantic_release_artifact()")
    op.execute("DROP TABLE IF EXISTS semantic_releases")
    op.execute("DROP TRIGGER IF EXISTS frozen_snapshots_immutable ON frozen_snapshots")
    op.execute("DROP FUNCTION IF EXISTS prevent_frozen_snapshot_mutation()")
    op.execute("DROP TABLE IF EXISTS frozen_snapshots")
    op.execute("DROP TABLE IF EXISTS reconciliation_runs")
    op.execute("DROP TABLE IF EXISTS approval_requests")

    op.execute("ALTER TABLE metric_drafts DROP CONSTRAINT IF EXISTS ck_metric_drafts_status")
    op.execute(
        "UPDATE metric_drafts SET status = CASE WHEN status = 'draft' THEN 'draft' "
        "ELSE 'submitted' END"
    )
    op.drop_column("metric_drafts", "provider_key")
    op.drop_column("metric_drafts", "provider_url")
    op.drop_column("metric_drafts", "official_at")
    op.add_column("metric_drafts", sa.Column("branch", sa.String(256)))
    op.add_column("metric_drafts", sa.Column("commit_sha", sa.String(40)))
    op.add_column("metric_drafts", sa.Column("submitted_at", sa.DateTime(timezone=True)))
    op.create_check_constraint(
        "ck_metric_drafts_status", "metric_drafts", "status IN ('draft', 'submitted')"
    )

    op.create_table(
        "semantic_state",
        sa.Column("id", sa.SmallInteger(), primary_key=True),
        sa.Column("live_sha", sa.String(40), nullable=False),
        sa.Column("previous_sha", sa.String(40)),
        sa.Column("activated_by", sa.String(256), nullable=False),
        sa.Column(
            "activated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint("id = 1", name="ck_semantic_state_singleton"),
    )
    op.create_table(
        "version_approvals",
        sa.Column("sha", sa.String(40), primary_key=True),
        sa.Column("approved_by", sa.String(256), primary_key=True),
        sa.Column(
            "approved_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_table(
        "charts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(128),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("owner_id", sa.String(128), nullable=False),
        sa.Column("title", sa.String(256), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("viz_type", sa.String(32), nullable=False),
        sa.Column("query", postgresql.JSONB(), nullable=False),
        sa.Column(
            "viz_options", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index("ix_charts_tenant_updated", "charts", ["tenant_id", "updated_at"])

    op.add_column(
        "dashboards", sa.Column("description", sa.Text(), nullable=False, server_default="")
    )
    op.add_column(
        "dashboards", sa.Column("status", sa.String(16), nullable=False, server_default="draft")
    )
    op.create_check_constraint(
        "ck_dashboards_status", "dashboards", "status IN ('draft', 'published')"
    )
    op.execute(
        "UPDATE dashboards SET status = 'published' WHERE certification <> 'sandbox'"
    )
    _convert_dashboards()
    op.drop_constraint("ck_dashboards_certification", "dashboards", type_="check")
    op.drop_column("dashboards", "certification")
    op.drop_column("dashboards", "expires_at")


def _convert_dashboards() -> None:
    """Turn version-1 dashboards (a list of query tiles) into charts plus a v2 layout."""
    connection = op.get_bind()
    rows = connection.execute(
        sa.text("SELECT id, tenant_id, owner_id, definition FROM dashboards")
    ).mappings()
    for row in list(rows):
        definition = row["definition"] if isinstance(row["definition"], dict) else {}
        if definition.get("version") == 2:
            continue
        items = []
        for index, tile in enumerate(definition.get("tiles") or []):
            if not isinstance(tile, dict) or not tile.get("model") or not tile.get("metrics"):
                continue
            dimensions = [
                item if isinstance(item, dict) else {"name": str(item)}
                for item in tile.get("dimensions") or []
            ]
            is_time = any(
                any(word in str(item.get("name", "")) for word in _TIME_DIMENSIONS)
                for item in dimensions
            )
            chart_id = uuid.uuid4()
            connection.execute(
                sa.text(
                    """
                    INSERT INTO charts (id, tenant_id, owner_id, title, viz_type, query)
                    VALUES (:id, :tenant_id, :owner_id, :title, :viz_type,
                            CAST(:query AS JSONB))
                    """
                ),
                {
                    "id": chart_id,
                    "tenant_id": row["tenant_id"],
                    "owner_id": row["owner_id"],
                    "title": str(tile.get("title") or tile.get("id") or f"Chart {index + 1}")[
                        :256
                    ],
                    "viz_type": "line" if is_time else ("bar" if dimensions else "kpi"),
                    "query": json.dumps(
                        {
                            "model": tile["model"],
                            "metrics": list(tile["metrics"]),
                            "dimensions": dimensions,
                            "filters": tile.get("filters") or [],
                            "order_by": [],
                            "limit": 1000,
                        }
                    ),
                },
            )
            items.append(
                {
                    "id": str(tile.get("id") or f"item-{index + 1}"),
                    "type": "chart",
                    "chart_id": str(chart_id),
                    "x": (index % 2) * 6,
                    "y": (index // 2) * 8,
                    "w": 6,
                    "h": 8,
                }
            )
        converted = {
            "version": 2,
            "theme": "default",
            "cross_filter": True,
            "filters": [],
            "tabs": [{"id": "main", "title": "Overview", "items": items}],
        }
        connection.execute(
            sa.text("UPDATE dashboards SET definition = CAST(:definition AS JSONB) WHERE id = :id"),
            {"definition": json.dumps(converted), "id": row["id"]},
        )


def downgrade() -> None:
    raise NotImplementedError(
        "0008 removes retired features; restore from a database backup to downgrade"
    )
