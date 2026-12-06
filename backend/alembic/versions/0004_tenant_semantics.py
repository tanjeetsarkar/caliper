"""Pin each tenant to an independently approved semantic bundle."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0004_tenant_semantics"
down_revision = "0003_phase4_governance"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "tenant_semantic_bundles",
        sa.Column(
            "tenant_id",
            sa.String(128),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("relative_path", sa.Text(), nullable=False, server_default="."),
        sa.Column("semantic_version", sa.String(128)),
        sa.Column(
            "approval_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("approval_requests.id"),
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.CheckConstraint(
            "(relative_path = '.' AND approval_id IS NULL) OR "
            "(relative_path <> '.' AND approval_id IS NOT NULL)",
            name="ck_tenant_semantic_bundle_approval",
        ),
    )
    op.execute(
        "INSERT INTO tenant_semantic_bundles (tenant_id) SELECT id FROM tenants"
    )


def downgrade() -> None:
    op.drop_table("tenant_semantic_bundles")
