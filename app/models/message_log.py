"""
MessageLog & SavedTestRecipient models (Milestone P18).
Records every outbound message dispatch with category, channel, status, retry/backoff state,
idempotency key, and per-user saved test recipients (starting empty).
"""

from datetime import datetime, timezone
import uuid

from app.extensions import db
from app.tenancy.scoping import TenantScopedMixin


MESSAGE_CATEGORIES = (
    "otp",
    "reset_link",
    "invoice",
    "campaign",
    "offer",
    "booking",
    "waitlist",
    "other",
)

MESSAGE_STATUSES = (
    "pending",
    "sent",
    "delivered",
    "failed",
    "dead_letter",
    "skipped",
    "blocked",
)


class MessageLog(TenantScopedMixin, db.Model):
    __tablename__ = "message_logs"

    id = db.Column(db.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    campaign_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("message_campaigns.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    channel = db.Column(db.String(16), nullable=False)
    category = db.Column(db.String(32), nullable=False, default="other", index=True)
    dispatch_category = db.Column(db.String(32), nullable=False, default="transactional")
    template_key = db.Column(db.String(128), nullable=False)
    recipient_address = db.Column(db.String(255), nullable=False)
    status = db.Column(db.String(32), nullable=False, default="pending", index=True)
    provider_message_id = db.Column(db.String(128), nullable=True, index=True)
    error_message = db.Column(db.Text, nullable=True)
    attempt_count = db.Column(db.Integer, nullable=False, default=1)
    max_attempts = db.Column(db.Integer, nullable=False, default=3)
    next_retry_at = db.Column(db.DateTime(timezone=True), nullable=True)
    idempotency_key = db.Column(db.String(128), nullable=True, unique=True)
    critical = db.Column(db.Boolean, nullable=False, default=False)
    payload_snapshot = db.Column(db.JSON, nullable=True)
    sender_identity_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("tenant_sender_identities.id", ondelete="SET NULL"),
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

    user = db.relationship("User", lazy="joined")
    organization = db.relationship("Organization", lazy="joined")

    __table_args__ = (
        db.CheckConstraint(
            "channel IN ('email', 'sms', 'whatsapp')",
            name="ck_message_logs_channel",
        ),
        db.CheckConstraint(
            "category IN ('otp', 'reset_link', 'invoice', 'campaign', 'offer', 'booking', 'waitlist', 'other')",
            name="ck_message_logs_category",
        ),
        db.CheckConstraint(
            "status IN ('pending', 'sent', 'delivered', 'failed', 'dead_letter', 'skipped', 'blocked')",
            name="ck_message_logs_status",
        ),
    )

    def __repr__(self) -> str:
        return f"<MessageLog {self.id} {self.channel}/{self.category} status={self.status} att={self.attempt_count}>"


class SavedTestRecipient(TenantScopedMixin, db.Model):
    __tablename__ = "saved_test_recipients"

    id = db.Column(db.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    label = db.Column(db.String(80), nullable=False)
    email = db.Column(db.String(255), nullable=True)
    mobile = db.Column(db.String(32), nullable=True)
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    user = db.relationship("User", lazy="joined")

    def __repr__(self) -> str:
        return f"<SavedTestRecipient {self.label} user={self.user_id}>"
