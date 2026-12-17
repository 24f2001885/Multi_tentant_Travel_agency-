"""Integration tests for P16 sender identity lifecycle, meta-auditing, and cross-tenant isolation."""

from app.extensions import db
from app.models.organization import Organization
from app.models.platform_access_log import PlatformAccessLog
from app.models.tenant_sender_identity import TenantSenderIdentity
from app.tenancy.scoping import tenant_bypass, tenant_context


def test_sender_identity_request_verify_default_revoke_and_meta_audit(
    client_a, client_platform, org_a, org_b, platform_admin, make_user
):
    """Full lifecycle: Tenant requests -> Platform verifies/revokes/reassigns -> PlatformAccessLog written."""
    with tenant_bypass():
        admin_a = make_user(org_a, role="admin", email="sender_admin_a@a.example.com")
        org = db.session.get(Organization, org_a.id)
        org.tenant_admin_user_id = admin_a.id
        db.session.commit()

    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(admin_a.id)

    # 1. Tenant A requests an email identity
    resp_req = client_a.post(
        "/admin/sender-identities",
        data={
            "channel": "email",
            "kind": "email_from",
            "value": "treks@a.example.com",
        },
        follow_redirects=True,
    )
    assert resp_req.status_code == 200
    assert b"Awaiting Platform Admin" in resp_req.data

    with tenant_context(org_a.id):
        ident = TenantSenderIdentity.query.filter_by(value="treks@a.example.com").first()
        assert ident is not None
        assert ident.status == "pending"
        ident_id = ident.id

    # Cannot set pending identity as default
    resp_def_early = client_a.post(
        f"/admin/sender-identities/{ident_id}/default",
        data={"default_category": "campaign"},
        follow_redirects=True,
    )
    assert b"Only verified sender identities" in resp_def_early.data

    # 2. Platform Admin verifies the identity
    with client_platform.session_transaction() as sess:
        sess["platform_admin_id"] = str(platform_admin.id)

    resp_verify = client_platform.post(
        f"/platform/sender-identities/{ident_id}/verify",
        data={"notes": "SPF/DKIM verified"},
        follow_redirects=True,
    )
    assert resp_verify.status_code == 200
    assert b"verified" in resp_verify.data

    with tenant_bypass():
        refreshed = db.session.get(TenantSenderIdentity, ident_id)
        assert refreshed.status == "verified"
        log = PlatformAccessLog.query.filter_by(
            organization_id=org_a.id,
            action="sender_identity.verify:email:treks@a.example.com",
        ).first()
        assert log is not None

    # 3. Tenant A sets verified identity as default for campaign
    resp_def = client_a.post(
        f"/admin/sender-identities/{ident_id}/default",
        data={"default_category": "campaign"},
        follow_redirects=True,
    )
    assert resp_def.status_code == 200
    assert b"Updated default sender" in resp_def.data

    # 4. Platform Admin revokes and reassigns -> logged in PlatformAccessLog
    client_platform.post(
        f"/platform/sender-identities/{ident_id}/revoke",
        data={"reason": "Bounce spike"},
        follow_redirects=True,
    )
    with tenant_bypass():
        revoked = db.session.get(TenantSenderIdentity, ident_id)
        assert revoked.status == "revoked"
        assert revoked.is_default is False

    client_platform.post(
        f"/platform/sender-identities/{ident_id}/reassign",
        data={"target_organization_id": str(org_b.id)},
        follow_redirects=True,
    )
    with tenant_bypass():
        reassigned = db.session.get(TenantSenderIdentity, ident_id)
        assert reassigned.organization_id == org_b.id


def test_cross_tenant_sender_identity_isolation(client_a, client_b, org_a, org_b, make_user):
    """Tenant B cannot view or mutate Tenant A's sender identity (returns 404)."""
    with tenant_bypass():
        admin_a = make_user(org_a, role="admin", email="iso_sender_a@a.example.com")
        admin_b = make_user(org_b, role="admin", email="iso_sender_b@b.example.com")
        db.session.get(Organization, org_a.id).tenant_admin_user_id = admin_a.id
        db.session.get(Organization, org_b.id).tenant_admin_user_id = admin_b.id
        ident_a = TenantSenderIdentity(
            organization_id=org_a.id,
            channel="email",
            kind="email_from",
            value="secret_a@a.example.com",
            status="verified",
        )
        db.session.add(ident_a)
        db.session.commit()
        ident_a_id = ident_a.id

    with client_b.session_transaction() as sess:
        sess["_user_id"] = str(admin_b.id)

    resp_list_b = client_b.get("/admin/sender-identities")
    assert resp_list_b.status_code == 200
    assert b"secret_a@a.example.com" not in resp_list_b.data

    resp_mut_b = client_b.post(
        f"/admin/sender-identities/{ident_a_id}/default",
        data={"default_category": "all"},
    )
    assert resp_mut_b.status_code == 404
