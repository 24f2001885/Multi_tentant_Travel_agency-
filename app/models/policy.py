"""
Versioned Policy & PolicyAcceptance models (Milestone P17).
Generalizes legal terms, privacy, refund, cancellation, and safety waiver policies
with platform defaults (organization_id = NULL) and tenant overrides.
"""

from datetime import datetime, timezone
import uuid

from app.extensions import db
from app.tenancy.scoping import TenantScopedMixin


POLICY_TYPES = ("terms", "privacy", "refund", "cancellation", "safety_waiver")


class Policy(db.Model):
    __tablename__ = "policies"

    id = db.Column(db.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    organization_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    policy_type = db.Column(db.String(32), nullable=False, index=True)
    title = db.Column(db.String(200), nullable=False)
    body = db.Column(db.Text, nullable=False)
    version = db.Column(db.Integer, nullable=False, default=1)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    published_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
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
            "policy_type IN ('terms', 'privacy', 'refund', 'cancellation', 'safety_waiver')",
            name="ck_policies_policy_type",
        ),
    )

    @property
    def is_platform_default(self) -> bool:
        return self.organization_id is None

    def __repr__(self) -> str:
        scope = f"org={self.organization_id}" if self.organization_id else "platform"
        return f"<Policy {self.policy_type} v{self.version} ({scope})>"


class PolicyAcceptance(TenantScopedMixin, db.Model):
    __tablename__ = "policy_acceptances"

    id = db.Column(db.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    policy_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("policies.id", ondelete="SET NULL"),
        nullable=True,
    )
    policy_type = db.Column(db.String(32), nullable=False)
    policy_version = db.Column(db.Integer, nullable=False, default=1)
    accepted_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    ip_address = db.Column(db.String(64), nullable=True)
    user_agent = db.Column(db.String(255), nullable=True)
    source = db.Column(db.String(64), nullable=False, default="registration")

    user = db.relationship("User", lazy="joined")
    policy = db.relationship("Policy", lazy="joined")

    __table_args__ = (
        db.CheckConstraint(
            "policy_type IN ('terms', 'privacy', 'refund', 'cancellation', 'safety_waiver')",
            name="ck_policy_acceptances_policy_type",
        ),
    )

    def __repr__(self) -> str:
        return f"<PolicyAcceptance user={self.user_id} {self.policy_type} v{self.policy_version}>"
