"""P23 platform-to-tenant invoices, rental/autopay settings, and billing transactions

Revision ID: p9q0r1s2t3u4
Revises: o8p9q0r1s2t3
Create Date: 2026-12-25 11:30:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "p9q0r1s2t3u4"
down_revision = "o8p9q0r1s2t3"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "tenant_billing_accounts",
        sa.Column("monthly_rent", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
    )
    op.add_column(
        "tenant_billing_accounts",
        sa.Column("feature_usage_charge", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
    )
    op.add_column(
        "tenant_billing_accounts",
        sa.Column("autopay_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "tenant_billing_accounts",
        sa.Column("autopay_reference", sa.String(length=120), nullable=True),
    )
    op.add_column(
        "tenant_billing_accounts",
        sa.Column("payment_due_day", sa.Integer(), nullable=False, server_default="5"),
    )
    op.add_column(
        "tenant_billing_accounts",
        sa.Column("last_billed_period", sa.String(length=16), nullable=True),
    )

    op.create_table(
        "platform_tenant_invoices",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("invoice_number", sa.String(length=40), nullable=False, unique=True),
        sa.Column("billing_period", sa.String(length=16), nullable=False),
        sa.Column("billing_mode", sa.String(length=16), nullable=False, server_default="plan"),
        sa.Column("monthly_rent_amount", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("messaging_units", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("messaging_amount", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("feature_usage_amount", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("subtotal_amount", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("gst_amount", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("total_amount", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("paid_amount", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("due_amount", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
        sa.Column("autopay_deducted", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("breakdown_json", sa.JSON(), nullable=False),
        sa.Column("emailed_to", sa.String(length=255), nullable=True),
        sa.Column("emailed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("pdf_path", sa.String(length=300), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column(
            "created_by_platform_admin_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("platform_admins.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "billing_mode IN ('plan', 'prepaid', 'postpaid')",
            name="ck_platform_tenant_invoices_mode",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'autopaid', 'paid', 'partial', 'overdue', 'void')",
            name="ck_platform_tenant_invoices_status",
        ),
    )
    op.create_index("ix_platform_tenant_invoices_org", "platform_tenant_invoices", ["organization_id"])
    op.create_index("ix_platform_tenant_invoices_period", "platform_tenant_invoices", ["billing_period"])

    op.create_table(
        "platform_billing_transactions",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "invoice_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("platform_tenant_invoices.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("transaction_type", sa.String(length=32), nullable=False),
        sa.Column("payment_method", sa.String(length=32), nullable=False, server_default="autopay"),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="success"),
        sa.Column("reference_id", sa.String(length=120), nullable=True),
        sa.Column("description", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "transaction_type IN ('autopay_deduction', 'manual_payment', 'credit_topup', 'invoice_issued', 'refund_adjustment')",
            name="ck_platform_billing_txns_type",
        ),
        sa.CheckConstraint(
            "status IN ('success', 'pending', 'failed')",
            name="ck_platform_billing_txns_status",
        ),
    )
    op.create_index("ix_platform_billing_txns_org", "platform_billing_transactions", ["organization_id"])


def downgrade():
    op.drop_index("ix_platform_billing_txns_org", table_name="platform_billing_transactions")
    op.drop_table("platform_billing_transactions")
    op.drop_index("ix_platform_tenant_invoices_period", table_name="platform_tenant_invoices")
    op.drop_index("ix_platform_tenant_invoices_org", table_name="platform_tenant_invoices")
    op.drop_table("platform_tenant_invoices")

    op.drop_column("tenant_billing_accounts", "last_billed_period")
    op.drop_column("tenant_billing_accounts", "payment_due_day")
    op.drop_column("tenant_billing_accounts", "autopay_reference")
    op.drop_column("tenant_billing_accounts", "autopay_enabled")
    op.drop_column("tenant_billing_accounts", "feature_usage_charge")
    op.drop_column("tenant_billing_accounts", "monthly_rent")
