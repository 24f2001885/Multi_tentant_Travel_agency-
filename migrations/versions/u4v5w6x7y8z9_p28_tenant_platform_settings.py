"""P28 tenant_platform_settings per-tenant parameter overrides

Revision ID: u4v5w6x7y8z9
Revises: t3u4v5w6x7y8
Create Date: 2026-12-26 17:48:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "u4v5w6x7y8z9"
down_revision = "t3u4v5w6x7y8"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "tenant_platform_settings",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("key", sa.String(length=80), nullable=False),
        sa.Column("value", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("organization_id", "key", name="uq_tenant_platform_setting_org_key"),
    )
    op.create_index("ix_tenant_platform_settings_org", "tenant_platform_settings", ["organization_id"])
    op.create_index("ix_tenant_platform_settings_key", "tenant_platform_settings", ["key"])


def downgrade():
    op.drop_index("ix_tenant_platform_settings_key", table_name="tenant_platform_settings")
    op.drop_index("ix_tenant_platform_settings_org", table_name="tenant_platform_settings")
    op.drop_table("tenant_platform_settings")
