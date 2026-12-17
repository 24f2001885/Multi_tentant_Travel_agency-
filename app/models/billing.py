"""
Billing, Usage Metering, Daily Rollups, Channel Pricing, and Messaging API Keys (Milestone P19).
"""

from datetime import datetime, timezone
from decimal import Decimal
import uuid

from app.extensions import db
from app.tenancy.scoping import TenantScopedMixin


BILLING_MODES = ("plan", "prepaid", "postpaid")
ORIGINATING_SYSTEMS = ("app", "campaign", "api_client")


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
