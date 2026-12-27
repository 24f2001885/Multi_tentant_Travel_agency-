"""
MessageTemplate model (Milestone P17).
Supports platform defaults (organization_id = NULL) overridden by tenant-specific rows,
versioning, strict variable schema whitelisting, and Meta WhatsApp template approval tracking.
"""

from datetime import datetime, timezone
import uuid

from app.extensions import db
from app.tenancy.scoping import TenantScopedMixin


TEMPLATE_REQUEST_STATUSES = ("pending", "awaiting_tenant_approval", "approved", "rejected")


class MessageTemplate(db.Model):
    __tablename__ = "message_templates"

    id = db.Column(db.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # NULL = platform-wide default; non-NULL = tenant override
    organization_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    event_key = db.Column(db.String(64), nullable=False, index=True)
    channel = db.Column(db.String(16), nullable=False)
    locale = db.Column(db.String(16), nullable=False, default="en")
    subject = db.Column(db.String(255), nullable=True)
    body = db.Column(db.Text, nullable=False)
    action_button_label = db.Column(db.String(80), nullable=True)
    action_button_url_var = db.Column(db.String(80), nullable=True)
    variable_schema = db.Column(db.JSON, nullable=False, default=list)
    version = db.Column(db.Integer, nullable=False, default=1)
    variant_label = db.Column(db.String(48), nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    # Meta WhatsApp template governance fields
    meta_template_name = db.Column(db.String(128), nullable=True)
    meta_category = db.Column(db.String(32), nullable=True)
    meta_status = db.Column(db.String(32), nullable=True)
    meta_template_id = db.Column(db.String(128), nullable=True)
    meta_rejection_reason = db.Column(db.Text, nullable=True)

    include_policy_footer = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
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
            "channel IN ('email', 'sms', 'whatsapp')",
            name="ck_message_templates_channel",
        ),
        db.CheckConstraint(
            "meta_category IS NULL OR meta_category IN ('utility', 'marketing', 'authentication')",
            name="ck_message_templates_meta_category",
        ),
        db.CheckConstraint(
            "meta_status IS NULL OR meta_status IN ('pending', 'approved', 'rejected', 'not_submitted')",
            name="ck_message_templates_meta_status",
        ),
    )

    @property
    def is_platform_default(self) -> bool:
        return self.organization_id is None

    def __repr__(self) -> str:
        scope = f"org={self.organization_id}" if self.organization_id else "platform"
        return f"<MessageTemplate {self.event_key} ({self.channel}, {scope}, v{self.version})>"


class MessageTemplateRequest(TenantScopedMixin, db.Model):
    """Tenant request to create or customize a message template, reviewed and submitted to Meta by Platform Admin."""

    __tablename__ = "message_template_requests"

    id = db.Column(db.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    requested_by_user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    event_key = db.Column(db.String(64), nullable=False, index=True)
    channel = db.Column(db.String(16), nullable=False)
    locale = db.Column(db.String(16), nullable=False, default="en")
    subject = db.Column(db.String(255), nullable=True)
    body = db.Column(db.Text, nullable=False)
    action_button_label = db.Column(db.String(80), nullable=True)
    action_button_url_var = db.Column(db.String(80), nullable=True)
    meta_template_name = db.Column(db.String(128), nullable=True)
    meta_category = db.Column(db.String(32), nullable=True)
    include_policy_footer = db.Column(db.Boolean, nullable=False, default=True)
    is_custom_event = db.Column(db.Boolean, nullable=False, default=False)
    variant_label = db.Column(db.String(48), nullable=True)
    requested_by_role = db.Column(db.String(24), nullable=False, default="tenant_admin", server_default="tenant_admin")
    status = db.Column(db.String(24), nullable=False, default="pending", index=True)
    reviewer_notes = db.Column(db.Text, nullable=True)
    approved_template_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("message_templates.id", ondelete="SET NULL"),
        nullable=True,
    )
    reviewed_by_platform_admin_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("platform_admins.id", ondelete="SET NULL"),
        nullable=True,
    )
    tenant_approved_by_user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    tenant_approved_at = db.Column(db.DateTime(timezone=True), nullable=True)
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
    approved_template = db.relationship("MessageTemplate", lazy="joined")

    __table_args__ = (
        db.CheckConstraint(
            "channel IN ('email', 'sms', 'whatsapp')",
            name="ck_message_template_requests_channel",
        ),
        db.CheckConstraint(
            "status IN ('pending', 'awaiting_tenant_approval', 'approved', 'rejected')",
            name="ck_message_template_requests_status",
        ),
    )
