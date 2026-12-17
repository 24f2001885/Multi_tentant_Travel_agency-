"""Integration tests for P15 forced password change and human-readable role UI."""

from app.extensions import db
from app.models.organization import Organization
from app.models.platform_admin import PlatformAdmin
from app.models.staff_profile import StaffProfile
from app.services import rbac_service
from app.tenancy.scoping import tenant_bypass, tenant_context


def test_platform_admin_forced_password_change_flow(client_platform, app):
    """Seeded PlatformAdmin with must_reset_password=True must rotate password before dashboard access."""
    with app.app_context(), tenant_bypass():
        admin = PlatformAdmin(
            name="Forced Reset Owner",
            email="forced_owner@platform.local",
            is_active=True,
            must_reset_password=True,
        )
        admin.set_password("PlatformOwnerPass123!")
        db.session.add(admin)
        db.session.commit()

    # Login redirects to /platform/forced-password-change
    resp = client_platform.post(
        "/platform/login",
        data={"email": "forced_owner@platform.local", "password": "PlatformOwnerPass123!"},
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert "/platform/forced-password-change" in resp.location

    # Dashboard blocked until password rotated
    resp_dash = client_platform.get("/platform/dashboard", follow_redirects=False)
    assert resp_dash.status_code == 302
    assert "/platform/forced-password-change" in resp_dash.location

    # Complete forced password change
    resp_reset = client_platform.post(
        "/platform/forced-password-change",
        data={"new_password": "RotatedStrongPass99!", "confirm_password": "RotatedStrongPass99!"},
        follow_redirects=True,
    )
    assert resp_reset.status_code == 200
    assert b"Platform Console" in resp_reset.data

    with app.app_context(), tenant_bypass():
        refreshed = PlatformAdmin.query.filter_by(email="forced_owner@platform.local").first()
        assert refreshed.must_reset_password is False
        assert refreshed.check_password("RotatedStrongPass99!")


def test_grouped_role_form_and_plain_english_summary(client_a, org_a, make_user):
    """Role builder groups readable labels with key tooltips; summary page renders plain English."""
    with tenant_bypass():
        rbac_service.seed_catalog()
        owner = make_user(org_a, role="admin", email="p15_owner@a.example.com")
        org = db.session.get(Organization, org_a.id)
        org.tenant_admin_user_id = owner.id
        role = rbac_service.create_role(
            actor=owner,
            org=org,
            name="Trail Support Lead",
            capability_keys=["treks.manage_assigned", "tickets.view", "tickets.respond"],
        )
        db.session.commit()
        role_id = role.id

    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(owner.id)

    # Role form displays grouped labels and raw key in tooltip
    resp_new = client_a.get("/admin/roles/new")
    assert resp_new.status_code == 200
    assert b"Manage assigned treks" in resp_new.data
    assert b"System key: treks.manage_assigned" in resp_new.data
    assert b"Treks" in resp_new.data
    assert b"Bookings" in resp_new.data

    # Summary page lists plain-English permissions and protected boundaries
    resp_summary = client_a.get(f"/admin/roles/{role_id}/summary")
    assert resp_summary.status_code == 200
    assert b"What can" in resp_summary.data
    assert b"Trail Support Lead" in resp_summary.data
    assert b"Manage assigned treks" in resp_summary.data
    assert b"Reply to support tickets" in resp_summary.data
    assert b"Restricted Actions (Tenant Admin Only)" in resp_summary.data


def test_staff_profile_shows_my_permissions(client_a, org_a, make_user):
    """Logged-in staff member sees their assigned role and plain-English permissions on /staff/profile."""
    with tenant_bypass():
        rbac_service.seed_catalog()
        owner = make_user(org_a, role="admin", email="p15_owner2@a.example.com")
        staff = make_user(org_a, role="staff", email="p15_staff@a.example.com")
        org = db.session.get(Organization, org_a.id)
        org.tenant_admin_user_id = owner.id
        role = rbac_service.create_role(
            actor=owner,
            org=org,
            name="Content Guide",
            capability_keys=["treks.edit_content", "tickets.view"],
        )
        db.session.flush()
        profile = StaffProfile(
            organization_id=org_a.id,
            user_id=staff.id,
            role_id=role.id,
            approval_status="approved",
        )
        db.session.add(profile)
        db.session.commit()

    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(staff.id)

    resp = client_a.get("/staff/profile")
    assert resp.status_code == 200
    assert b"My Permissions" in resp.data
    assert b"Content Guide" in resp.data
    assert b"Edit trek itineraries" in resp.data
    assert b"View support tickets" in resp.data
