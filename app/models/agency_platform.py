"""
Platform <-> Agency Commercial Contracts & Direct Issue Discussion Models (Milestone P27).
All tables inherit TenantScopedMixin for strict multi-tenant data isolation.
"""

from datetime import date, datetime, timezone
from decimal import Decimal
import uuid

import sqlalchemy as sa

from app.extensions import db
from app.tenancy.scoping import TenantScopedMixin


CONTRACT_STATUSES = (
    "draft",
    "pending_acceptance",
    "active",
    "superseded",
    "terminated",
    "expired",
)
BILLING_CYCLES = ("monthly", "quarterly", "annual", "custom")

THREAD_CATEGORIES = (
    "billing_dispute",
    "contract_amendment",
    "technical_issue",
    "compliance_kyc",
    "feature_request",
    "general",
)
THREAD_PRIORITIES = ("low", "normal", "high", "urgent")
THREAD_STATUSES = (
    "open",
    "awaiting_agency",
    "awaiting_platform",
    "resolved",
    "closed",
)


class AgencyContract(TenantScopedMixin, db.Model):
    """Formal commercial & billing contract between the Platform Operator and an Agency (Tenant)."""

    __tablename__ = "agency_contracts"

    id = db.Column(db.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    contract_number = db.Column(db.String(40), nullable=False, unique=True, index=True)
    title = db.Column(db.String(160), nullable=False)
    status = db.Column(db.String(24), nullable=False, default="draft", index=True)
    subscription_tier = db.Column(db.String(50), nullable=False, default="enterprise")
    billing_mode = db.Column(db.String(16), nullable=False, default="plan")
    billing_cycle = db.Column(db.String(24), nullable=False, default="monthly")
    currency = db.Column(db.String(8), nullable=False, default="INR")

    monthly_rent = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    feature_addon_fee = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    setup_fee = db.Column(db.Numeric(12, 2), nullable=False, default=Decimal("0.00"))
    monthly_quota_units = db.Column(db.Integer, nullable=False, default=10000)
    platform_commission_pct = db.Column(db.Numeric(5, 2), nullable=False, default=Decimal("2.50"))
    payment_due_day = db.Column(db.Integer, nullable=False, default=5)
    autopay_required = db.Column(db.Boolean, nullable=False, default=False)

    start_date = db.Column(db.Date, nullable=False, default=date.today)
    end_date = db.Column(db.Date, nullable=True)
    auto_renew = db.Column(db.Boolean, nullable=False, default=True)
    notice_period_days = db.Column(db.Integer, nullable=False, default=30)
    sla_uptime_pct = db.Column(db.Numeric(5, 2), nullable=False, default=Decimal("99.90"))
    commercial_terms = db.Column(db.Text, nullable=True)

    # Agency-varying identity fields + PDF signing link / signed PDF archive (P31)
    agency_legal_name = db.Column(db.String(180), nullable=True)
    agency_address = db.Column(db.String(300), nullable=True)
    agency_signatory_title = db.Column(db.String(120), nullable=True)
    signing_link_url = db.Column(db.String(500), nullable=True)
    uploaded_docx_path = db.Column(db.String(300), nullable=True)
    signed_pdf_path = db.Column(db.String(300), nullable=True)
    signed_pdf_uploaded_at = db.Column(db.DateTime(timezone=True), nullable=True)
    signed_pdf_uploaded_by = db.Column(db.String(120), nullable=True)

    created_by_platform_admin_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("platform_admins.id", ondelete="SET NULL"),
        nullable=True,
    )
    sent_for_acceptance_at = db.Column(db.DateTime(timezone=True), nullable=True)
    accepted_by_user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    accepted_by_name = db.Column(db.String(120), nullable=True)
    accepted_at = db.Column(db.DateTime(timezone=True), nullable=True)
    termination_reason = db.Column(db.Text, nullable=True)
    terminated_at = db.Column(db.DateTime(timezone=True), nullable=True)
    pdf_path = db.Column(db.String(300), nullable=True)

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
    accepted_by_user = db.relationship("User", foreign_keys=[accepted_by_user_id], lazy=True)

    __table_args__ = (
        db.CheckConstraint(
            "status IN ('draft', 'pending_acceptance', 'active', 'superseded', 'terminated', 'expired')",
            name="ck_agency_contracts_status",
        ),
        db.CheckConstraint(
            "billing_mode IN ('plan', 'prepaid', 'postpaid')",
            name="ck_agency_contracts_billing_mode",
        ),
        db.CheckConstraint(
            "billing_cycle IN ('monthly', 'quarterly', 'annual', 'custom')",
            name="ck_agency_contracts_billing_cycle",
        ),
    )

    def __repr__(self) -> str:
        return f"<AgencyContract {self.contract_number} org={self.organization_id} status={self.status}>"


class AgencyDiscussionThread(TenantScopedMixin, db.Model):
    """Two-way communication and issue-resolution thread between Platform Operator and Agency Admin."""

    __tablename__ = "agency_discussion_threads"

    id = db.Column(db.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    thread_number = db.Column(db.String(32), nullable=False, unique=True, index=True)
    subject = db.Column(db.String(180), nullable=False)
    category = db.Column(db.String(32), nullable=False, default="general")
    priority = db.Column(db.String(16), nullable=False, default="normal")
    status = db.Column(db.String(24), nullable=False, default="open", index=True)

    contract_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("agency_contracts.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    invoice_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("platform_tenant_invoices.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )

    opened_by_role = db.Column(db.String(24), nullable=False, default="tenant_admin")
    opened_by_name = db.Column(db.String(120), nullable=False)
    opened_by_email = db.Column(db.String(255), nullable=True)

    last_message_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        index=True,
    )
    resolved_at = db.Column(db.DateTime(timezone=True), nullable=True)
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
    contract = db.relationship("AgencyContract", lazy="joined")
    invoice = db.relationship("PlatformTenantInvoice", lazy="joined")
    messages = db.relationship(
        "AgencyDiscussionMessage",
        back_populates="thread",
        cascade="all, delete-orphan",
        order_by="AgencyDiscussionMessage.created_at.asc()",
        lazy="selectin",
    )

    __table_args__ = (
        db.CheckConstraint(
            "category IN ('billing_dispute', 'contract_amendment', 'technical_issue', 'compliance_kyc', 'feature_request', 'general')",
            name="ck_agency_thread_category",
        ),
        db.CheckConstraint(
            "priority IN ('low', 'normal', 'high', 'urgent')",
            name="ck_agency_thread_priority",
        ),
        db.CheckConstraint(
            "status IN ('open', 'awaiting_agency', 'awaiting_platform', 'resolved', 'closed')",
            name="ck_agency_thread_status",
        ),
    )

    def public_messages(self):
        """Returns messages visible to the agency (never exposes platform-internal notes)."""
        return [m for m in self.messages if not m.is_internal_note]

    def __repr__(self) -> str:
        return f"<AgencyDiscussionThread {self.thread_number} org={self.organization_id} status={self.status}>"


class AgencyDiscussionMessage(TenantScopedMixin, db.Model):
    """Individual reply or internal note inside a Platform <-> Agency discussion thread."""

    __tablename__ = "agency_discussion_messages"

    id = db.Column(db.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    thread_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("agency_discussion_threads.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sender_role = db.Column(db.String(24), nullable=False, default="tenant_admin")
    sender_platform_admin_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("platform_admins.id", ondelete="SET NULL"),
        nullable=True,
    )
    sender_user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    sender_name = db.Column(db.String(120), nullable=False)
    sender_email = db.Column(db.String(255), nullable=True)
    body = db.Column(db.Text, nullable=False)
    is_internal_note = db.Column(
        db.Boolean,
        nullable=False,
        default=False,
        server_default=sa.false(),
    )
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        index=True,
    )

    thread = db.relationship("AgencyDiscussionThread", back_populates="messages")

    __table_args__ = (
        db.CheckConstraint(
            "sender_role IN ('platform_admin', 'tenant_admin', 'staff', 'system')",
            name="ck_agency_msg_sender_role",
        ),
    )

    def __repr__(self) -> str:
        return f"<AgencyDiscussionMessage thread={self.thread_id} role={self.sender_role}>"
