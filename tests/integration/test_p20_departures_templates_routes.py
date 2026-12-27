"""Integration tests for P20 departures routes, template marketplace capability gating, custom requests, and isolation."""

from datetime import datetime, timedelta, timezone

from app.extensions import db
from app.models.itinerary_template import CustomTemplateRequest, ItineraryTemplate
from app.models.organization import Organization
from app.models.role import Role
from app.models.staff_profile import StaffProfile
from app.services import rbac_service
from app.tenancy.scoping import tenant_context


def test_p20_routes_capability_gating_custom_request_and_isolation(
    app, org_a, org_b, make_user, make_trek, client_a, client_b, client_platform, platform_admin
):
    with app.app_context(), tenant_context(org_a.id):
        admin_a = make_user(org_a, role="admin", email="p20_a@example.com")
        db.session.get(Organization, org_a.id).tenant_admin_user_id = admin_a.id
        staff_no_cap = make_user(org_a, role="staff", email="p20_staff@example.com")
        basic_role = Role(organization_id=org_a.id, name="BasicGuide")
        db.session.add(basic_role)
        db.session.flush()
        db.session.add(
            StaffProfile(
                organization_id=org_a.id,
                user_id=staff_no_cap.id,
                approval_status="approved",
                role_id=basic_role.id,
            )
        )
        trek_a = make_trek(org_a, status="open")
        trek_a_id = trek_a.id
        admin_a_id = admin_a.id
        staff_id = staff_no_cap.id
        db.session.commit()

    with app.app_context(), tenant_context(org_b.id):
        admin_b = make_user(org_b, role="admin", email="p20_b@example.com")
        db.session.get(Organization, org_b.id).tenant_admin_user_id = admin_b.id
        admin_b_id = admin_b.id
        db.session.commit()

    # Staff without 'itinerary.use_templates' receives 403
    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(staff_id)
    assert client_a.get("/admin/itinerary-templates").status_code == 403

    # Admin A schedules departure & submits custom template request
    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(admin_a_id)

    start_s = (datetime.now(timezone.utc) + timedelta(days=20)).strftime("%Y-%m-%d")
    end_s = (datetime.now(timezone.utc) + timedelta(days=25)).strftime("%Y-%m-%d")
    dep_resp = client_a.post(
        f"/admin/treks/{trek_a_id}/departures",
        data={
            "batch_label": "Spring Special",
            "start_date": start_s,
            "end_date": end_s,
            "total_slots": "8",
            "price_override": "8500",
            "status": "open",
        },
        follow_redirects=True,
    )
    assert dep_resp.status_code == 200
    assert b"Spring Special" in dep_resp.data

    cust_resp = client_a.post(
        "/admin/itinerary-templates/custom-request",
        data={"title": "Bespoke Spiti Traverse", "duration_days": "7", "brief": "Acclimatized loop"},
        follow_redirects=True,
    )
    assert cust_resp.status_code == 200
    assert b"Custom itinerary template request submitted" in cust_resp.data

    with app.app_context(), tenant_context(org_a.id):
        req_id = CustomTemplateRequest.query.filter_by(organization_id=org_a.id, title="Bespoke Spiti Traverse").first().id

    # Platform Admin quotes and delivers into Org A's private library
    client_platform.post(
        "/platform/login",
        data={"email": platform_admin.email, "password": "change-me-platform-password"},
        follow_redirects=False,
    )
    q_resp = client_platform.post(
        f"/platform/itinerary-templates/custom/{req_id}/quote",
        data={"quoted_price": "2500.00"},
        follow_redirects=True,
    )
    assert q_resp.status_code == 200
    d_resp = client_platform.post(
        f"/platform/itinerary-templates/custom/{req_id}/deliver",
        follow_redirects=True,
    )
    assert d_resp.status_code == 200

    # Org A sees delivered template; Org B does NOT see Org A's trek departures (404) or custom template
    lib_a = client_a.get("/admin/itinerary-templates")
    assert b"Bespoke Spiti Traverse" in lib_a.data

    with client_b.session_transaction() as sess:
        sess["_user_id"] = str(admin_b_id)
    assert client_b.get(f"/admin/treks/{trek_a_id}/departures").status_code == 404
    lib_b = client_b.get("/admin/itinerary-templates")
    assert b"Bespoke Spiti Traverse" not in lib_b.data


def test_platform_itinerary_views_pricing_add_remove_and_pdf_upload(
    app, org_a, org_b, make_user, client_a, client_b, client_platform, platform_admin
):
    from io import BytesIO

    with app.app_context(), tenant_context(org_a.id):
        admin_a = make_user(org_a, role="admin", email="itpl_a@example.com")
        db.session.get(Organization, org_a.id).tenant_admin_user_id = admin_a.id
        admin_a_id = admin_a.id
        db.session.commit()
    with app.app_context(), tenant_context(org_b.id):
        admin_b = make_user(org_b, role="admin", email="itpl_b@example.com")
        db.session.get(Organization, org_b.id).tenant_admin_user_id = admin_b.id
        admin_b_id = admin_b.id
        db.session.commit()

    client_platform.post(
        "/platform/login",
        data={"email": platform_admin.email, "password": "change-me-platform-password"},
        follow_redirects=False,
    )

    plat_get = client_platform.get("/platform/itinerary-templates")
    assert plat_get.status_code == 200
    assert b"All Platform Itinerary UI &amp; PDF Views" in plat_get.data
    for style in ("accordion", "timeline", "magazine", "pdf_brochure"):
        prev = client_platform.get(f"/platform/itinerary-templates/views/{style}/preview")
        assert prev.status_code == 200

    # Platform Admin adds a new premium template, then changes its cost
    add_resp = client_platform.post(
        "/platform/itinerary-templates/create",
        data={
            "title": "Luxury Editorial Brochure (5D)",
            "layout_style": "magazine",
            "category": "expedition",
            "difficulty": "moderate",
            "duration_days": "5",
            "summary": "Custom magazine style pack",
            "price": "2100.00",
            "is_premium": "on",
            "is_published": "on",
        },
        follow_redirects=True,
    )
    assert add_resp.status_code == 200
    assert b"Luxury Editorial Brochure (5D)" in add_resp.data

    with app.app_context():
        new_tpl_id = ItineraryTemplate.query.filter_by(title="Luxury Editorial Brochure (5D)").first().id

    upd_resp = client_platform.post(
        f"/platform/itinerary-templates/{new_tpl_id}/update",
        data={
            "title": "Luxury Editorial Brochure (5D)",
            "layout_style": "pdf_brochure",
            "price": "2750.00",
            "is_premium": "on",
            "is_published": "on",
        },
        follow_redirects=True,
    )
    assert upd_resp.status_code == 200

    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(admin_a_id)
    tenant_lib = client_a.get("/admin/itinerary-templates")
    assert tenant_lib.status_code == 200
    assert b"Luxury Editorial Brochure (5D)" in tenant_lib.data
    assert b"2750.00" in tenant_lib.data
    assert client_a.get("/admin/itinerary-templates/views/magazine/preview").status_code == 200

    # Platform Admin removes the template -> vanishes from Tenant Admin
    del_resp = client_platform.post(f"/platform/itinerary-templates/{new_tpl_id}/delete", follow_redirects=True)
    assert del_resp.status_code == 200
    tenant_lib_after = client_a.get("/admin/itinerary-templates")
    assert b"Luxury Editorial Brochure (5D)" not in tenant_lib_after.data

    # Tenant Admin submits custom style request with sample PDF upload
    req_resp = client_a.post(
        "/admin/itinerary-templates/custom-request",
        data={
            "title": "Summit Agency Custom PDF",
            "duration_days": "4",
            "preferred_layout": "custom_pdf",
            "brief": "2-column dark forest brochure with gear checklist",
            "reference_pdf": (BytesIO(b"%PDF-1.4\n%Agency sample layout\n"), "agency_sample.pdf"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert req_resp.status_code == 200
    assert b"PDF Uploaded" in req_resp.data

    with app.app_context(), tenant_context(org_a.id):
        req_id = CustomTemplateRequest.query.filter_by(organization_id=org_a.id, title="Summit Agency Custom PDF").first().id

    pdf_dl = client_platform.get(f"/platform/itinerary-templates/custom/{req_id}/pdf")
    assert pdf_dl.status_code == 200
    assert pdf_dl.mimetype == "application/pdf"
    assert pdf_dl.data.startswith(b"%PDF-1.4")

    client_platform.post(f"/platform/itinerary-templates/custom/{req_id}/quote", data={"quoted_price": "3200.00"})
    client_platform.post(f"/platform/itinerary-templates/custom/{req_id}/deliver", data={"layout_style": "magazine"})

    with app.app_context(), tenant_context(org_a.id):
        deliv_id = CustomTemplateRequest.query.filter_by(id=req_id).first().delivered_template_id

    # Cross-tenant isolation: Tenant B cannot preview Tenant A's private delivered custom template
    with client_b.session_transaction() as sess:
        sess["_user_id"] = str(admin_b_id)
    assert client_b.get(f"/admin/itinerary-templates/views/magazine/preview?template_id={deliv_id}").status_code == 404


def test_premium_template_purchase_routes_to_checkout_and_unlocks(
    app, org_a, org_b, make_user, client_a, client_b
):
    from app.models.itinerary_template import ItineraryTemplate, TemplatePurchase

    with app.app_context(), tenant_context(org_a.id):
        admin_a = make_user(org_a, role="admin", email="tpl_pay_a@example.com")
        db.session.get(Organization, org_a.id).tenant_admin_user_id = admin_a.id
        admin_a_id = admin_a.id
        db.session.commit()

    with app.app_context(), tenant_context(org_b.id):
        admin_b = make_user(org_b, role="admin", email="tpl_pay_b@example.com")
        db.session.get(Organization, org_b.id).tenant_admin_user_id = admin_b.id
        admin_b_id = admin_b.id
        db.session.commit()

    # Load templates page so curated starter templates (including High-Altitude Summit Circuit) are ensured
    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(admin_a_id)

    lib_before = client_a.get("/admin/itinerary-templates")
    assert lib_before.status_code == 200
    assert b"High-Altitude Summit Circuit" in lib_before.data
    assert b"Purchase &amp; Unlock" in lib_before.data

    with app.app_context():
        prem_tpl = ItineraryTemplate.query.filter_by(is_premium=True, is_published=True).first()
        assert prem_tpl is not None
        prem_id = prem_tpl.id

    # 1. Clicking purchase redirects straight to checkout page (not back to library without checkout)
    init_resp = client_a.post(
        f"/admin/itinerary-templates/{prem_id}/purchase",
        follow_redirects=False,
    )
    assert init_resp.status_code == 302
    assert "/admin/itinerary-templates/checkout/" in init_resp.location

    checkout_page = client_a.get(init_resp.location)
    assert checkout_page.status_code == 200
    assert b"Unlock Premium Itinerary Template" in checkout_page.data
    assert b"Complete Payment" in checkout_page.data

    # 2. Library also surfaces 'Complete Payment & Unlock' for pending orders
    lib_pending = client_a.get("/admin/itinerary-templates")
    assert lib_pending.status_code == 200
    assert b"Complete Payment &amp; Unlock" in lib_pending.data

    with app.app_context(), tenant_context(org_a.id):
        po = TemplatePurchase.query.filter_by(
            organization_id=org_a.id, template_id=prem_id, status="initiated"
        ).first()
        assert po is not None
        po_id = po.id

    # 3. Cross-tenant isolation: Org B Admin gets 404 on Org A's checkout & confirm routes
    with client_b.session_transaction() as sess:
        sess["_user_id"] = str(admin_b_id)
    assert client_b.get(f"/admin/itinerary-templates/checkout/{po_id}").status_code == 404
    assert (
        client_b.post(
            f"/admin/itinerary-templates/checkout/{po_id}/confirm",
            data={"demo_confirm": "1"},
        ).status_code
        == 404
    )

    # 4. Org A completes payment on checkout -> unlocks template and hides Purchase button
    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(admin_a_id)
    confirm_resp = client_a.post(
        f"/admin/itinerary-templates/checkout/{po_id}/confirm",
        data={"demo_confirm": "1"},
        follow_redirects=True,
    )
    assert confirm_resp.status_code == 200
    assert b"is now unlocked in your template library" in confirm_resp.data
    assert b"Copy to Trek" in confirm_resp.data

    # Org B still sees template as locked for purchase
    with client_b.session_transaction() as sess:
        sess["_user_id"] = str(admin_b_id)
    lib_b = client_b.get("/admin/itinerary-templates")
    assert lib_b.status_code == 200
    assert b"Purchase &amp; Unlock" in lib_b.data
