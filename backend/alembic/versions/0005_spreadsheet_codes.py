"""Store single-use spreadsheet refresh authorizations."""

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0005_spreadsheet_codes"
down_revision = "0004_tenant_semantics"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "spreadsheet_refresh_codes",
        sa.Column("code_hash", sa.String(64), primary_key=True),
        sa.Column(
            "tenant_id",
            sa.String(128),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("subject_id", sa.String(128), nullable=False),
        sa.Column("security_context", postgresql.JSONB(), nullable=False),
        sa.Column("intent", postgresql.JSONB(), nullable=False),
        sa.Column("semantic_version", sa.String(128), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True)),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
    )
    op.create_index(
        "ix_spreadsheet_refresh_codes_expiry", "spreadsheet_refresh_codes", ["expires_at"]
    )


def downgrade() -> None:
    op.drop_index("ix_spreadsheet_refresh_codes_expiry", table_name="spreadsheet_refresh_codes")
    op.drop_table("spreadsheet_refresh_codes")
