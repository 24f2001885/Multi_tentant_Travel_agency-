"""P27 agency_contracts, agency_discussion_threads, and agency_discussion_messages tables

Revision ID: t3u4v5w6x7y8
Revises: s2t3u4v5w6x7
Create Date: 2026-12-26 16:20:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "t3u4v5w6x7y8"
down_revision = "s2t3u4v5w6x7"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "agency_contracts",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("contract_number", sa.String(length=40), nullable=False, unique=True),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="draft"),
        sa.Column("subscription_tier", sa.String(length=50), nullable=False, server_default="enterprise"),
        sa.Column("billing_mode", sa.String(length=16), nullable=False, server_default="plan"),
        sa.Column("billing_cycle", sa.String(length=24), nullable=False, server_default="monthly"),
        sa.Column("currency", sa.String(length=8), nullable=False, server_default="INR"),
        sa.Column("monthly_rent", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("feature_addon_fee", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("setup_fee", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("monthly_quota_units", sa.Integer(), nullable=False, server_default="10000"),
        sa.Column("platform_commission_pct", sa.Numeric(5, 2), nullable=False, server_default="2.50"),
        sa.Column("payment_due_day", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("autopay_required", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date(), nullable=True),
        sa.Column("auto_renew", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("notice_period_days", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("sla_uptime_pct", sa.Numeric(5, 2), nullable=False, server_default="99.90"),
        sa.Column("commercial_terms", sa.Text(), nullable=True),
        sa.Column(
            "created_by_platform_admin_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("platform_admins.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("sent_for_acceptance_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "accepted_by_user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("accepted_by_name", sa.String(length=120), nullable=True),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("termination_reason", sa.Text(), nullable=True),
        sa.Column("terminated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("pdf_path", sa.String(length=300), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('draft', 'pending_acceptance', 'active', 'superseded', 'terminated', 'expired')",
            name="ck_agency_contracts_status",
        ),
        sa.CheckConstraint(
            "billing_mode IN ('plan', 'prepaid', 'postpaid')",
            name="ck_agency_contracts_billing_mode",
        ),
        sa.CheckConstraint(
            "billing_cycle IN ('monthly', 'quarterly', 'annual', 'custom')",
            name="ck_agency_contracts_billing_cycle",
        ),
    )
    op.create_index("ix_agency_contracts_org", "agency_contracts", ["organization_id"])
    op.create_index("ix_agency_contracts_status", "agency_contracts", ["status"])

    op.create_table(
        "agency_discussion_threads",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("thread_number", sa.String(length=32), nullable=False, unique=True),
        sa.Column("subject", sa.String(length=180), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False, server_default="general"),
        sa.Column("priority", sa.String(length=16), nullable=False, server_default="normal"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="open"),
        sa.Column(
            "contract_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("agency_contracts.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "invoice_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("platform_tenant_invoices.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("opened_by_role", sa.String(length=24), nullable=False, server_default="tenant_admin"),
        sa.Column("opened_by_name", sa.String(length=120), nullable=False),
        sa.Column("opened_by_email", sa.String(length=255), nullable=True),
        sa.Column("last_message_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "category IN ('billing_dispute', 'contract_amendment', 'technical_issue', 'compliance_kyc', 'feature_request', 'general')",
            name="ck_agency_thread_category",
        ),
        sa.CheckConstraint(
            "priority IN ('low', 'normal', 'high', 'urgent')",
            name="ck_agency_thread_priority",
        ),
        sa.CheckConstraint(
            "status IN ('open', 'awaiting_agency', 'awaiting_platform', 'resolved', 'closed')",
            name="ck_agency_thread_status",
        ),
    )
    op.create_index("ix_agency_threads_org", "agency_discussion_threads", ["organization_id"])
    op.create_index("ix_agency_threads_status", "agency_discussion_threads", ["status"])
    op.create_index("ix_agency_threads_last_msg", "agency_discussion_threads", ["last_message_at"])

    op.create_table(
        "agency_discussion_messages",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "thread_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("agency_discussion_threads.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("sender_role", sa.String(length=24), nullable=False, server_default="tenant_admin"),
        sa.Column(
            "sender_platform_admin_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("platform_admins.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "sender_user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("sender_name", sa.String(length=120), nullable=False),
        sa.Column("sender_email", sa.String(length=255), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("is_internal_note", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "sender_role IN ('platform_admin', 'tenant_admin', 'system')",
            name="ck_agency_msg_sender_role",
        ),
    )
    op.create_index("ix_agency_msgs_thread", "agency_discussion_messages", ["thread_id"])
    op.create_index("ix_agency_msgs_org", "agency_discussion_messages", ["organization_id"])


def downgrade():
    op.drop_index("ix_agency_msgs_org", table_name="agency_discussion_messages")
    op.drop_index("ix_agency_msgs_thread", table_name="agency_discussion_messages")
    op.drop_table("agency_discussion_messages")

    op.drop_index("ix_agency_threads_last_msg", table_name="agency_discussion_threads")
    op.drop_index("ix_agency_threads_status", table_name="agency_discussion_threads")
    op.drop_index("ix_agency_threads_org", table_name="agency_discussion_threads")
    op.drop_table("agency_discussion_threads")

    op.drop_index("ix_agency_contracts_status", table_name="agency_contracts")
    op.drop_index("ix_agency_contracts_org", table_name="agency_contracts")
    op.drop_table("agency_contracts")
