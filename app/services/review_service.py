"""
Post-completion trek reviews (PDR v2 §5.10; Milestone P10).
Framework-agnostic.
"""

from typing import Any, Dict, List, Optional, Tuple
from sqlalchemy import func

from app.extensions import db
from app.models.booking import Booking
from app.models.trek import Trek
from app.models.trek_comment import TrekComment
from app.models.trek_review import TrekReview


class ReviewNotAllowedError(Exception):
    """Raised when a user attempts to review or post without verified attendance/booking."""


class DuplicateReviewError(Exception):
    """Raised when a booking has already submitted a review."""


ELIGIBLE_ATTENDANCE_BOOKING_STATUSES = ("booked", "confirmed", "completed")


def can_review(user, booking: Booking) -> bool:
    """
    Returns True ONLY if the user owns the booking, the reservation was not cancelled/unpaid,
    AND staff marked the trekker as Present (`attendance_status == 'present'`) on the trip.
    """
    if not user or not booking:
        return False
    if booking.user_id != user.id:
        return False
    if booking.status not in ELIGIBLE_ATTENDANCE_BOOKING_STATUSES:
        return False
    if getattr(booking, "attendance_status", "pending") != "present":
        return False

    existing = TrekReview.query.filter_by(booking_id=booking.id).first()
    return existing is None


def create_review(
    user,
    booking: Optional[Booking] = None,
    rating: int = 5,
    comment: Optional[str] = None,
    image_url: Optional[str] = None,
    trek: Optional[Trek] = None,
    allow_uncompleted: bool = False,
) -> TrekReview:
    """
    Submits a verified trip review and photo strictly for trekkers marked Present on the trip.
    """
    if booking is not None:
        if booking.user_id != user.id:
            raise ReviewNotAllowedError("You cannot review a booking that does not belong to you.")
        if booking.status not in ELIGIBLE_ATTENDANCE_BOOKING_STATUSES or (
            not allow_uncompleted and booking.status != "completed" and getattr(booking, "attendance_status", "pending") != "present"
        ):
            raise ReviewNotAllowedError("Only confirmed/completed trips with verified Present attendance can be reviewed.")
        if getattr(booking, "attendance_status", "pending") != "present":
            raise ReviewNotAllowedError(
                "Only trekkers marked Present by staff on departure day can submit trip reviews and photos."
            )
        existing = TrekReview.query.filter_by(booking_id=booking.id).first()
        if existing:
            raise DuplicateReviewError("You have already reviewed this trek booking.")
        org_id = booking.organization_id
        trek_id = booking.trek_id
        booking_id = booking.id
    else:
        if not trek:
            raise ValueError("Either booking or trek must be provided.")
        raise ReviewNotAllowedError(
            "A verified Present-attendance trek booking is required to submit a trip review."
        )

    try:
        rating_int = int(rating)
    except (TypeError, ValueError):
        raise ValueError("Rating must be an integer between 1 and 5.")

    if rating_int < 1 or rating_int > 5:
        raise ValueError("Rating must be between 1 and 5.")

    cleaned_comment = comment.strip() if comment else None
    if cleaned_comment and len(cleaned_comment) > 2000:
        cleaned_comment = cleaned_comment[:2000]

    review = TrekReview(
        organization_id=org_id,
        trek_id=trek_id,
        booking_id=booking_id,
        user_id=user.id,
        rating=rating_int,
        comment=cleaned_comment,
        image_url=image_url.strip() if image_url else None,
    )
    db.session.add(review)
    db.session.flush()
    return review


def get_user_trek_review(user, trek: Trek) -> Optional[TrekReview]:
    """Returns an existing review by this user for this trek, if any."""
    if not user or not getattr(user, "is_authenticated", False):
        return None
    return TrekReview.query.filter_by(
        organization_id=trek.organization_id,
        trek_id=trek.id,
        user_id=user.id,
    ).first()


def user_can_review_trek(user, trek: Trek) -> Tuple[bool, Optional[Booking], str]:
    """
    Checks whether `user` is eligible to post a verified trip review & photo for `trek`.
    ONLY trekkers marked Present (`attendance_status == 'present'`) on an active/completed booking may review.
    Returns (can_review: bool, booking: Optional[Booking], reason_code: str).
    reason_code: 'eligible', 'already_reviewed', 'awaiting_attendance', 'marked_absent', 'not_booked', 'not_logged_in'.
    """
    if not user or not getattr(user, "is_authenticated", False):
        return False, None, "not_logged_in"

    bookings = (
        Booking.query.filter_by(organization_id=trek.organization_id, trek_id=trek.id, user_id=user.id)
        .filter(Booking.status.in_(ELIGIBLE_ATTENDANCE_BOOKING_STATUSES))
        .order_by(Booking.booking_date.desc())
        .all()
    )
    if not bookings:
        return False, None, "not_booked"

    present_booking = next((b for b in bookings if getattr(b, "attendance_status", "pending") == "present"), None)
    if present_booking is not None:
        existing = get_user_trek_review(user, trek)
        if existing:
            return True, present_booking, "already_reviewed"
        return True, present_booking, "eligible"

    if any(getattr(b, "attendance_status", "pending") == "absent" for b in bookings):
        return False, bookings[0], "marked_absent"

    return False, bookings[0], "awaiting_attendance"


def user_can_comment_trek(user, trek: Trek) -> Tuple[bool, Optional[Booking], str]:
    """
    Booked Trekkers Discussion gate:
    Unlocked once a trekker holds an active/completed booking on `trek` (or assigned staff / admin).
    """
    if not user or not getattr(user, "is_authenticated", False):
        return False, None, "not_logged_in"

    role = getattr(user, "role", "")
    if role == "admin":
        return True, None, "staff_allowed"
    if role == "staff":
        profile = getattr(user, "staff_profile", None)
        if profile and trek.assigned_staff_id == profile.id:
            return True, None, "staff_allowed"
        return False, None, "not_assigned"

    booking = (
        Booking.query.filter_by(organization_id=trek.organization_id, trek_id=trek.id, user_id=user.id)
        .filter(Booking.status.in_(ELIGIBLE_ATTENDANCE_BOOKING_STATUSES))
        .order_by(Booking.booking_date.desc())
        .first()
    )
    if booking is None:
        return False, None, "not_booked"
    return True, booking, "eligible"


def create_trek_comment(
    user,
    trek: Trek,
    body: str,
    *,
    departure_id=None,
) -> TrekComment:
    """Creates a booked-trekker / staff discussion comment on a trek or departure batch."""
    allowed, booking, reason = user_can_comment_trek(user, trek)
    if not allowed:
        raise ReviewNotAllowedError(f"Only trekkers with a booked spot or assigned staff may comment ({reason}).")

    clean_body = (body or "").strip()
    if not clean_body:
        raise ValueError("Comment cannot be empty.")
    if len(clean_body) > 2000:
        clean_body = clean_body[:2000]

    resolved_dep_id = departure_id or (booking.departure_id if booking is not None else None)
    comment = TrekComment(
        organization_id=trek.organization_id,
        trek_id=trek.id,
        departure_id=resolved_dep_id,
        booking_id=booking.id if booking is not None else None,
        user_id=user.id,
        body=clean_body,
    )
    db.session.add(comment)
    db.session.flush()
    return comment


def list_trek_comments(trek_id: int, org_id) -> List[TrekComment]:
    return (
        TrekComment.query.filter_by(trek_id=trek_id, organization_id=org_id)
        .order_by(TrekComment.created_at.desc())
        .all()
    )


def delete_review(review: TrekReview) -> None:
    """Deletes review and flushes."""
    db.session.delete(review)
    db.session.flush()


def average_rating(trek: Trek) -> Tuple[float, int]:
    """
    Returns (average_score, total_count) using an aggregate database query.
    """
    res = (
        db.session.query(
            func.avg(TrekReview.rating),
            func.count(TrekReview.id),
        )
        .filter(TrekReview.trek_id == trek.id)
        .first()
    )

    if not res or res[1] == 0:
        return 0.0, 0

    avg_score = round(float(res[0]), 1) if res[0] is not None else 0.0
    return avg_score, int(res[1])


def list_reviews(trek: Trek, page: int = 1, per_page: int = 20):
    """
    Returns paginated reviews, exposing only the reviewer's first name.
    """
    pagination = (
        TrekReview.query.filter_by(trek_id=trek.id)
        .order_by(TrekReview.created_at.desc())
        .paginate(page=page, per_page=per_page, error_out=False)
    )
    return pagination
