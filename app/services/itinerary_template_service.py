"""
Itinerary Template Library, Copy-on-Apply Cloning, Paid Marketplace Purchases,
and Custom Template Fulfillment Service (Milestone P20).
"""

from datetime import datetime, timezone
from decimal import Decimal
import re
from typing import Any, Dict, List, Optional
import uuid

from app.extensions import db
from app.models.itinerary_template import (
    TEMPLATE_CATEGORIES,
    CustomTemplateRequest,
    ItineraryTemplate,
    TemplatePurchase,
)
from app.models.trek import Trek
from app.models.trek_itinerary_day import TrekItineraryDay


CURATED_STARTER_TEMPLATES: List[Dict[str, Any]] = [
    {
        "title": "Weekend Valley Trail (2 Days)",
        "slug": "weekend-valley-trail-2d",
        "category": "weekend",
        "difficulty": "easy",
        "duration_days": 2,
        "summary": "Classic 2-day forest & meadow ascent ideal for weekend batches.",
        "is_premium": False,
        "price": Decimal("0.00"),
        "days_payload": [
            {"day_number": 1, "title": "Basecamp to Meadow Ridge", "description": "Moderate forest ascent to ridge camp.", "distance_km": 6.5, "altitude_m": 2650, "meals": "Lunch, Dinner", "accommodation": "Alpine Tents"},
            {"day_number": 2, "title": "Sunrise Point & Descent", "description": "Early ridge viewpoint walk and return to trailhead.", "distance_km": 7.0, "altitude_m": 2850, "meals": "Breakfast, Lunch", "accommodation": "N/A"},
        ],
    },
    {
        "title": "Beginner Forest Ridge (3 Days)",
        "slug": "beginner-forest-ridge-3d",
        "category": "beginner",
        "difficulty": "easy",
        "duration_days": 3,
        "summary": "Gentle acclimatization profile crafted for first-time Himalayan trekkers.",
        "is_premium": False,
        "price": Decimal("0.00"),
        "days_payload": [
            {"day_number": 1, "title": "Arrival & Orientation Walk", "description": "Gear check and short warm-up hike.", "distance_km": 3.0, "altitude_m": 2100, "meals": "Dinner", "accommodation": "Guesthouse"},
            {"day_number": 2, "title": "Pine Forest Camp", "description": "Gradual climb through cedar groves.", "distance_km": 6.0, "altitude_m": 2700, "meals": "All Meals", "accommodation": "Tents"},
            {"day_number": 3, "title": "Loop Descent", "description": "Scenic valley loop descent back to base.", "distance_km": 7.5, "altitude_m": 2100, "meals": "Breakfast, Lunch", "accommodation": "N/A"},
        ],
    },
    {
        "title": "High-Altitude Summit Circuit (6 Days)",
        "slug": "high-altitude-summit-6d",
        "category": "high_altitude",
        "difficulty": "challenging",
        "duration_days": 6,
        "summary": "Includes dedicated rest/acclimatization day and high-pass summit push.",
        "is_premium": True,
        "price": Decimal("1499.00"),
        "days_payload": [
            {"day_number": 1, "title": "Trailhead Arrival (2,400m)", "description": "Briefing & pulse-ox baseline.", "distance_km": 2.0, "altitude_m": 2400, "meals": "Dinner", "accommodation": "Homestay"},
            {"day_number": 2, "title": "River Valley Camp (3,100m)", "description": "Steady ascent along glacier stream.", "distance_km": 9.0, "altitude_m": 3100, "meals": "All Meals", "accommodation": "Dome Tents"},
            {"day_number": 3, "title": "Acclimatization & High Camp Hike (3,600m)", "description": "Climb high, sleep low protocol.", "distance_km": 5.0, "altitude_m": 3600, "meals": "All Meals", "accommodation": "Dome Tents"},
            {"day_number": 4, "title": "Summit Saddle Camp (4,050m)", "description": "Moraine traverse to advance camp.", "distance_km": 7.0, "altitude_m": 4050, "meals": "All Meals", "accommodation": "Expedition Tents"},
            {"day_number": 5, "title": "Summit Pass Crossing (4,650m)", "description": "Pre-dawn alpine push and descent.", "distance_km": 12.0, "altitude_m": 4650, "meals": "All Meals", "accommodation": "Dome Tents"},
            {"day_number": 6, "title": "Exit Trailhead", "description": "Descend to roadhead debriefing.", "distance_km": 10.0, "altitude_m": 2400, "meals": "Breakfast, Lunch", "accommodation": "N/A"},
        ],
    },
]


def _slugify(title: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (title or "").strip().lower()).strip("-")
    return f"{s[:90]}-{uuid.uuid4().hex[:6]}" if s else uuid.uuid4().hex[:10]


def ensure_curated_templates() -> int:
    """Idempotently seeds curated free & premium platform itinerary templates."""
    created = 0
    for item in CURATED_STARTER_TEMPLATES:
        exists = ItineraryTemplate.query.filter(
            ItineraryTemplate.organization_id.is_(None),
            ItineraryTemplate.slug == item["slug"],
        ).first()
        if exists is None:
            tpl = ItineraryTemplate(
                organization_id=None,
                title=item["title"],
                slug=item["slug"],
                category=item["category"],
                difficulty=item["difficulty"],
                duration_days=item["duration_days"],
                summary=item["summary"],
                days_payload=list(item["days_payload"]),
                is_premium=bool(item["is_premium"]),
                price=Decimal(str(item["price"])),
                is_published=True,
            )
            db.session.add(tpl)
            created += 1
    if created:
        db.session.commit()
    return created


def list_library_for_org(org_id: uuid.UUID) -> List[Dict[str, Any]]:
    """Lists platform curated templates + tenant's delivered custom templates with entitlement flags."""
    ensure_curated_templates()
    templates = (
        ItineraryTemplate.query.filter(
            (ItineraryTemplate.organization_id == org_id) | ItineraryTemplate.organization_id.is_(None),
            ItineraryTemplate.is_published.is_(True),
        )
        .order_by(ItineraryTemplate.is_premium.asc(), ItineraryTemplate.duration_days.asc())
        .all()
    )
    paid_ids = {
        p.template_id
        for p in TemplatePurchase.query.filter_by(organization_id=org_id, status="paid").all()
    }
    rows: List[Dict[str, Any]] = []
    for tpl in templates:
        owned = (
            (not tpl.is_premium)
            or (tpl.organization_id == org_id)
            or (tpl.id in paid_ids)
        )
        rows.append({"template": tpl, "is_unlocked": owned})
    return rows


def has_template_access(org_id: uuid.UUID, tpl: ItineraryTemplate) -> bool:
    if tpl.organization_id is not None and tpl.organization_id != org_id:
        return False
    if not tpl.is_premium or tpl.organization_id == org_id:
        return True
    paid = TemplatePurchase.query.filter_by(
        organization_id=org_id,
        template_id=tpl.id,
        status="paid",
    ).first()
    return paid is not None


def apply_template_to_trek(
    *,
    trek: Trek,
    template: ItineraryTemplate,
    org_id: uuid.UUID,
    replace_existing: bool = True,
) -> List[TrekItineraryDay]:
    """
    Copies template.days_payload into TrekItineraryDay rows on the target trek.
    Strictly copies values (no FK link) so subsequent edits to the template never alter live treks.
    """
    if trek.organization_id != org_id:
        raise ValueError("Trek does not belong to organization.")
    if not has_template_access(org_id, template):
        raise PermissionError("Purchase required to apply this premium itinerary template.")

    if replace_existing:
        TrekItineraryDay.query.filter_by(trek_id=trek.id, organization_id=org_id).delete()
        db.session.flush()

    created_days: List[TrekItineraryDay] = []
    for idx, day_data in enumerate(template.days_payload or [], start=1):
        pts = list(day_data.get("important_points") or [])
        if day_data.get("distance_km"):
            pts.append(f"Distance: {day_data['distance_km']} km")
        if day_data.get("altitude_m"):
            pts.append(f"Max Altitude: {day_data['altitude_m']} m")
        if day_data.get("meals"):
            pts.append(f"Meals: {day_data['meals']}")
        if day_data.get("accommodation"):
            pts.append(f"Stay: {day_data['accommodation']}")
        day = TrekItineraryDay(
            organization_id=org_id,
            trek_id=trek.id,
            day_number=int(day_data.get("day_number") or idx),
            title=str(day_data.get("title") or f"Day {idx}")[:150],
            description=day_data.get("description") or "",
            important_points=pts or None,
        )
        db.session.add(day)
        created_days.append(day)
    db.session.flush()
    return created_days


def _create_razorpay_order_stub(amount_paise: int, receipt: str) -> str:
    """Seam for creating Razorpay order for marketplace purchases."""
    return f"order_tpl_{uuid.uuid4().hex[:14]}"


def initiate_template_purchase(
    *,
    org_id: uuid.UUID,
    template: ItineraryTemplate,
    buyer_user_id: Optional[int],
) -> TemplatePurchase:
    if not template.is_premium:
        raise ValueError("Free templates do not require purchase.")
    existing_paid = TemplatePurchase.query.filter_by(
        organization_id=org_id, template_id=template.id, status="paid"
    ).first()
    if existing_paid:
        return existing_paid

    order_id = _create_razorpay_order_stub(int(Decimal(str(template.price)) * 100), str(template.id))
    purchase = TemplatePurchase(
        organization_id=org_id,
        template_id=template.id,
        buyer_user_id=buyer_user_id,
        razorpay_order_id=order_id,
        amount=Decimal(str(template.price)),
        status="initiated",
    )
    db.session.add(purchase)
    db.session.flush()
    return purchase


def confirm_template_purchase(order_id: str, payment_id: str, org_id: uuid.UUID) -> TemplatePurchase:
    purchase = TemplatePurchase.query.filter_by(
        razorpay_order_id=order_id,
        organization_id=org_id,
    ).first()
    if purchase is None:
        raise ValueError("Template purchase order not found.")
    purchase.status = "paid"
    purchase.razorpay_payment_id = payment_id
    purchase.paid_at = datetime.now(timezone.utc)
    db.session.flush()
    return purchase


def submit_custom_request(
    *,
    org_id: uuid.UUID,
    requester_user_id: int,
    title: str,
    brief: str,
    duration_days: int = 3,
) -> CustomTemplateRequest:
    clean_title = (title or "").strip()
    clean_brief = (brief or "").strip()
    if not clean_title or not clean_brief:
        raise ValueError("Title and brief are required for custom template requests.")
    req = CustomTemplateRequest(
        organization_id=org_id,
        requester_user_id=requester_user_id,
        title=clean_title[:180],
        brief=clean_brief,
        duration_days=max(1, int(duration_days or 3)),
        status="requested",
    )
    db.session.add(req)
    db.session.flush()
    return req


def quote_custom_request(req: CustomTemplateRequest, price: Decimal) -> CustomTemplateRequest:
    val = Decimal(str(price))
    if val <= Decimal("0"):
        raise ValueError("Quoted price must be positive.")
    req.quoted_price = val
    req.status = "quoted"
    req.razorpay_order_id = _create_razorpay_order_stub(int(val * 100), str(req.id))
    db.session.flush()
    return req


def deliver_custom_request(
    req: CustomTemplateRequest,
    days_payload: List[Dict[str, Any]],
) -> ItineraryTemplate:
    """Delivers a commissioned custom template exclusively into the requesting tenant's library."""
    tpl = ItineraryTemplate(
        organization_id=req.organization_id,
        title=req.title,
        slug=_slugify(req.title),
        category="custom",
        difficulty="moderate",
        duration_days=len(days_payload) or req.duration_days,
        summary=req.brief[:250],
        days_payload=days_payload,
        is_premium=False,
        price=req.quoted_price or Decimal("0.00"),
        is_published=True,
    )
    db.session.add(tpl)
    db.session.flush()
    req.delivered_template_id = tpl.id
    req.status = "delivered"
    db.session.flush()
    return tpl
