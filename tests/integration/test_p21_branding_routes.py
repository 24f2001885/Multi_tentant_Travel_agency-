"""Integration tests for P21 Branding Manager UI, sanitized SVG upload, and cross-tenant isolation."""

from io import BytesIO

from app.extensions import db
from app.models.brand_asset import BrandAsset, PdfRenderJob
from app.models.organization import Organization
from app.services import branding_service
from app.tenancy.scoping import tenant_context


def test_branding_ui_svg_upload_and_cross_tenant_isolation(
    app, org_a, org_b, make_user, client_a, client_b
):
    with app.app_context(), tenant_context(org_a.id):
        admin_a = make_user(org_a, role="admin", email="brand_a@example.com")
        db.session.get(Organization, org_a.id).tenant_admin_user_id = admin_a.id
        admin_a_id = admin_a.id
        db.session.commit()

    with app.app_context(), tenant_context(org_b.id):
        admin_b = make_user(org_b, role="admin", email="brand_b@example.com")
        db.session.get(Organization, org_b.id).tenant_admin_user_id = admin_b.id
        admin_b_id = admin_b.id
        db.session.commit()

    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(admin_a_id)

    svg_payload = BytesIO(b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script><rect width="10" height="10"/></svg>')
    up_resp = client_a.post(
        "/admin/branding/upload",
        data={"kind": "primary_logo", "asset_file": (svg_payload, "brand.svg")},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert up_resp.status_code == 200
    assert b"Uploaded sanitized primary_logo asset" in up_resp.data

    with app.app_context(), tenant_context(org_a.id):
        asset_a = BrandAsset.query.filter_by(organization_id=org_a.id, filename="brand.svg").first()
        assert asset_a is not None
        asset_a_id = asset_a.id
        job_a = branding_service.enqueue_pdf_render_job(org_a.id, "itinerary", "99")
        job_a_id = job_a.id
        db.session.commit()

    cfg_resp = client_a.post(
        "/admin/branding",
        data={
            "navbar_asset_id": str(asset_a_id),
            "itinerary_asset_id": str(asset_a_id),
            "watermark_enabled": "on",
            "watermark_opacity": "0.18",
            "watermark_position": "corner",
        },
        follow_redirects=True,
    )
    assert cfg_resp.status_code == 200
    assert b"Branding and PDF watermark settings updated" in cfg_resp.data

    # Org B cannot assign Org A's BrandAsset or download Org A's PdfRenderJob (404)
    with client_b.session_transaction() as sess:
        sess["_user_id"] = str(admin_b_id)
    assert client_b.get(f"/admin/branding/pdf-jobs/{job_a_id}/download").status_code == 404
    cross_cfg = client_b.post(
        "/admin/branding",
        data={"navbar_asset_id": str(asset_a_id)},
        follow_redirects=True,
    )
    assert b"does not belong to this organization" in cross_cfg.data
