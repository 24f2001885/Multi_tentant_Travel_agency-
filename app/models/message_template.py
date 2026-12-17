"""
MessageTemplate model (Milestone P17).
Supports platform defaults (organization_id = NULL) overridden by tenant-specific rows,
versioning, strict variable schema whitelisting, and Meta WhatsApp template approval tracking.
"""

from datetime import datetime, timezone
import uuid

from app.extensions import db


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
