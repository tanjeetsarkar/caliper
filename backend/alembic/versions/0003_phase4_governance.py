"""Add Phase 4 governance and adoption metadata."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0003_phase4_governance"
down_revision = "0002_phase2_query_metadata"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "approval_requests",
        sa.Column("artifact_type", sa.String(32), nullable=False, server_default="metric_draft"),
    )
    op.add_column("approval_requests", sa.Column("artifact_ref", sa.Text()))
    op.add_column("approval_requests", sa.Column("artifact_digest", sa.String(64)))
    op.add_column(
        "approval_requests",
        sa.Column(
            "diff_summary_json",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )
    op.add_column("approval_requests", sa.Column("decision_notes", sa.Text()))
    op.add_column("approval_requests", sa.Column("decided_at", sa.DateTime(timezone=True)))
    op.create_check_constraint(
        "ck_approval_requests_status",
        "approval_requests",
        "status IN ('pending', 'approved', 'rejected')",
    )
    op.create_check_constraint(
        "ck_approval_requests_artifact_type",
        "approval_requests",
        "artifact_type IN ('semantic_model', 'metric_draft', 'snapshot_freeze')",
    )
    op.create_index(
        "ix_approval_requests_tenant_status",
        "approval_requests",
        ["tenant_id", "status", "created_at"],
    )

    op.add_column("frozen_snapshots", sa.Column("intent", postgresql.JSONB()))
    op.add_column("frozen_snapshots", sa.Column("subject_id", sa.String(128)))
    op.add_column("frozen_snapshots", sa.Column("roles", postgresql.JSONB()))
    op.add_column("frozen_snapshots", sa.Column("allowed_org_units", postgresql.JSONB()))
    op.add_column("frozen_snapshots", sa.Column("unmask_allowed", sa.Boolean()))
    op.add_column("frozen_snapshots", sa.Column("generation", sa.String(128)))
    op.add_column("frozen_snapshots", sa.Column("result_checksum", sa.String(64)))
    op.add_column("frozen_snapshots", sa.Column("context_fingerprint", sa.String(64)))
    op.add_column("frozen_snapshots", sa.Column("approval_id", postgresql.UUID(as_uuid=True)))
    op.create_foreign_key(
        "fk_frozen_snapshots_approval",
        "frozen_snapshots",
        "approval_requests",
        ["approval_id"],
        ["id"],
    )
    op.drop_constraint("uq_frozen_snapshot_period", "frozen_snapshots", type_="unique")
    op.create_unique_constraint(
        "uq_frozen_snapshot_content",
        "frozen_snapshots",
        [
            "tenant_id",
            "model_name",
            "as_of_date",
            "semantic_version",
            "generation",
            "result_checksum",
            "context_fingerprint",
        ],
    )
    op.create_index(
        "ix_frozen_snapshots_tenant_created",
        "frozen_snapshots",
        ["tenant_id", "created_at"],
    )

    op.add_column("reconciliation_runs", sa.Column("metric_name", sa.String(128)))
    op.add_column("reconciliation_runs", sa.Column("legacy_source_label", sa.String(256)))
    op.add_column("reconciliation_runs", sa.Column("period_label", sa.String(128)))
    op.add_column("reconciliation_runs", sa.Column("legacy_timezone", sa.String(64)))
    op.add_column("reconciliation_runs", sa.Column("legacy_value", sa.Numeric(38, 12)))
    op.add_column("reconciliation_runs", sa.Column("caliper_value", sa.Numeric(38, 12)))
    op.add_column("reconciliation_runs", sa.Column("decision_by", sa.String(128)))
    op.add_column("reconciliation_runs", sa.Column("decision_at", sa.DateTime(timezone=True)))
    op.add_column("reconciliation_runs", sa.Column("decision_note", sa.Text()))
    op.add_column("reconciliation_runs", sa.Column("semantic_version", sa.String(128)))
    op.add_column("reconciliation_runs", sa.Column("generation", sa.String(128)))
    op.create_index(
        "ix_reconciliation_runs_tenant_status",
        "reconciliation_runs",
        ["tenant_id", "status", "created_at"],
    )

    op.create_table(
        "metric_drafts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(128),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("owner_id", sa.String(128), nullable=False),
        sa.Column("model_name", sa.String(128), nullable=False),
        sa.Column("metric_name", sa.String(128), nullable=False),
        sa.Column("definition", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="draft"),
        sa.Column("provider_key", sa.String(128)),
        sa.Column("provider_url", sa.Text()),
        sa.Column("official_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('draft', 'proposed', 'approved', 'rejected', 'merged')",
            name="ck_metric_drafts_status",
        ),
        sa.UniqueConstraint(
            "tenant_id", "model_name", "metric_name", name="uq_metric_drafts_metric_name"
        ),
    )
    op.create_index(
        "ix_metric_drafts_tenant_owner",
        "metric_drafts",
        ["tenant_id", "owner_id", "updated_at"],
    )
    op.create_table(
        "product_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("tenant_id", sa.String(128), nullable=False),
        sa.Column("subject_id", sa.String(128), nullable=False),
        sa.Column("event_type", sa.String(64), nullable=False),
        sa.Column("model_name", sa.String(128)),
        sa.Column("source_surface", sa.String(64), nullable=False),
        sa.Column("duration_ms", sa.Integer()),
        sa.Column(
            "attributes", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
    )
    op.create_index(
        "ix_product_events_tenant_event_time",
        "product_events",
        ["tenant_id", "event_type", "created_at"],
    )

    op.execute(
        """
        CREATE FUNCTION prevent_frozen_snapshot_mutation() RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'frozen snapshots are immutable';
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER frozen_snapshots_immutable
        BEFORE UPDATE OR DELETE ON frozen_snapshots
        FOR EACH ROW EXECUTE FUNCTION prevent_frozen_snapshot_mutation()
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER frozen_snapshots_immutable ON frozen_snapshots")
    op.execute("DROP FUNCTION prevent_frozen_snapshot_mutation()")
    op.drop_index("ix_product_events_tenant_event_time", table_name="product_events")
    op.drop_table("product_events")
    op.drop_index("ix_metric_drafts_tenant_owner", table_name="metric_drafts")
    op.drop_table("metric_drafts")
    op.drop_index("ix_reconciliation_runs_tenant_status", table_name="reconciliation_runs")
    for column in (
        "generation",
        "semantic_version",
        "decision_note",
        "decision_at",
        "decision_by",
        "caliper_value",
        "legacy_value",
        "period_label",
        "legacy_timezone",
        "legacy_source_label",
        "metric_name",
    ):
        op.drop_column("reconciliation_runs", column)

    op.drop_index("ix_frozen_snapshots_tenant_created", table_name="frozen_snapshots")
    op.drop_constraint("uq_frozen_snapshot_content", "frozen_snapshots", type_="unique")
    op.create_unique_constraint(
        "uq_frozen_snapshot_period",
        "frozen_snapshots",
        ["tenant_id", "model_name", "as_of_date"],
    )
    op.drop_constraint("fk_frozen_snapshots_approval", "frozen_snapshots", type_="foreignkey")
    for column in (
        "approval_id",
        "result_checksum",
        "context_fingerprint",
        "generation",
        "unmask_allowed",
        "allowed_org_units",
        "roles",
        "subject_id",
        "intent",
    ):
        op.drop_column("frozen_snapshots", column)

    op.drop_index("ix_approval_requests_tenant_status", table_name="approval_requests")
    op.drop_constraint("ck_approval_requests_artifact_type", "approval_requests", type_="check")
    op.drop_constraint("ck_approval_requests_status", "approval_requests", type_="check")
    for column in (
        "decided_at",
        "decision_notes",
        "diff_summary_json",
        "artifact_digest",
        "artifact_ref",
        "artifact_type",
    ):
        op.drop_column("approval_requests", column)
