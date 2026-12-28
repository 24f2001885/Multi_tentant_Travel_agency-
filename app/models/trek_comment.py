"""
The `trek_comments` table — booked-trekker & guide coordination comments on a trek / departure batch (Milestone P32).
Unlocked as soon as a trekker holds an active/completed booking on the trek (or assigned staff/admin).
Distinct from `TrekReview`, which strictly requires verified Present attendance on the trip.
Inherits TenantScopedMixin.
"""

from datetime import datetime, timezone
import uuid
import sqlalchemy as sa

from app.extensions import db
from app.tenancy.scoping import TenantScopedMixin


class TrekComment(TenantScopedMixin, db.Model):
    __tablename__ = "trek_comments"

    id = db.Column(sa.UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    trek_id = db.Column(
        db.Integer,
        db.ForeignKey("treks.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    departure_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("trek_departures.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    booking_id = db.Column(
        db.Integer,
        db.ForeignKey("bookings.id", ondelete="SET NULL"),
        nullable=True,
    )
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    body = db.Column(db.Text, nullable=False)
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        db.Index("ix_trek_comments_trek_created", "trek_id", "created_at"),
    )

    trek = db.relationship("Trek", lazy=True)
    departure = db.relationship("TrekDeparture", lazy=True)
    booking = db.relationship("Booking", lazy=True)
    user = db.relationship("User", lazy=True)

    def __repr__(self) -> str:
        return f"<TrekComment {self.id} trek={self.trek_id} user={self.user_id}>"
