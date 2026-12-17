"""P18 message_logs and saved_test_recipients tables

Revision ID: k4l5m6n7o8p9
Revises: j3k4l5m6n7o8
Create Date: 2026-12-17 06:22:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "k4l5m6n7o8p9"
down_revision = "j3k4l5m6n7o8"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "message_logs",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "campaign_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("message_campaigns.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("channel", sa.String(length=16), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False, server_default="other"),
        sa.Column("dispatch_category", sa.String(length=32), nullable=False, server_default="transactional"),
        sa.Column("template_key", sa.String(length=128), nullable=False),
        sa.Column("recipient_address", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="pending"),
        sa.Column("provider_message_id", sa.String(length=128), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("next_retry_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("idempotency_key", sa.String(length=128), nullable=True, unique=True),
        sa.Column("critical", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("payload_snapshot", sa.JSON(), nullable=True),
        sa.Column(
            "sender_identity_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("tenant_sender_identities.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("channel IN ('email', 'sms', 'whatsapp')", name="ck_message_logs_channel"),
        sa.CheckConstraint(
            "category IN ('otp', 'reset_link', 'invoice', 'campaign', 'offer', 'booking', 'waitlist', 'other')",
            name="ck_message_logs_category",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'sent', 'delivered', 'failed', 'dead_letter', 'skipped', 'blocked')",
            name="ck_message_logs_status",
        ),
    )
    op.create_index("ix_message_logs_org", "message_logs", ["organization_id"])
    op.create_index("ix_message_logs_cat_created", "message_logs", ["category", "created_at"])

    op.create_table(
        "saved_test_recipients",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("label", sa.String(length=80), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=True),
        sa.Column("mobile", sa.String(length=32), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_saved_test_recipients_org_user", "saved_test_recipients", ["organization_id", "user_id"])


def downgrade():
    op.drop_index("ix_saved_test_recipients_org_user", table_name="saved_test_recipients")
    op.drop_table("saved_test_recipients")
    op.drop_index("ix_message_logs_cat_created", table_name="message_logs")
    op.drop_index("ix_message_logs_org", table_name="message_logs")
    op.drop_table("message_logs")
