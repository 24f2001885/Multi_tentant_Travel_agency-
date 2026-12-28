"""
Front-Page Photo Strip & Content-Page Ad Slot Service (Milestone P22).
Enforces publisher-content placement policy (browse & trek_detail only;
never login, checkout, payment, error, or loading screens), feature-flag gating,
and ad-network consent gating.
"""

from typing import Any, Dict, List, Optional
import uuid

from app.extensions import db
from app.models.ad_slot import AD_PAGE_SCOPES, AD_PLACEMENTS, AD_SOURCE_TYPES, AdSlot
from app.models.trek import Trek
from app.models.trek_media import TrekMedia


ALLOWED_AD_PAGES = frozenset({"browse", "trek_detail"})
FORBIDDEN_AD_PAGES = frozenset({"login", "register", "checkout", "payment", "error", "loading"})


def get_frontpage_photo_strip(org_id: Optional[uuid.UUID], limit: int = 12) -> List[Dict[str, Any]]:
    """
    Fetches TrekMedia items belonging strictly to approved/open treks in the tenant org
    so private or pending treks never appear in the public moving gallery.
    """
    if org_id is None:
        return []
    rows = (
        db.session.query(TrekMedia, Trek)
        .join(Trek, Trek.id == TrekMedia.trek_id)
        .filter(
            TrekMedia.organization_id == org_id,
            Trek.organization_id == org_id,
            Trek.status.in_(("open", "approved")),
        )
        .order_by(TrekMedia.sort_order.asc(), TrekMedia.created_at.desc())
        .limit(limit)
        .all()
    )
    items: List[Dict[str, Any]] = []
    for media, trek in rows:
        raw_url = (media.asset_url or "").strip()
        resolved_url = raw_url if raw_url.startswith(("/", "http://", "https://")) else f"/media/{media.id}"
        items.append(
            {
                "id": str(media.id),
                "asset_url": resolved_url,
                "caption": media.caption or trek.name,
                "trek_id": trek.id,
                "trek_name": trek.name,
            }
        )
    return items


def can_render_ads(page_key: str, org: Any) -> bool:
    """Strictly permits ads only on content-rich discovery/detail pages when feature flag 'ads' is active."""
    pk = (page_key or "").strip().lower()
    if pk in FORBIDDEN_AD_PAGES or pk not in ALLOWED_AD_PAGES:
        return False
    if org is None:
        return False
    has_feat = getattr(org, "has_feature", None)
    if callable(has_feat):
        return bool(has_feat("ads"))
    feats = getattr(org, "features", None) or []
    return "ads" in feats


def has_ad_consent(request_obj: Any) -> bool:
    """Checks explicit cookie/consent flag before rendering third-party ad network slots."""
    if request_obj is None:
        return False
    cookies = getattr(request_obj, "cookies", {}) or {}
    return cookies.get("tma_cookie_ack") == "1" or cookies.get("tma_ad_consent") == "1"


def create_ad_slot(
    *,
    org_id: uuid.UUID,
    placement: str,
    source_type: str,
    page_scope: str,
    title: str,
    body: Optional[str] = None,
    cta_label: Optional[str] = None,
    target_url: Optional[str] = None,
    image_url: Optional[str] = None,
    sponsored_trek_id: Optional[int] = None,
    ad_network_unit_id: Optional[str] = None,
    priority: int = 10,
) -> AdSlot:
    pl = (placement or "in_feed").strip().lower()
    st = (source_type or "house_promo").strip().lower()
    ps = (page_scope or "all_content").strip().lower()
    if pl not in AD_PLACEMENTS:
        raise ValueError(f"Invalid placement: {placement}")
    if st not in AD_SOURCE_TYPES:
        raise ValueError(f"Invalid source_type: {source_type}")
    if ps not in AD_PAGE_SCOPES:
        raise ValueError(f"Invalid page_scope: {page_scope}")
    clean_title = (title or "").strip()
    if not clean_title:
        raise ValueError("Ad slot title is required.")

    if target_url and target_url.strip().lower().startswith(("javascript:", "vbscript:", "data:")):
        raise ValueError("Unsafe ad target URL protocol.")

    slot = AdSlot(
        organization_id=org_id,
        placement=pl,
        source_type=st,
        page_scope=ps,
        title=clean_title[:160],
        body=(body or "").strip()[:320] or None,
        cta_label=(cta_label or "").strip()[:60] or None,
        target_url=(target_url or "").strip()[:500] or None,
        image_url=(image_url or "").strip()[:500] or None,
        sponsored_trek_id=sponsored_trek_id,
        ad_network_unit_id=(ad_network_unit_id or "").strip()[:128] or None,
        priority=int(priority or 10),
        is_active=True,
    )
    db.session.add(slot)
    db.session.flush()
    return slot


def get_slots_for_page(
    *,
    org: Any,
    page_key: str,
    ad_consented: bool = False,
) -> Dict[str, List[AdSlot]]:
    """
    Resolves active AdSlots grouped by placement for the allowed page_key.
    Returns empty dict if feature flag 'ads' is disabled or page_key is forbidden.
    Ad-network slots are omitted unless user cookie/ad consent is granted;
    house promos & sponsored treks remain available to prove layout cleanly.
    """
    if not can_render_ads(page_key, org):
        return {}

    pk = page_key.strip().lower()
    rows = (
        AdSlot.query.filter(
            AdSlot.organization_id == org.id,
            AdSlot.is_active.is_(True),
            AdSlot.page_scope.in_((pk, "all_content")),
        )
        .order_by(AdSlot.priority.asc(), AdSlot.created_at.desc())
        .all()
    )

    grouped: Dict[str, List[AdSlot]] = {}
    for slot in rows:
        if slot.source_type == "ad_network" and not ad_consented:
            continue
        grouped.setdefault(slot.placement, []).append(slot)
    return grouped
