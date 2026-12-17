"""Unit tests for P22 AdSlot placement policy guard, consent gating, and front-page photo strip."""

from app.extensions import db
from app.models.trek_media import TrekMedia
from app.services import ad_service
from app.tenancy.scoping import tenant_context


def test_ad_placement_policy_and_consent_gating(app, org_a):
    with app.app_context(), tenant_context(org_a.id):
        org_a.features = ["ads"]
        ad_service.create_ad_slot(
            org_id=org_a.id,
            placement="header",
            source_type="house_promo",
            page_scope="all_content",
            title="Winter Early Bird",
            cta_label="Book Now",
            target_url="/browse",
        )
        ad_service.create_ad_slot(
            org_id=org_a.id,
            placement="footer",
            source_type="ad_network",
            page_scope="all_content",
            title="Outdoor Gear Ad",
            ad_network_unit_id="ca-pub-unit-1",
        )
        db.session.commit()

        # Forbidden pages NEVER receive ads even with feature flag & consent
        for forbidden in ("login", "register", "checkout", "payment", "error", "loading"):
            assert ad_service.can_render_ads(forbidden, org_a) is False
            assert ad_service.get_slots_for_page(org=org_a, page_key=forbidden, ad_consented=True) == {}

        # Without consent: house promo renders, ad_network hidden
        unconsented = ad_service.get_slots_for_page(org=org_a, page_key="browse", ad_consented=False)
        assert "header" in unconsented
        assert "footer" not in unconsented

        # With consent: both house promo & ad_network resolve
        consented = ad_service.get_slots_for_page(org=org_a, page_key="trek_detail", ad_consented=True)
        assert "header" in consented
        assert "footer" in consented

        # Feature flag off disables all ads
        org_a.features = []
        assert ad_service.get_slots_for_page(org=org_a, page_key="browse", ad_consented=True) == {}


def test_frontpage_photo_strip_only_includes_open_approved_treks(app, org_a, make_trek):
    with app.app_context(), tenant_context(org_a.id):
        open_trek = make_trek(org_a, status="open", name="Open Summit")
        pending_trek = make_trek(org_a, status="pending", name="Pending Private")
        db.session.flush()

        db.session.add(
            TrekMedia(
                organization_id=org_a.id,
                trek_id=open_trek.id,
                asset_url="/static/img/open.jpg",
                caption="Open View",
            )
        )
        db.session.add(
            TrekMedia(
                organization_id=org_a.id,
                trek_id=pending_trek.id,
                asset_url="/static/img/secret.jpg",
                caption="Secret Draft",
            )
        )
        db.session.commit()

        strip = ad_service.get_frontpage_photo_strip(org_a.id)
        urls = [s["asset_url"] for s in strip]
        assert "/static/img/open.jpg" in urls
        assert "/static/img/secret.jpg" not in urls
