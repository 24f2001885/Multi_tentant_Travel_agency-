"""
TrekDeparture model (Milestone P20).
Splits repeatable departure instances (dates, slot pools, price override, status)
from the reusable Trek plan (title, location, itinerary days, description, reviews).
"""

from datetime import datetime, timezone
from decimal import Decimal
import uuid

from app.extensions import db
from app.tenancy.scoping import TenantScopedMixin


DEPARTURE_STATUSES = ("scheduled", "open", "closed", "completed", "cancelled")


class TrekDeparture(TenantScopedMixin, db.Model):
    __tablename__ = "trek_departures"

    id = db.Column(db.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    trek_id = db.Column(
        db.Integer,
        db.ForeignKey("treks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    batch_label = db.Column(db.String(120), nullable=True)
    start_date = db.Column(db.DateTime(timezone=True), nullable=False)
    end_date = db.Column(db.DateTime(timezone=True), nullable=False)
    total_slots = db.Column(db.Integer, nullable=False, default=10)
    available_slots = db.Column(db.Integer, nullable=False, default=10)
    price_override = db.Column(db.Numeric(10, 2), nullable=True)
    status = db.Column(db.String(20), nullable=False, default="open", index=True)
    attendance_window_enabled = db.Column(db.Boolean, nullable=False, default=False)
    attendance_window_start = db.Column(db.DateTime(timezone=True), nullable=True)
    attendance_window_end = db.Column(db.DateTime(timezone=True), nullable=True)
    attendance_permitted_by_user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    attendance_permitted_at = db.Column(db.DateTime(timezone=True), nullable=True)
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    trek = db.relationship(
        "Trek",
        backref=db.backref("departures", lazy=True, cascade="all, delete-orphan"),
        lazy="select",
    )

    __table_args__ = (
        db.CheckConstraint(
            "status IN ('scheduled', 'open', 'closed', 'completed', 'cancelled')",
            name="ck_trek_departures_status",
        ),
        db.CheckConstraint("total_slots >= 0", name="ck_trek_departures_total_slots"),
        db.CheckConstraint(
            "available_slots >= 0 AND available_slots <= total_slots",
            name="ck_trek_departures_avail_slots",
        ),
    )

    @property
    def effective_price(self) -> Decimal:
        if self.price_override is not None:
            return Decimal(str(self.price_override))
        if self.trek is not None and self.trek.price is not None:
            return Decimal(str(self.trek.price))
        return Decimal("0.00")

    def __repr__(self) -> str:
        return f"<TrekDeparture {self.id} trek={self.trek_id} avail={self.available_slots}/{self.total_slots} ({self.status})>"
