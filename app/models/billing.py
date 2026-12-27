"""
Billing, Usage Metering, Daily Rollups, Channel Pricing, and Messaging API Keys (Milestone P19).
"""

from datetime import date, datetime, timezone
from decimal import Decimal
import uuid

import sqlalchemy as sa

from app.extensions import db
from app.tenancy.scoping import TenantScopedMixin


BILLING_MODES = ("plan", "prepaid", "postpaid")
ORIGINATING_SYSTEMS = ("app", "campaign", "api_client")
PLATFORM_INVOICE_STATUSES = ("pending", "autopaid", "paid", "partial", "overdue", "void")
PLATFORM_TXN_TYPES = ("autopay_deduction", "manual_payment", "credit_topup", "invoice_issued", "refund_adjustment")
PLATFORM_TXN_STATUSES = ("success", "pending", "failed")


class ChannelPricing(db.Model):
    __tablename__ = "channel_pricing"

    id = db.Column(db.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    channel = db.Column(db.String(16), nullable=False)
    category = db.Column(db.String(32), nullable=True)  # NULL = applies to all categories on channel
    unit_cost = db.Column(db.Numeric(10, 4), nullable=False, default=Decimal("0.0000"))
    currency = db.Column(db.String(8), nullable=False, default="INR")
    effective_from = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    __table_args__ = (
        db.CheckConstraint("channel IN ('email', 'sms', 'whatsapp')", name="ck_channel_pricing_channel"),
    )


class TenantBillingAccount(TenantScopedMixin, db.Model):
    __tablename__ = "tenant_billing_accounts"

    id = db.Column(db.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    billing_mode = db.Column(db.String(16), nullable=False, default="postpaid")
    credit_balance = db.Column(db.Numeric(12, 4), nullable=False, default=Decimal("0.0000"))
    monthly_quota_units = db.Column(db.Integer, nullable=False, default=10000)
    monthly_rent = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0.00"), server_default="0.00")
    feature_usage_charge = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0.00"), server_default="0.00")
    autopay_enabled = db.Column(db.Boolean, nullable=False, default=False, server_default=sa.false())
    autopay_reference = db.Column(db.String(120), nullable=True)
    payment_due_day = db.Column(db.Integer, nullable=False, default=5, server_default="5")
    last_billed_period = db.Column(db.String(16), nullable=True)
    alert_threshold_pct = db.Column(db.Integer, nullable=False, default=80)
    alert_sent_at = db.Column(db.DateTime(timezone=True), nullable=True)
    is_suspended = db.Column(db.Boolean, nullable=False, default=False)
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    organization = db.relationship("Organization", lazy="joined")

    __table_args__ = (
        db.CheckConstraint("billing_mode IN ('plan', 'prepaid', 'postpaid')", name="ck_billing_mode"),
    )


class TenantApiKey(TenantScopedMixin, db.Model):
    __tablename__ = "tenant_api_keys"

    id = db.Column(db.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = db.Column(db.String(80), nullable=False)
    key_prefix = db.Column(db.String(16), nullable=False)
    key_hash = db.Column(db.String(128), nullable=False, unique=True, index=True)
    scopes = db.Column(db.JSON, nullable=False, default=list)
    rate_limit_per_min = db.Column(db.Integer, nullable=False, default=60)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    last_used_at = db.Column(db.DateTime(timezone=True), nullable=True)
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )


class UsageEvent(TenantScopedMixin, db.Model):
    __tablename__ = "usage_events"

    id = db.Column(db.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    channel = db.Column(db.String(16), nullable=False)
    category = db.Column(db.String(32), nullable=False, default="other")
    dispatch_category = db.Column(db.String(32), nullable=False, default="transactional")
    originating_system = db.Column(db.String(32), nullable=False, default="app", index=True)
    api_key_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("tenant_api_keys.id", ondelete="SET NULL"),
        nullable=True,
    )
    message_log_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("message_logs.id", ondelete="SET NULL"),
        nullable=True,
    )
    units = db.Column(db.Integer, nullable=False, default=1)
    unit_cost = db.Column(db.Numeric(10, 4), nullable=False, default=Decimal("0.0000"))
    total_cost = db.Column(db.Numeric(12, 4), nullable=False, default=Decimal("0.0000"))
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        index=True,
    )

    __table_args__ = (
        db.CheckConstraint("channel IN ('email', 'sms', 'whatsapp')", name="ck_usage_events_channel"),
        db.CheckConstraint("originating_system IN ('app', 'campaign', 'api_client')", name="ck_usage_events_system"),
    )


class DailyUsageRollup(TenantScopedMixin, db.Model):
    __tablename__ = "daily_usage_rollups"

    id = db.Column(db.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    rollup_date = db.Column(db.Date, nullable=False, index=True)
    channel = db.Column(db.String(16), nullable=False)
    originating_system = db.Column(db.String(32), nullable=False)
    total_units = db.Column(db.Integer, nullable=False, default=0)
    total_cost = db.Column(db.Numeric(12, 4), nullable=False, default=Decimal("0.0000"))
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        db.UniqueConstraint(
            "organization_id",
            "rollup_date",
            "channel",
            "originating_system",
            name="uq_daily_usage_rollup",
        ),
    )


class PlatformTenantInvoice(TenantScopedMixin, db.Model):
    """Monthly Platform-to-Tenant invoice combining fixed rent, messaging usage, and feature usage charges."""

    __tablename__ = "platform_tenant_invoices"

    id = db.Column(db.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    invoice_number = db.Column(db.String(40), nullable=False, unique=True, index=True)
    billing_period = db.Column(db.String(16), nullable=False, index=True)
    billing_mode = db.Column(db.String(16), nullable=False, default="plan")
    monthly_rent_amount = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    messaging_units = db.Column(db.Integer, nullable=False, default=0)
    messaging_amount = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    feature_usage_amount = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    subtotal_amount = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    gst_amount = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    total_amount = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    paid_amount = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    due_amount = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    due_date = db.Column(db.Date, nullable=False, default=date.today)
    status = db.Column(db.String(24), nullable=False, default="pending", index=True)
    autopay_deducted = db.Column(db.Boolean, nullable=False, default=False)
    breakdown_json = db.Column(db.JSON, nullable=False, default=dict)
    emailed_to = db.Column(db.String(255), nullable=True)
    emailed_at = db.Column(db.DateTime(timezone=True), nullable=True)
    pdf_path = db.Column(db.String(300), nullable=True)
    notes = db.Column(db.Text, nullable=True)
    created_by_platform_admin_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("platform_admins.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        index=True,
    )
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    organization = db.relationship("Organization", lazy="joined")

    __table_args__ = (
        db.CheckConstraint(
            "billing_mode IN ('plan', 'prepaid', 'postpaid')",
            name="ck_platform_tenant_invoices_mode",
        ),
        db.CheckConstraint(
            "status IN ('pending', 'autopaid', 'paid', 'partial', 'overdue', 'void')",
            name="ck_platform_tenant_invoices_status",
        ),
    )


class PlatformBillingTransaction(TenantScopedMixin, db.Model):
    """Immutable ledger of autopay deductions, payments, credit top-ups, and invoices between platform and tenant."""

    __tablename__ = "platform_billing_transactions"

    id = db.Column(db.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    invoice_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("platform_tenant_invoices.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    transaction_type = db.Column(db.String(32), nullable=False)
    payment_method = db.Column(db.String(32), nullable=False, default="autopay")
    amount = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    status = db.Column(db.String(24), nullable=False, default="success")
    reference_id = db.Column(db.String(120), nullable=True)
    description = db.Column(db.String(255), nullable=False)
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        index=True,
    )

    organization = db.relationship("Organization", lazy="joined")
    invoice = db.relationship("PlatformTenantInvoice", lazy="joined")

    __table_args__ = (
        db.CheckConstraint(
            "transaction_type IN ('autopay_deduction', 'manual_payment', 'credit_topup', 'invoice_issued', 'refund_adjustment')",
            name="ck_platform_billing_txns_type",
        ),
        db.CheckConstraint(
            "status IN ('success', 'pending', 'failed')",
            name="ck_platform_billing_txns_status",
        ),
    )


class PlatformSetting(db.Model):
    """Dynamic platform-wide operational, billing, tax, and upload limit settings stored in DB."""

    __tablename__ = "platform_settings"

    id = db.Column(db.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    key = db.Column(db.String(80), nullable=False, unique=True, index=True)
    value = db.Column(db.String(255), nullable=False, default="")
    value_type = db.Column(db.String(24), nullable=False, default="string")
    description = db.Column(db.String(255), nullable=True)
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class SubscriptionPlanConfig(db.Model):
    """DB-driven SaaS subscription plan tiers, monthly rental pricing, default quotas, and feature bundles."""

    __tablename__ = "subscription_plan_configs"

    id = db.Column(db.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    tier_key = db.Column(db.String(50), nullable=False, unique=True, index=True)
    name = db.Column(db.String(80), nullable=False)
    badge_color = db.Column(db.String(32), nullable=False, default="secondary")
    description = db.Column(db.String(255), nullable=False, default="")
    monthly_rent = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    default_monthly_quota_units = db.Column(db.Integer, nullable=False, default=10000)
    default_features = db.Column(db.JSON, nullable=False, default=list)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )


class TenantPlatformSetting(TenantScopedMixin, db.Model):
    """Per-tenant override for PlatformSetting parameters (tax, commission, quota, upload limits)."""

    __tablename__ = "tenant_platform_settings"

    id = db.Column(db.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    key = db.Column(db.String(80), nullable=False, index=True)
    value = db.Column(db.String(255), nullable=False, default="")
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    organization = db.relationship("Organization", lazy="joined")

    __table_args__ = (
        db.UniqueConstraint("organization_id", "key", name="uq_tenant_platform_setting_org_key"),
    )
