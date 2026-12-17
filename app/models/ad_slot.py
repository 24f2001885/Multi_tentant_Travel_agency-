"""
AdSlot model (Milestone P22).
Supports content-page ad slots (header, sidebar, in_feed, footer) across
house_promo, sponsored_trek, and ad_network sources.
"""

from datetime import datetime, timezone
import uuid

from app.extensions import db
from app.tenancy.scoping import TenantScopedMixin


AD_PLACEMENTS = ("header", "sidebar", "in_feed", "footer")
AD_SOURCE_TYPES = ("house_promo", "sponsored_trek", "ad_network")
AD_PAGE_SCOPES = ("browse", "trek_detail", "all_content")


class AdSlot(TenantScopedMixin, db.Model):
    __tablename__ = "ad_slots"

    id = db.Column(db.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    placement = db.Column(db.String(20), nullable=False, default="in_feed")
    source_type = db.Column(db.String(24), nullable=False, default="house_promo")
    page_scope = db.Column(db.String(24), nullable=False, default="all_content")
    title = db.Column(db.String(160), nullable=False)
    body = db.Column(db.String(320), nullable=True)
    cta_label = db.Column(db.String(60), nullable=True)
    target_url = db.Column(db.String(500), nullable=True)
    image_url = db.Column(db.String(500), nullable=True)
    sponsored_trek_id = db.Column(
        db.Integer,
        db.ForeignKey("treks.id", ondelete="SET NULL"),
        nullable=True,
    )
    ad_network_unit_id = db.Column(db.String(128), nullable=True)
    priority = db.Column(db.Integer, nullable=False, default=10)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    sponsored_trek = db.relationship("Trek", lazy="joined")

    __table_args__ = (
        db.CheckConstraint(
            "placement IN ('header', 'sidebar', 'in_feed', 'footer')",
            name="ck_ad_slots_placement",
        ),
        db.CheckConstraint(
            "source_type IN ('house_promo', 'sponsored_trek', 'ad_network')",
            name="ck_ad_slots_source",
        ),
        db.CheckConstraint(
            "page_scope IN ('browse', 'trek_detail', 'all_content')",
            name="ck_ad_slots_page_scope",
        ),
    )
