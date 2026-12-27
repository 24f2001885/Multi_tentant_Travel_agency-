"""
Itinerary Template Library, Copy-on-Apply Cloning, Paid Marketplace Purchases,
and Custom Template Fulfillment Service (Milestone P20).
"""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
import os
import re
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Tuple
import uuid

from app.extensions import db
from app.models.itinerary_template import (
    ITINERARY_VIEW_STYLES,
    TEMPLATE_CATEGORIES,
    CustomTemplateRequest,
    ItineraryTemplate,
    TemplatePurchase,
)
from app.models.organization import Organization
from app.models.trek import Trek
from app.models.trek_itinerary_day import TrekItineraryDay


PLATFORM_ITINERARY_VIEWS: List[Dict[str, Any]] = [
    {
        "key": "accordion",
        "name": "Interactive Accordion",
        "category": "Web UI (Standard)",
        "badge": "bg-primary",
        "description": "Compact collapsible day cards with timed event badges, altitude markers, and day alerts.",
    },
    {
        "key": "timeline",
        "name": "Mountain Trail Timeline",
        "category": "Web UI (Advanced)",
        "badge": "bg-info text-dark",
        "description": "Vertical expedition route timeline with numbered stage circles, trail icons, and route highlights.",
    },
    {
        "key": "magazine",
        "name": "Expedition Magazine (PDR Style)",
        "category": "Web & Brochure UI (Advanced)",
        "badge": "bg-dark",
        "description": "Two-column editorial brochure spread pairing route narrative & mandatory protocols with structured day events.",
    },
    {
        "key": "pdf_brochure",
        "name": "Curated A4 PDF Brochure",
        "category": "Printable PDF Style",
        "badge": "bg-success",
        "description": "Branded A4 expedition cover + multi-day itinerary table designed for downloadable agency PDF brochures.",
    },
]


CURATED_STARTER_TEMPLATES: List[Dict[str, Any]] = [
    {
        "title": "Weekend Valley Trail (2 Days)",
        "slug": "weekend-valley-trail-2d",
        "category": "weekend",
        "difficulty": "easy",
        "duration_days": 2,
        "layout_style": "accordion",
        "style_notes": "Clean Interactive Accordion layout suited for short weekend itineraries.",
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
        "layout_style": "timeline",
        "style_notes": "Mountain Trail Timeline UI highlighting daily waypoint elevation milestones.",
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
        "layout_style": "magazine",
        "style_notes": "Expedition Magazine (PDR Brochure) spread built for flagship high-altitude trips.",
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
                layout_style=item.get("layout_style", "accordion"),
                style_notes=item.get("style_notes"),
                summary=item["summary"],
                days_payload=list(item["days_payload"]),
                is_premium=bool(item["is_premium"]),
                price=Decimal(str(item["price"])),
                is_published=True,
                is_archived=False,
            )
            db.session.add(tpl)
            created += 1
    if created:
        db.session.commit()
    return created


def list_platform_marketplace() -> List[ItineraryTemplate]:
    """Lists all non-archived platform curated/marketplace templates for Platform Admin management."""
    ensure_curated_templates()
    return (
        ItineraryTemplate.query.filter(
            ItineraryTemplate.organization_id.is_(None),
            ItineraryTemplate.is_archived.is_(False),
        )
        .order_by(ItineraryTemplate.is_premium.asc(), ItineraryTemplate.duration_days.asc(), ItineraryTemplate.created_at.desc())
        .all()
    )


def list_library_for_org(org_id: uuid.UUID) -> List[Dict[str, Any]]:
    """Lists platform curated templates + tenant's delivered custom templates with entitlement flags."""
    ensure_curated_templates()
    templates = (
        ItineraryTemplate.query.filter(
            (ItineraryTemplate.organization_id == org_id) | ItineraryTemplate.organization_id.is_(None),
            ItineraryTemplate.is_published.is_(True),
            ItineraryTemplate.is_archived.is_(False),
        )
        .order_by(ItineraryTemplate.is_premium.asc(), ItineraryTemplate.duration_days.asc())
        .all()
    )
    paid_ids = {
        p.template_id
        for p in TemplatePurchase.query.filter_by(organization_id=org_id, status="paid").all()
    }
    pending_map: Dict[uuid.UUID, TemplatePurchase] = {}
    for p in (
        TemplatePurchase.query.filter_by(organization_id=org_id, status="initiated")
        .order_by(TemplatePurchase.created_at.desc())
        .all()
    ):
        if p.template_id not in pending_map:
            pending_map[p.template_id] = p

    rows: List[Dict[str, Any]] = []
    for tpl in templates:
        owned = (
            (not tpl.is_premium)
            or (tpl.organization_id == org_id)
            or (tpl.id in paid_ids)
        )
        rows.append(
            {
                "template": tpl,
                "is_unlocked": owned,
                "pending_purchase": None if owned else pending_map.get(tpl.id),
            }
        )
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
    if template.layout_style in ("accordion", "timeline", "magazine"):
        org = db.session.get(Organization, org_id)
        if template.layout_style == "accordion" or (org is not None and org.has_feature("advanced_itineraries")):
            trek.itinerary_layout = template.layout_style
            db.session.flush()
    return created_days


def _create_razorpay_order_stub(amount_paise: int, receipt: str) -> str:
    """Creates a live Razorpay order when credentials are valid, otherwise returns a sandbox order ID."""
    try:
        from flask import current_app, has_app_context
        import razorpay

        if has_app_context():
            key_id = (current_app.config.get("RAZORPAY_KEY_ID") or "").strip()
            key_secret = (current_app.config.get("RAZORPAY_KEY_SECRET") or "").strip()
            is_placeholder = key_id in ("", "rzp_test_placeholder") or key_secret in ("", "secret_placeholder")
            if key_id and key_secret and not is_placeholder and not current_app.config.get("TESTING"):
                client = razorpay.Client(auth=(key_id, key_secret))
                order = client.order.create(
                    {
                        "amount": int(amount_paise),
                        "currency": "INR",
                        "receipt": f"tpl_{receipt[:30]}",
                    }
                )
                if order and order.get("id"):
                    return str(order["id"])
    except Exception:
        pass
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

    current_price = Decimal(str(template.price)).quantize(Decimal("0.01"))
    existing_pending = (
        TemplatePurchase.query.filter_by(
            organization_id=org_id, template_id=template.id, status="initiated"
        )
        .order_by(TemplatePurchase.created_at.desc())
        .first()
    )
    if existing_pending is not None and Decimal(str(existing_pending.amount)).quantize(Decimal("0.01")) == current_price:
        return existing_pending

    order_id = _create_razorpay_order_stub(int(current_price * 100), str(template.id))
    purchase = TemplatePurchase(
        organization_id=org_id,
        template_id=template.id,
        buyer_user_id=buyer_user_id,
        razorpay_order_id=order_id,
        amount=current_price,
        status="initiated",
    )
    db.session.add(purchase)
    db.session.flush()
    return purchase


def confirm_template_purchase(
    order_id: str,
    payment_id: str,
    org_id: uuid.UUID,
    *,
    signature: Optional[str] = None,
) -> TemplatePurchase:
    purchase = TemplatePurchase.query.filter_by(
        razorpay_order_id=order_id,
        organization_id=org_id,
    ).first()
    if purchase is None:
        raise ValueError("Template purchase order not found.")
    if purchase.status == "paid":
        return purchase

    clean_pay_id = (payment_id or "").strip()
    if not clean_pay_id:
        raise ValueError("Payment confirmation ID is required to unlock this template.")

    # Verify Razorpay signature when live order was used and signature was submitted
    if not order_id.startswith("order_tpl_") and signature:
        from flask import current_app, has_app_context
        import razorpay

        if has_app_context():
            key_id = (current_app.config.get("RAZORPAY_KEY_ID") or "").strip()
            key_secret = (current_app.config.get("RAZORPAY_KEY_SECRET") or "").strip()
            if key_id and key_secret:
                client = razorpay.Client(auth=(key_id, key_secret))
                client.utility.verify_payment_signature(
                    {
                        "razorpay_order_id": order_id,
                        "razorpay_payment_id": clean_pay_id,
                        "razorpay_signature": signature,
                    }
                )

    purchase.status = "paid"
    purchase.razorpay_payment_id = clean_pay_id
    purchase.paid_at = datetime.now(timezone.utc)
    db.session.flush()
    return purchase


def _normalize_layout_style(style: Optional[str]) -> str:
    clean = (style or "accordion").strip().lower()
    if clean in ITINERARY_VIEW_STYLES:
        return clean
    return re.sub(r"[^a-z0-9_-]+", "_", clean)[:64] or "accordion"


def _build_default_days_payload(title: str, duration_days: int) -> List[Dict[str, Any]]:
    days = max(1, int(duration_days or 1))
    return [
        {
            "day_number": d,
            "title": f"{title} — Day {d}",
            "description": "Curated stage route briefing, camp logistics, and milestone notes.",
            "distance_km": 6.0 if d > 1 else 3.0,
            "altitude_m": 2200 + (d * 300),
            "meals": "All Meals" if 1 < d < days else "Breakfast, Dinner",
            "accommodation": "Alpine Tents" if d < days else "N/A",
        }
        for d in range(1, days + 1)
    ]


def create_platform_template(
    *,
    title: str,
    category: str = "high_altitude",
    difficulty: str = "moderate",
    duration_days: int = 3,
    layout_style: str = "accordion",
    style_notes: Optional[str] = None,
    summary: Optional[str] = None,
    is_premium: bool = False,
    price: Decimal = Decimal("0.00"),
    is_published: bool = True,
    days_payload: Optional[List[Dict[str, Any]]] = None,
) -> ItineraryTemplate:
    """Creates a platform marketplace itinerary/UI style template."""
    clean_title = (title or "").strip()
    if not clean_title:
        raise ValueError("Template title is required.")
    cat = (category or "high_altitude").strip().lower()
    if cat not in TEMPLATE_CATEGORIES:
        cat = "custom"
    diff = (difficulty or "moderate").strip().lower()[:32] or "moderate"
    dur = max(1, int(duration_days or 1))
    price_dec = Decimal(str(price or "0.00")).quantize(Decimal("0.01"))
    if price_dec < Decimal("0"):
        raise ValueError("Template price cannot be negative.")
    effective_premium = bool(is_premium) or price_dec > Decimal("0")
    effective_price = price_dec if effective_premium else Decimal("0.00")

    tpl = ItineraryTemplate(
        organization_id=None,
        title=clean_title[:180],
        slug=_slugify(clean_title),
        category=cat,
        difficulty=diff,
        duration_days=dur,
        layout_style=_normalize_layout_style(layout_style),
        style_notes=(style_notes or "").strip() or None,
        summary=(summary or "").strip() or f"{dur}-day curated itinerary style ({clean_title}).",
        days_payload=days_payload if days_payload else _build_default_days_payload(clean_title, dur),
        is_premium=effective_premium,
        price=effective_price,
        is_published=bool(is_published),
        is_archived=False,
    )
    db.session.add(tpl)
    db.session.flush()
    return tpl


def update_platform_template(
    tpl: ItineraryTemplate,
    *,
    title: Optional[str] = None,
    layout_style: Optional[str] = None,
    style_notes: Optional[str] = None,
    summary: Optional[str] = None,
    duration_days: Optional[int] = None,
    is_premium: Optional[bool] = None,
    price: Optional[Decimal] = None,
    is_published: Optional[bool] = None,
) -> ItineraryTemplate:
    """Updates pricing, layout style, metadata, or tenant visibility for a platform template."""
    if title is not None and title.strip():
        tpl.title = title.strip()[:180]
    if layout_style is not None:
        tpl.layout_style = _normalize_layout_style(layout_style)
    if style_notes is not None:
        tpl.style_notes = style_notes.strip() or None
    if summary is not None:
        tpl.summary = summary.strip() or tpl.summary
    if duration_days is not None:
        tpl.duration_days = max(1, int(duration_days))
    if is_premium is not None:
        tpl.is_premium = bool(is_premium)
    if price is not None:
        price_dec = Decimal(str(price)).quantize(Decimal("0.01"))
        if price_dec < Decimal("0"):
            raise ValueError("Template price cannot be negative.")
        tpl.price = price_dec if tpl.is_premium else Decimal("0.00")
    elif not tpl.is_premium:
        tpl.price = Decimal("0.00")
    if is_published is not None:
        tpl.is_published = bool(is_published)
    db.session.flush()
    return tpl


def remove_platform_template(tpl: ItineraryTemplate) -> ItineraryTemplate:
    """Removes a marketplace template from both Platform active library and Tenant Admin view."""
    tpl.is_archived = True
    tpl.is_published = False
    db.session.flush()
    return tpl


def _save_custom_reference_pdf(org_id: uuid.UUID, pdf_file: Any) -> Optional[str]:
    if pdf_file is None or not getattr(pdf_file, "filename", ""):
        return None
    filename = (pdf_file.filename or "").strip().lower()
    if not filename.endswith(".pdf"):
        raise ValueError("Only PDF files (.pdf) are supported for custom style samples.")
    from app.services import platform_config_service

    max_mb = max(1, platform_config_service.get_setting_int("max_custom_template_pdf_mb", 10, org_id=org_id))
    max_bytes = max_mb * 1024 * 1024
    stream = pdf_file.stream
    stream.seek(0)
    data = stream.read(max_bytes + 1)
    if not data or len(data) > max_bytes:
        raise ValueError(f"Uploaded sample PDF must be non-empty and under {max_mb} MB.")
    if not data.startswith(b"%PDF-"):
        raise ValueError("Uploaded file is not a valid PDF document.")

    rel_dir = os.path.join("instance", "custom_template_pdfs", str(org_id))
    os.makedirs(os.path.join(os.getcwd(), rel_dir), exist_ok=True)
    safe_name = f"{uuid.uuid4().hex}.pdf"
    rel_path = f"instance/custom_template_pdfs/{org_id}/{safe_name}"
    with open(os.path.join(os.getcwd(), rel_path), "wb") as fh:
        fh.write(data)
    return rel_path


def submit_custom_request(
    *,
    org_id: uuid.UUID,
    requester_user_id: int,
    title: str,
    brief: str,
    duration_days: int = 3,
    preferred_layout: str = "custom_pdf",
    pdf_file: Any = None,
) -> CustomTemplateRequest:
    clean_title = (title or "").strip()
    clean_brief = (brief or "").strip()
    if not clean_title or not clean_brief:
        raise ValueError("Title and brief are required for custom template requests.")
    ref_pdf_path = _save_custom_reference_pdf(org_id, pdf_file)
    req = CustomTemplateRequest(
        organization_id=org_id,
        requester_user_id=requester_user_id,
        title=clean_title[:180],
        brief=clean_brief,
        duration_days=max(1, int(duration_days or 3)),
        preferred_layout=_normalize_layout_style(preferred_layout),
        reference_pdf_path=ref_pdf_path,
        status="requested",
    )
    db.session.add(req)
    db.session.flush()
    return req


def quote_custom_request(req: CustomTemplateRequest, price: Decimal) -> CustomTemplateRequest:
    val = Decimal(str(price)).quantize(Decimal("0.01"))
    if val <= Decimal("0"):
        raise ValueError("Quoted price must be positive.")
    req.quoted_price = val
    if req.status == "requested":
        req.status = "quoted"
    if not req.razorpay_order_id:
        req.razorpay_order_id = _create_razorpay_order_stub(int(val * 100), str(req.id))
    db.session.flush()
    return req


def reject_custom_request(req: CustomTemplateRequest) -> CustomTemplateRequest:
    req.status = "rejected"
    db.session.flush()
    return req


def deliver_custom_request(
    req: CustomTemplateRequest,
    days_payload: List[Dict[str, Any]],
    layout_style: Optional[str] = None,
    style_notes: Optional[str] = None,
) -> ItineraryTemplate:
    """Delivers a commissioned custom template exclusively into the requesting tenant's library."""
    chosen_style = _normalize_layout_style(layout_style or req.preferred_layout or "magazine")
    tpl = ItineraryTemplate(
        organization_id=req.organization_id,
        title=req.title,
        slug=_slugify(req.title),
        category="custom",
        difficulty="moderate",
        duration_days=len(days_payload) or req.duration_days,
        layout_style=chosen_style,
        style_notes=(style_notes or "").strip() or f"Bespoke coded template style ({chosen_style}) built from agency request.",
        summary=req.brief[:250],
        days_payload=days_payload,
        is_premium=False,
        price=req.quoted_price or Decimal("0.00"),
        is_published=True,
        is_archived=False,
    )
    db.session.add(tpl)
    db.session.flush()
    req.delivered_template_id = tpl.id
    req.delivered_layout_style = chosen_style
    req.status = "delivered"
    db.session.flush()
    return tpl


def build_itinerary_view_preview(
    layout_style: str,
    template: Optional[ItineraryTemplate] = None,
    org: Optional[Organization] = None,
) -> Tuple[Any, List[Any], Any]:
    """Constructs lightweight trek & day objects so any UI/PDF itinerary layout can be previewed cleanly."""
    payload = list(getattr(template, "days_payload", None) or CURATED_STARTER_TEMPLATES[2]["days_payload"][:3])
    trek_name = getattr(template, "title", None) or "Himalayan Sample Expedition"
    difficulty = getattr(template, "difficulty", None) or "moderate"
    duration_days = getattr(template, "duration_days", None) or len(payload)

    trek_stub = SimpleNamespace(
        id=1,
        name=trek_name,
        location="Uttarakhand Himalayas",
        difficulty=difficulty,
        duration_days=duration_days,
        start_date=date.today() + timedelta(days=14),
        end_date=date.today() + timedelta(days=14 + duration_days),
        itinerary_layout=_normalize_layout_style(layout_style),
    )
    org_stub = org or SimpleNamespace(name="TMA Platform Preview")

    preview_days: List[Any] = []
    for idx, day_data in enumerate(payload, start=1):
        pts = list(day_data.get("important_points") or [])
        if day_data.get("distance_km"):
            pts.append(f"Distance: {day_data['distance_km']} km")
        if day_data.get("altitude_m"):
            pts.append(f"Max Altitude: {day_data['altitude_m']} m")
        if day_data.get("accommodation") and day_data.get("accommodation") != "N/A":
            pts.append(f"Camp Stay: {day_data['accommodation']}")

        elements = [
            SimpleNamespace(
                time_of_day="07:30 AM",
                element_type="meal",
                title="Basecamp Breakfast & Briefing",
                description=f"Meals: {day_data.get('meals') or 'Breakfast, Lunch, Dinner'}",
                points_list=["Hydration & pulse-ox check"],
            ),
            SimpleNamespace(
                time_of_day="09:00 AM",
                element_type="activity",
                title=str(day_data.get("title") or f"Day {idx} Trail Push"),
                description=day_data.get("description") or "Guided alpine ascent.",
                points_list=pts[:2],
            ),
        ]
        if day_data.get("accommodation") and day_data.get("accommodation") != "N/A":
            elements.append(
                SimpleNamespace(
                    time_of_day="04:30 PM",
                    element_type="accommodation",
                    title=f"Check-in: {day_data['accommodation']}",
                    description="Warm soup, evening acclimatization walk & camp dinner.",
                    points_list=[],
                )
            )
        preview_days.append(
            SimpleNamespace(
                day_number=int(day_data.get("day_number") or idx),
                title=str(day_data.get("title") or f"Day {idx}"),
                description=day_data.get("description") or "",
                elements=elements,
                important_points_list=pts,
            )
        )
    return trek_stub, preview_days, org_stub
