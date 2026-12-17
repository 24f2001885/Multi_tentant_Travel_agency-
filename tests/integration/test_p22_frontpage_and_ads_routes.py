"""Integration tests for P22 Front-Page Moving Strip, Content-Page Ad Slots, and Isolation."""

from app.extensions import db
from app.models.ad_slot import AdSlot
from app.models.organization import Organization
from app.models.trek_media import TrekMedia
from app.services import ad_service
from app.tenancy.scoping import tenant_context


def test_frontpage_strip_browse_ads_and_cross_tenant_isolation(
    app, org_a, org_b, make_user, make_trek, client_a, client_b
):
    with app.app_context(), tenant_context(org_a.id):
        org_db = db.session.get(Organization, org_a.id)
        org_db.features = ["ads", "campaigns"]
        admin_a = make_user(org_a, role="admin", email="ads_a@example.com")
        org_db.tenant_admin_user_id = admin_a.id
        admin_a_id = admin_a.id

        trek = make_trek(org_a, status="open", name="Valley Ridge")
        db.session.flush()
        db.session.add(
            TrekMedia(
                organization_id=org_a.id,
                trek_id=trek.id,
                asset_url="/static/img/ridge.jpg",
                caption="Ridge Sunrise",
            )
        )
        slot = ad_service.create_ad_slot(
            org_id=org_a.id,
            placement="header",
            source_type="house_promo",
            page_scope="browse",
            title="Monsoon Pack Special",
            cta_label="Explore",
            target_url="/browse",
        )
        slot_id = slot.id
        db.session.commit()

    with app.app_context(), tenant_context(org_b.id):
        admin_b = make_user(org_b, role="admin", email="ads_b@example.com")
        db.session.get(Organization, org_b.id).tenant_admin_user_id = admin_b.id
        admin_b_id = admin_b.id
        db.session.commit()

    # Landing page shows moving strip with reduced-motion, pause button, lazy loading, reserved height
    home = client_a.get("/")
    assert home.status_code == 200
    assert b"tma-photo-strip" in home.data
    assert b"prefers-reduced-motion" in home.data
    assert b'aria-pressed="false"' in home.data
    assert b'loading="lazy"' in home.data

    # Browse page shows house ad; login page never shows ads
    browse_resp = client_a.get("/browse")
    assert browse_resp.status_code == 200
    assert b"Monsoon Pack Special" in browse_resp.data

    login_resp = client_a.get("/login")
    assert login_resp.status_code == 200
    assert b"Monsoon Pack Special" not in login_resp.data

    # Org B cannot toggle Org A's AdSlot (404)
    with client_b.session_transaction() as sess:
        sess["_user_id"] = str(admin_b_id)
    assert client_b.post(f"/admin/ads/{slot_id}/toggle").status_code == 404
