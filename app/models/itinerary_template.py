"""
Itinerary Template Library, Marketplace Purchases, and Custom Template Requests (Milestone P20).
"""

from datetime import datetime, timezone
from decimal import Decimal
import uuid

import sqlalchemy as sa

from app.extensions import db
from app.tenancy.scoping import TenantScopedMixin


TEMPLATE_CATEGORIES = ("high_altitude", "weekend", "beginner", "expedition", "custom")
ITINERARY_VIEW_STYLES = ("accordion", "timeline", "magazine", "pdf_brochure", "custom_pdf")


class ItineraryTemplate(db.Model):
    __tablename__ = "itinerary_templates"

    id = db.Column(db.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # NULL = platform curated/marketplace template; non-NULL = delivered/private tenant template
    organization_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    title = db.Column(db.String(180), nullable=False)
    slug = db.Column(db.String(120), nullable=False, index=True)
    category = db.Column(db.String(32), nullable=False, default="high_altitude")
    difficulty = db.Column(db.String(32), nullable=False, default="moderate")
    duration_days = db.Column(db.Integer, nullable=False, default=1)
    summary = db.Column(db.Text, nullable=True)
    layout_style = db.Column(db.String(64), nullable=False, default="accordion", server_default="accordion")
    style_notes = db.Column(db.Text, nullable=True)
    days_payload = db.Column(db.JSON, nullable=False, default=list)
    is_premium = db.Column(db.Boolean, nullable=False, default=False)
    price = db.Column(db.Numeric(10, 2), nullable=False, default=Decimal("0.00"))
    is_published = db.Column(db.Boolean, nullable=False, default=True)
    is_archived = db.Column(db.Boolean, nullable=False, default=False, server_default=sa.false())
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        db.CheckConstraint(
            "category IN ('high_altitude', 'weekend', 'beginner', 'expedition', 'custom')",
            name="ck_itinerary_templates_category",
        ),
    )


class TemplatePurchase(TenantScopedMixin, db.Model):
    __tablename__ = "template_purchases"

    id = db.Column(db.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    template_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("itinerary_templates.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    buyer_user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    razorpay_order_id = db.Column(db.String(128), nullable=True, unique=True)
    razorpay_payment_id = db.Column(db.String(128), nullable=True)
    amount = db.Column(db.Numeric(10, 2), nullable=False, default=Decimal("0.00"))
    status = db.Column(db.String(20), nullable=False, default="initiated")
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    paid_at = db.Column(db.DateTime(timezone=True), nullable=True)

    template = db.relationship("ItineraryTemplate", lazy="joined")

    __table_args__ = (
        db.CheckConstraint(
            "status IN ('initiated', 'paid', 'failed')",
            name="ck_template_purchases_status",
        ),
    )


class CustomTemplateRequest(TenantScopedMixin, db.Model):
    __tablename__ = "custom_template_requests"

    id = db.Column(db.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    requester_user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    title = db.Column(db.String(180), nullable=False)
    brief = db.Column(db.Text, nullable=False)
    duration_days = db.Column(db.Integer, nullable=False, default=3)
    preferred_layout = db.Column(db.String(64), nullable=False, default="custom_pdf", server_default="custom_pdf")
    reference_pdf_path = db.Column(db.String(300), nullable=True)
    delivered_layout_style = db.Column(db.String(64), nullable=True)
    quoted_price = db.Column(db.Numeric(10, 2), nullable=True)
    status = db.Column(db.String(24), nullable=False, default="requested")
    razorpay_order_id = db.Column(db.String(128), nullable=True)
    delivered_template_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("itinerary_templates.id", ondelete="SET NULL"),
        nullable=True,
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
    delivered_template = db.relationship("ItineraryTemplate", lazy="joined")

    __table_args__ = (
        db.CheckConstraint(
            "status IN ('requested', 'quoted', 'paid', 'delivered', 'rejected')",
            name="ck_custom_template_requests_status",
        ),
    )
