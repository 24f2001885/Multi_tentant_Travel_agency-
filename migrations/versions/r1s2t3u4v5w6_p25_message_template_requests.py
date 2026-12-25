"""P25 tenant message template change requests governed by platform admin

Revision ID: r1s2t3u4v5w6
Revises: q0r1s2t3u4v5
Create Date: 2026-12-25 11:55:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "r1s2t3u4v5w6"
down_revision = "q0r1s2t3u4v5"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "message_template_requests",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "requested_by_user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("event_key", sa.String(length=64), nullable=False),
        sa.Column("channel", sa.String(length=16), nullable=False),
        sa.Column("locale", sa.String(length=16), nullable=False, server_default="en"),
        sa.Column("subject", sa.String(length=255), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("action_button_label", sa.String(length=80), nullable=True),
        sa.Column("action_button_url_var", sa.String(length=80), nullable=True),
        sa.Column("meta_template_name", sa.String(length=128), nullable=True),
        sa.Column("meta_category", sa.String(length=32), nullable=True),
        sa.Column("include_policy_footer", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("is_custom_event", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
        sa.Column("reviewer_notes", sa.Text(), nullable=True),
        sa.Column(
            "approved_template_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("message_templates.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "reviewed_by_platform_admin_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("platform_admins.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "channel IN ('email', 'sms', 'whatsapp')",
            name="ck_message_template_requests_channel",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected')",
            name="ck_message_template_requests_status",
        ),
    )
    op.create_index("ix_message_template_requests_org", "message_template_requests", ["organization_id"])
    op.create_index("ix_message_template_requests_event", "message_template_requests", ["event_key"])
    op.create_index("ix_message_template_requests_status", "message_template_requests", ["status"])


def downgrade():
    op.drop_index("ix_message_template_requests_status", table_name="message_template_requests")
    op.drop_index("ix_message_template_requests_event", table_name="message_template_requests")
    op.drop_index("ix_message_template_requests_org", table_name="message_template_requests")
    op.drop_table("message_template_requests")
