"""Persist exact, independently approved semantic release artifacts."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0006_semantic_releases"
down_revision = "0005_spreadsheet_codes"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "semantic_releases",
        sa.Column(
            "draft_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("metric_drafts.id"),
            primary_key=True,
        ),
        sa.Column(
            "tenant_id",
            sa.String(128),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "approval_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("approval_requests.id"),
            nullable=False,
            unique=True,
        ),
        sa.Column("base_version", sa.String(128), nullable=False),
        sa.Column("candidate_version", sa.String(128), nullable=False),
        sa.Column("source_files", postgresql.JSONB(), nullable=False),
        sa.Column("provider_url", sa.Text()),
        sa.Column("pull_number", sa.Integer()),
        sa.Column("checked_head", sa.String(40)),
        sa.Column("checked_at", sa.DateTime(timezone=True)),
        sa.Column("merge_commit", sa.String(40)),
        sa.Column("activated_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.execute(
        """
        CREATE FUNCTION protect_semantic_release_artifact() RETURNS trigger AS $$
        BEGIN
            IF NEW.draft_id IS DISTINCT FROM OLD.draft_id
               OR NEW.tenant_id IS DISTINCT FROM OLD.tenant_id
               OR NEW.approval_id IS DISTINCT FROM OLD.approval_id
               OR NEW.base_version IS DISTINCT FROM OLD.base_version
               OR NEW.candidate_version IS DISTINCT FROM OLD.candidate_version
               OR NEW.source_files IS DISTINCT FROM OLD.source_files THEN
                RAISE EXCEPTION 'semantic release artifact is immutable';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql
        """
    )
    op.execute(
        """
        CREATE TRIGGER semantic_release_artifact_immutable
        BEFORE UPDATE ON semantic_releases
        FOR EACH ROW EXECUTE FUNCTION protect_semantic_release_artifact()
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER semantic_release_artifact_immutable ON semantic_releases")
    op.execute("DROP FUNCTION protect_semantic_release_artifact()")
    op.drop_table("semantic_releases")
