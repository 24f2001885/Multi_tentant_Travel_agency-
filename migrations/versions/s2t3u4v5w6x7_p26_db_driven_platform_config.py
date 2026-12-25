"""P26 db-driven platform settings and subscription plan configurations

Revision ID: s2t3u4v5w6x7
Revises: r1s2t3u4v5w6
Create Date: 2026-12-25 13:20:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "s2t3u4v5w6x7"
down_revision = "r1s2t3u4v5w6"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "platform_settings",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("key", sa.String(length=80), nullable=False, unique=True),
        sa.Column("value", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("value_type", sa.String(length=24), nullable=False, server_default="string"),
        sa.Column("description", sa.String(length=255), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "subscription_plan_configs",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("tier_key", sa.String(length=50), nullable=False, unique=True),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("badge_color", sa.String(length=32), nullable=False, server_default="secondary"),
        sa.Column("description", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("monthly_rent", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("default_monthly_quota_units", sa.Integer(), nullable=False, server_default="10000"),
        sa.Column("default_features", sa.JSON(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade():
    op.drop_table("subscription_plan_configs")
    op.drop_table("platform_settings")
