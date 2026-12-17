"""
TrekDeparture Service (Milestone P20).
Manages repeatable scheduled batches for a Trek plan, aggregate slot syncing,
legacy single-trek backwards compatibility, and parent-level review rollups.
"""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Optional
import uuid

from app.extensions import db
from app.models.trek import Trek
from app.models.trek_departure import DEPARTURE_STATUSES, TrekDeparture
from app.models.trek_review import TrekReview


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
