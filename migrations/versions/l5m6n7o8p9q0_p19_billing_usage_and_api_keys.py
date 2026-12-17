"""P19 billing, usage metering, daily rollups, and tenant API keys

Revision ID: l5m6n7o8p9q0
Revises: k4l5m6n7o8p9
Create Date: 2026-12-17 06:30:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "l5m6n7o8p9q0"
down_revision = "k4l5m6n7o8p9"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "channel_pricing",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column("channel", sa.String(length=16), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=True),
        sa.Column("unit_cost", sa.Numeric(10, 4), nullable=False, server_default="0.0000"),
        sa.Column("currency", sa.String(length=8), nullable=False, server_default="INR"),
        sa.Column("effective_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.CheckConstraint("channel IN ('email', 'sms', 'whatsapp')", name="ck_channel_pricing_channel"),
    )

    op.create_table(
        "tenant_billing_accounts",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("billing_mode", sa.String(length=16), nullable=False, server_default="postpaid"),
        sa.Column("credit_balance", sa.Numeric(12, 4), nullable=False, server_default="0.0000"),
        sa.Column("monthly_quota_units", sa.Integer(), nullable=False, server_default="10000"),
        sa.Column("alert_threshold_pct", sa.Integer(), nullable=False, server_default="80"),
        sa.Column("alert_sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("is_suspended", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("billing_mode IN ('plan', 'prepaid', 'postpaid')", name="ck_billing_mode"),
    )

    op.create_table(
        "tenant_api_keys",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("key_prefix", sa.String(length=16), nullable=False),
        sa.Column("key_hash", sa.String(length=128), nullable=False, unique=True),
        sa.Column("scopes", sa.JSON(), nullable=False),
        sa.Column("rate_limit_per_min", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "usage_events",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("channel", sa.String(length=16), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False, server_default="other"),
        sa.Column("dispatch_category", sa.String(length=32), nullable=False, server_default="transactional"),
        sa.Column("originating_system", sa.String(length=32), nullable=False, server_default="app"),
        sa.Column(
            "api_key_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("tenant_api_keys.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "message_log_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("message_logs.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("units", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("unit_cost", sa.Numeric(10, 4), nullable=False, server_default="0.0000"),
        sa.Column("total_cost", sa.Numeric(12, 4), nullable=False, server_default="0.0000"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("channel IN ('email', 'sms', 'whatsapp')", name="ck_usage_events_channel"),
        sa.CheckConstraint(
            "originating_system IN ('app', 'campaign', 'api_client')",
            name="ck_usage_events_system",
        ),
    )
    op.create_index("ix_usage_events_org_created", "usage_events", ["organization_id", "created_at"])

    op.create_table(
        "daily_usage_rollups",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("rollup_date", sa.Date(), nullable=False),
        sa.Column("channel", sa.String(length=16), nullable=False),
        sa.Column("originating_system", sa.String(length=32), nullable=False),
        sa.Column("total_units", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("total_cost", sa.Numeric(12, 4), nullable=False, server_default="0.0000"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "organization_id",
            "rollup_date",
            "channel",
            "originating_system",
            name="uq_daily_usage_rollup",
        ),
    )


def downgrade():
    op.drop_table("daily_usage_rollups")
    op.drop_index("ix_usage_events_org_created", table_name="usage_events")
    op.drop_table("usage_events")
    op.drop_table("tenant_api_keys")
    op.drop_table("tenant_billing_accounts")
    op.drop_table("channel_pricing")
