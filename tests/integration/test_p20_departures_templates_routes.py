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
