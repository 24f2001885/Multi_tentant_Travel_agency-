"""
TrekDeparture Service (Milestone P20).
Manages repeatable scheduled batches for a Trek plan, aggregate slot syncing,
legacy single-trek backwards compatibility, and parent-level review rollups.
"""

from datetime import datetime, time, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional
import uuid

from app.extensions import db
from app.models.booking import Booking
from app.models.trek import Trek
from app.models.trek_departure import DEPARTURE_STATUSES, TrekDeparture
from app.models.trek_review import TrekReview


class AttendanceWindowError(ValueError):
    """Raised when attendance marking is outside the admin-permitted departure-day window."""


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def ensure_default_departure(trek: Trek) -> TrekDeparture:
    """
    Returns an active/open TrekDeparture for treks created without explicit batches,
    preserving backward compatibility with legacy trek-level tests.
    """
    existing = (
        TrekDeparture.query.filter_by(trek_id=trek.id, organization_id=trek.organization_id)
        .order_by(TrekDeparture.start_date.asc())
        .first()
    )
    if existing is not None:
        return existing

    dep = TrekDeparture(
        organization_id=trek.organization_id,
        trek_id=trek.id,
        batch_label="Default Batch",
        start_date=trek.start_date,
        end_date=trek.end_date,
        total_slots=int(trek.total_slots or 0),
        available_slots=int(trek.available_slots or 0),
        price_override=None,
        status="open" if trek.status == "open" else "scheduled",
    )
    db.session.add(dep)
    db.session.flush()
    return dep


def create_departure(
    *,
    trek: Trek,
    batch_label: str,
    start_date: datetime,
    end_date: datetime,
    total_slots: int,
    price_override: Optional[Decimal] = None,
    status: str = "open",
) -> TrekDeparture:
    if status not in DEPARTURE_STATUSES:
        raise ValueError(f"Unsupported departure status: {status}")
    if total_slots < 1:
        raise ValueError("Total slots must be at least 1.")
    if end_date < start_date:
        raise ValueError("End date must be on or after start date.")

    dep = TrekDeparture(
        organization_id=trek.organization_id,
        trek_id=trek.id,
        batch_label=(batch_label or "").strip()[:120] or None,
        start_date=start_date,
        end_date=end_date,
        total_slots=int(total_slots),
        available_slots=int(total_slots),
        price_override=Decimal(str(price_override)) if price_override is not None else None,
        status=status,
    )
    db.session.add(dep)
    db.session.flush()
    sync_trek_aggregate_slots(trek)
    return dep


def sync_trek_aggregate_slots(trek: Trek) -> None:
    """Keeps parent Trek.available_slots / total_slots synchronized across active departures."""
    deps = TrekDeparture.query.filter_by(trek_id=trek.id, organization_id=trek.organization_id).all()
    if not deps:
        return
    open_deps = [d for d in deps if d.status == "open"]
    pool = open_deps if open_deps else deps
    trek.total_slots = sum(int(d.total_slots or 0) for d in pool)
    trek.available_slots = sum(int(d.available_slots or 0) for d in pool)
    db.session.flush()


def list_departures_for_trek(trek_id: int, org_id: uuid.UUID) -> List[TrekDeparture]:
    return (
        TrekDeparture.query.filter_by(trek_id=trek_id, organization_id=org_id)
        .order_by(TrekDeparture.start_date.asc())
        .all()
    )


def get_trek_review_rollup(trek_id: int, org_id: uuid.UUID) -> Dict[str, Any]:
    """Aggregates all verified reviews across all departures onto the parent Trek plan."""
    reviews = (
        TrekReview.query.filter_by(trek_id=trek_id, organization_id=org_id)
        .order_by(TrekReview.created_at.desc())
        .all()
    )
    count = len(reviews)
    avg = round(sum(int(r.rating or 0) for r in reviews) / count, 2) if count else 0.0
    return {"count": count, "average_rating": avg, "reviews": reviews}


def configure_attendance_window(
    departure: TrekDeparture,
    *,
    admin_user: Any,
    enabled: bool,
    window_start_time: Optional[time] = None,
    window_end_time: Optional[time] = None,
    now: Optional[datetime] = None,
) -> TrekDeparture:
    """
    Agency Admin permission control for a departure's check-in attendance window.
    The permitted window is strictly anchored to the departure's start_date calendar day.
    """
    if getattr(admin_user, "role", None) != "admin":
        raise AttendanceWindowError("Only the Agency Admin can permit or configure attendance windows.")

    dep_start = _ensure_utc(departure.start_date)
    dep_date = dep_start.date()
    start_t = window_start_time or time(5, 0)
    end_t = window_end_time or time(20, 0)

    win_start = datetime.combine(dep_date, start_t, tzinfo=timezone.utc)
    win_end = datetime.combine(dep_date, end_t, tzinfo=timezone.utc)
    if win_end <= win_start:
        raise AttendanceWindowError("Attendance window end time must be after start time on the departure date.")

    cur = _ensure_utc(now or datetime.now(timezone.utc))
    departure.attendance_window_enabled = bool(enabled)
    departure.attendance_window_start = win_start
    departure.attendance_window_end = win_end
    departure.attendance_permitted_by_user_id = admin_user.id
    departure.attendance_permitted_at = cur
    db.session.flush()
    return departure


def evaluate_attendance_window(
    departure: TrekDeparture,
    actor: Any = None,
    *,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """
    Verifies whether `actor` may mark attendance right now:
    1. If staff: must be assigned to the trek and possess `departures.mark_attendance`.
    2. Agency Admin must have enabled the attendance window on this departure.
    3. Current UTC date must match the trip departure's start_date calendar day.
    4. Current UTC timestamp must fall inside [attendance_window_start, attendance_window_end].
    """
    cur = _ensure_utc(now or datetime.now(timezone.utc))
    dep_date = _ensure_utc(departure.start_date).date()

    if actor is not None:
        role = getattr(actor, "role", "")
        if role == "staff":
            profile = getattr(actor, "staff_profile", None)
            if not profile or not departure.trek or departure.trek.assigned_staff_id != profile.id:
                return {
                    "allowed": False,
                    "state": "not_assigned",
                    "reason": "Only staff assigned to this trek can mark departure attendance.",
                    "dep_date": dep_date,
                }
            if not actor.has_capability("departures.mark_attendance"):
                return {
                    "allowed": False,
                    "state": "no_capability",
                    "reason": "Agency Admin permission (`departures.mark_attendance`) is required to mark attendance.",
                    "dep_date": dep_date,
                }
        elif role != "admin":
            return {
                "allowed": False,
                "state": "forbidden",
                "reason": "Only authorized agency staff or admin can mark attendance.",
                "dep_date": dep_date,
            }

    if not getattr(departure, "attendance_window_enabled", False):
        return {
            "allowed": False,
            "state": "not_permitted",
            "reason": f"Attendance window has not been enabled by Agency Admin for departure {dep_date.isoformat()}.",
            "dep_date": dep_date,
        }

    if not departure.attendance_window_start or not departure.attendance_window_end:
        return {
            "allowed": False,
            "state": "not_permitted",
            "reason": "Attendance check-in hours have not been configured by Agency Admin yet.",
            "dep_date": dep_date,
        }

    win_start = _ensure_utc(departure.attendance_window_start)
    win_end = _ensure_utc(departure.attendance_window_end)

    if cur.date() != dep_date:
        return {
            "allowed": False,
            "state": "not_departure_day",
            "reason": (
                f"Attendance can only be marked on the departure date ({dep_date.isoformat()}); "
                f"today is {cur.date().isoformat()}."
            ),
            "dep_date": dep_date,
            "window_start": win_start,
            "window_end": win_end,
        }

    if cur < win_start:
        return {
            "allowed": False,
            "state": "before_window",
            "reason": (
                f"Attendance window opens at {win_start.strftime('%H:%M UTC')} on {dep_date.isoformat()}."
            ),
            "dep_date": dep_date,
            "window_start": win_start,
            "window_end": win_end,
        }

    if cur > win_end:
        return {
            "allowed": False,
            "state": "after_window",
            "reason": (
                f"Attendance window closed at {win_end.strftime('%H:%M UTC')} on {dep_date.isoformat()}."
            ),
            "dep_date": dep_date,
            "window_start": win_start,
            "window_end": win_end,
        }

    return {
        "allowed": True,
        "state": "open",
        "reason": f"Attendance window is open until {win_end.strftime('%H:%M UTC')} on {dep_date.isoformat()}.",
        "dep_date": dep_date,
        "window_start": win_start,
        "window_end": win_end,
    }


def list_departure_bookings(departure_id: uuid.UUID, org_id: uuid.UUID) -> List[Booking]:
    return (
        Booking.query.filter(
            Booking.organization_id == org_id,
            Booking.departure_id == departure_id,
            Booking.status.in_(("booked", "confirmed", "completed")),
        )
        .order_by(Booking.id.asc())
        .all()
    )


def get_departure_attendance_summary(departure_id: uuid.UUID, org_id: uuid.UUID) -> Dict[str, int]:
    rows = list_departure_bookings(departure_id, org_id)
    return {
        "total": len(rows),
        "present": sum(1 for b in rows if b.attendance_status == "present"),
        "absent": sum(1 for b in rows if b.attendance_status == "absent"),
        "pending": sum(1 for b in rows if (b.attendance_status or "pending") == "pending"),
    }


def mark_departure_attendance(
    departure: TrekDeparture,
    *,
    booking_id: int,
    attendance_status: str,
    actor: Any,
    note: Optional[str] = None,
    now: Optional[datetime] = None,
) -> Booking:
    """Marks a departure booking present/absent/pending strictly inside the admin-permitted window."""
    clean_status = (attendance_status or "").strip().lower()
    if clean_status not in ("present", "absent", "pending"):
        raise ValueError(f"Unsupported attendance status: '{attendance_status}'.")

    check = evaluate_attendance_window(departure, actor=actor, now=now)
    if not check["allowed"]:
        raise AttendanceWindowError(check["reason"])

    booking = Booking.query.filter_by(
        id=booking_id,
        departure_id=departure.id,
        organization_id=departure.organization_id,
    ).first()
    if booking is None:
        raise ValueError("Booking does not belong to this departure batch.")
    if booking.status not in ("booked", "confirmed", "completed"):
        raise ValueError(
            f"Only confirmed/booked or completed reservations can be marked for attendance (status={booking.status})."
        )

    cur = _ensure_utc(now or datetime.now(timezone.utc))
    booking.attendance_status = clean_status
    booking.attendance_marked_at = cur
    booking.attendance_marked_by_user_id = actor.id
    if note is not None:
        booking.attendance_note = note.strip()[:255] or None
    db.session.flush()
    return booking
