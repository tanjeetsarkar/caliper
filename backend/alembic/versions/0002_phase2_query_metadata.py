"""Extend Phase 0 metadata for query jobs, dashboard state, and audit telemetry."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0002_phase2_query_metadata"
down_revision = "0001_phase0_metadata"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "dashboards",
        sa.Column("certification", sa.String(32), nullable=False, server_default="sandbox"),
    )
    op.add_column("dashboards", sa.Column("expires_at", sa.DateTime(timezone=True)))
    op.create_check_constraint(
        "ck_dashboards_certification",
        "dashboards",
        "certification IN ('sandbox', 'operational', 'regulated')",
    )
    op.create_index("ix_dashboards_tenant", "dashboards", ["tenant_id", "updated_at"])
    op.add_column("annotations", sa.Column("filter_context", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")))
    op.create_index("ix_annotations_dashboard_created", "annotations", ["dashboard_id", "created_at"])

    op.add_column("async_jobs", sa.Column("subject_id", sa.String(128), nullable=False, server_default=""))
    op.add_column("async_jobs", sa.Column("request_id", sa.String(128), nullable=False, server_default=""))
    op.add_column("async_jobs", sa.Column("expires_at", sa.DateTime(timezone=True)))
    op.add_column("async_jobs", sa.Column("result", postgresql.JSONB()))
    op.add_column("async_jobs", sa.Column("error_message", sa.Text()))
    op.add_column("async_jobs", sa.Column("started_at", sa.DateTime(timezone=True)))
    op.add_column("async_jobs", sa.Column("completed_at", sa.DateTime(timezone=True)))
    op.add_column("async_jobs", sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"))
    op.create_index(
        "ix_async_jobs_claim",
        "async_jobs",
        ["status", "priority", "created_at"],
    )
    op.execute(
        """
        UPDATE async_jobs
        SET request_id = id::text,
            subject_id = CASE WHEN subject_id = '' THEN 'legacy_unattributed' ELSE subject_id END,
            status = CASE WHEN status = 'pending' THEN 'failed' ELSE status END,
            error_message = CASE WHEN status = 'pending'
                THEN 'Legacy job cannot be safely resumed without an authenticated subject.'
                ELSE error_message END,
            completed_at = CASE WHEN status = 'pending' THEN NOW() ELSE completed_at END
        """
    )
    op.create_unique_constraint("uq_async_jobs_request_id", "async_jobs", ["request_id"])
    op.create_check_constraint(
        "ck_async_jobs_status",
        "async_jobs",
        "status IN ('queued', 'running', 'completed', 'cancelled', 'failed', 'pending')",
    )

    op.add_column("query_audit_logs", sa.Column("trace_id", sa.String(128), nullable=False, server_default=""))
    op.add_column("query_audit_logs", sa.Column("source_surface", sa.String(64), nullable=False, server_default="api"))
    op.add_column("query_audit_logs", sa.Column("semantic_version", sa.String(128), nullable=False, server_default="unknown"))
    op.add_column("query_audit_logs", sa.Column("as_of_date", sa.Date()))
    op.add_column("query_audit_logs", sa.Column("cache_status", sa.String(32), nullable=False, server_default="miss"))
    op.add_column("query_audit_logs", sa.Column("served_via_rollup", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("query_audit_logs", sa.Column("compile_ms", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("query_audit_logs", sa.Column("warehouse_ms", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("query_audit_logs", sa.Column("total_ms", sa.Integer(), nullable=False, server_default="0"))
    op.add_column("query_audit_logs", sa.Column("rows_returned", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    op.drop_column("query_audit_logs", "rows_returned")
    op.drop_column("query_audit_logs", "total_ms")
    op.drop_column("query_audit_logs", "warehouse_ms")
    op.drop_column("query_audit_logs", "compile_ms")
    op.drop_column("query_audit_logs", "served_via_rollup")
    op.drop_column("query_audit_logs", "cache_status")
    op.drop_column("query_audit_logs", "as_of_date")
    op.drop_column("query_audit_logs", "semantic_version")
    op.drop_column("query_audit_logs", "source_surface")
    op.drop_column("query_audit_logs", "trace_id")

    op.drop_constraint("uq_async_jobs_request_id", "async_jobs", type_="unique")
    op.drop_constraint("ck_async_jobs_status", "async_jobs", type_="check")
    op.drop_index("ix_async_jobs_claim", table_name="async_jobs")
    op.drop_column("async_jobs", "attempts")
    op.drop_column("async_jobs", "completed_at")
    op.drop_column("async_jobs", "started_at")
    op.drop_column("async_jobs", "error_message")
    op.drop_column("async_jobs", "result")
    op.drop_column("async_jobs", "expires_at")
    op.drop_column("async_jobs", "request_id")
    op.drop_column("async_jobs", "subject_id")

    op.drop_index("ix_annotations_dashboard_created", table_name="annotations")
    op.drop_column("annotations", "filter_context")
    op.drop_index("ix_dashboards_tenant", table_name="dashboards")
    op.drop_constraint("ck_dashboards_certification", "dashboards", type_="check")
    op.drop_column("dashboards", "expires_at")
    op.drop_column("dashboards", "certification")
