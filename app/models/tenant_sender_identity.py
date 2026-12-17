"""Per-tenant verified sender identities and encrypted provider credentials (P16)."""

from datetime import datetime, timezone
import uuid

import sqlalchemy as sa
from sqlalchemy import CheckConstraint, Index

from app.extensions import db
from app.tenancy.scoping import TenantScopedMixin


class TenantSenderIdentity(TenantScopedMixin, db.Model):
    __tablename__ = "tenant_sender_identities"
    __table_args__ = (
        CheckConstraint("channel IN ('email', 'sms', 'whatsapp')", name="check_sender_identity_channel"),
        CheckConstraint(
            "kind IN ('email_from', 'sms_number', 'whatsapp_phone_id', 'whatsapp_waba_id')",
            name="check_sender_identity_kind",
        ),
        CheckConstraint("status IN ('pending', 'verified', 'revoked')", name="check_sender_identity_status"),
        CheckConstraint(
            "default_category IS NULL OR default_category IN ('transactional', 'campaign', 'all')",
            name="check_sender_identity_default_category",
        ),
        Index("ix_tenant_sender_identities_lookup", "organization_id", "channel", "status"),
    )

    id = db.Column(sa.UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    channel = db.Column(db.String(15), nullable=False)
    kind = db.Column(db.String(30), nullable=False)
    value = db.Column(db.String(255), nullable=False)
    status = db.Column(db.String(20), nullable=False, default="pending")
    default_category = db.Column(db.String(20), nullable=True)
    is_default = db.Column(db.Boolean, nullable=False, default=False)
    credentials_encrypted = db.Column(db.Text, nullable=True)
    verification_token_hash = db.Column(db.String(128), nullable=True)
    verification_metadata = db.Column(sa.JSON, nullable=True)
    verified_at = db.Column(db.DateTime(timezone=True), nullable=True)
    approved_by_platform_admin_id = db.Column(
        sa.UUID(as_uuid=True),
        sa.ForeignKey("platform_admins.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    organization = db.relationship("Organization", foreign_keys="[TenantSenderIdentity.organization_id]", lazy=True)
    approved_by = db.relationship("PlatformAdmin", foreign_keys=[approved_by_platform_admin_id], lazy=True)

    def __repr__(self) -> str:
        return (
            f"<TenantSenderIdentity {self.id} org={self.organization_id} "
            f"{self.channel}/{self.kind}='{self.value}' status={self.status}>"
        )
