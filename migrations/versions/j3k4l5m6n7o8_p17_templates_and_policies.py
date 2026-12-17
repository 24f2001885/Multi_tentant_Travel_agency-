"""P17 message_templates, policies, and policy_acceptances tables

Revision ID: j3k4l5m6n7o8
Revises: i2j3k4l5m6n7
Create Date: 2026-12-17 06:15:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "j3k4l5m6n7o8"
down_revision = "i2j3k4l5m6n7"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "message_templates",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("event_key", sa.String(length=64), nullable=False),
        sa.Column("channel", sa.String(length=16), nullable=False),
        sa.Column("locale", sa.String(length=16), nullable=False, server_default="en"),
        sa.Column("subject", sa.String(length=255), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("action_button_label", sa.String(length=80), nullable=True),
        sa.Column("action_button_url_var", sa.String(length=80), nullable=True),
        sa.Column("variable_schema", sa.JSON(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("meta_template_name", sa.String(length=128), nullable=True),
        sa.Column("meta_category", sa.String(length=32), nullable=True),
        sa.Column("meta_status", sa.String(length=32), nullable=True),
        sa.Column("meta_template_id", sa.String(length=128), nullable=True),
        sa.Column("meta_rejection_reason", sa.Text(), nullable=True),
        sa.Column("include_policy_footer", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "channel IN ('email', 'sms', 'whatsapp')",
            name="ck_message_templates_channel",
        ),
        sa.CheckConstraint(
            "meta_category IS NULL OR meta_category IN ('utility', 'marketing', 'authentication')",
            name="ck_message_templates_meta_category",
        ),
        sa.CheckConstraint(
            "meta_status IS NULL OR meta_status IN ('pending', 'approved', 'rejected', 'not_submitted')",
            name="ck_message_templates_meta_status",
        ),
    )
    op.create_index("ix_message_templates_org", "message_templates", ["organization_id"])
    op.create_index("ix_message_templates_event", "message_templates", ["event_key"])

    op.create_table(
        "policies",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("policy_type", sa.String(length=32), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "policy_type IN ('terms', 'privacy', 'refund', 'cancellation', 'safety_waiver')",
            name="ck_policies_policy_type",
        ),
    )
    op.create_index("ix_policies_org", "policies", ["organization_id"])
    op.create_index("ix_policies_type", "policies", ["policy_type"])

    op.create_table(
        "policy_acceptances",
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
        sa.Column(
            "policy_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("policies.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("policy_type", sa.String(length=32), nullable=False),
        sa.Column("policy_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ip_address", sa.String(length=64), nullable=True),
        sa.Column("user_agent", sa.String(length=255), nullable=True),
        sa.Column("source", sa.String(length=64), nullable=False, server_default="registration"),
        sa.CheckConstraint(
            "policy_type IN ('terms', 'privacy', 'refund', 'cancellation', 'safety_waiver')",
            name="ck_policy_acceptances_policy_type",
        ),
    )
    op.create_index("ix_policy_acceptances_org", "policy_acceptances", ["organization_id"])
    op.create_index("ix_policy_acceptances_user", "policy_acceptances", ["user_id"])


def downgrade():
    op.drop_index("ix_policy_acceptances_user", table_name="policy_acceptances")
    op.drop_index("ix_policy_acceptances_org", table_name="policy_acceptances")
    op.drop_table("policy_acceptances")
    op.drop_index("ix_policies_type", table_name="policies")
    op.drop_index("ix_policies_org", table_name="policies")
    op.drop_table("policies")
    op.drop_index("ix_message_templates_event", table_name="message_templates")
    op.drop_index("ix_message_templates_org", table_name="message_templates")
    op.drop_table("message_templates")
