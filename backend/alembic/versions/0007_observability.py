"""Make dashboard session, insight, and tile observations idempotent."""

import sqlalchemy as sa

from alembic import op

revision = "0007_observability"
down_revision = "0006_semantic_releases"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_index(
        "uq_product_events_session",
        "product_events",
        ["tenant_id", "subject_id", "event_type", sa.text("(attributes->>'session_id')")],
        unique=True,
        postgresql_where=sa.text(
            "event_type IN ('dashboard_view', 'insight', 'session_closed') "
            "AND attributes->>'telemetry_schema' = '2'"
        ),
    )
    op.create_index(
        "uq_product_events_tile_view",
        "product_events",
        [
            "tenant_id",
            "subject_id",
            sa.text("(attributes->>'session_id')"),
            sa.text("(attributes->>'dashboard_id')"),
            sa.text("(attributes->>'tile_id')"),
        ],
        unique=True,
        postgresql_where=sa.text("event_type = 'tile_view'"),
    )


def downgrade() -> None:
    op.drop_index("uq_product_events_tile_view", table_name="product_events")
    op.drop_index("uq_product_events_session", table_name="product_events")
