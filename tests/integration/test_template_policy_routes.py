"""Integration tests for P17 Admin/Platform Template & Policy routes, WhatsApp gating, and cross-tenant isolation."""

from unittest.mock import patch

from app.extensions import db
from app.models.message_template import MessageTemplate
from app.models.organization import Organization
from app.services import auth_service, campaign_service, policy_service, template_service
from app.tenancy.scoping import tenant_context


def test_admin_template_crud_preview_and_cross_tenant_404(
    app, org_a, org_b, make_user, client_a, client_b, client_platform, platform_admin
):
    from app.models.message_template import MessageTemplateRequest
    from app.models.tenant_sender_identity import TenantSenderIdentity
    from app.services import sender_identity_service

    with app.app_context(), tenant_context(org_a.id):
        admin_a = make_user(org_a, role="admin", email="tpl_admin_a@example.com")
        db.session.get(Organization, org_a.id).tenant_admin_user_id = admin_a.id
        wa_ident = TenantSenderIdentity.query.filter_by(organization_id=org_a.id, channel="whatsapp").first()
        wa_ident.credentials_encrypted = sender_identity_service.encrypt_credentials(
            {"waba_id": "waba_int_a", "access_token": "tok_int_a"}
        )
        admin_a_id = admin_a.id
        db.session.commit()
    with app.app_context(), tenant_context(org_b.id):
        admin_b = make_user(org_b, role="admin", email="tpl_admin_b@example.com")
        db.session.get(Organization, org_b.id).tenant_admin_user_id = admin_b.id
        admin_b_id = admin_b.id
        db.session.commit()

    # Tenant Admin submits a template update request (does NOT directly activate override or hit Meta)
    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(admin_a_id)
    resp = client_a.post(
        "/admin/templates",
        data={
            "event_key": "booking_confirmed",
            "channel": "whatsapp",
            "body": "Booked {{ trek_name }} on {{ org_name }}.",
            "meta_template_name": "org_a_booking_wa_v1",
            "meta_category": "utility",
            "include_policy_footer": "on",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Submitted template update request for booking_confirmed" in resp.data

    with app.app_context(), tenant_context(org_a.id):
        assert MessageTemplate.query.filter_by(organization_id=org_a.id, event_key="booking_confirmed").first() is None
        req_a = MessageTemplateRequest.query.filter_by(organization_id=org_a.id, event_key="booking_confirmed").first()
        assert req_a is not None
        req_a_id = req_a.id

    # Platform Admin reviews, approves, submits to Meta, and syncs Meta status
    client_platform.post(
        "/platform/login",
        data={"email": platform_admin.email, "password": "change-me-platform-password"},
        follow_redirects=False,
    )
    with patch("app.services.template_service._meta_graph_submit_template", return_value=("meta_int_1", "pending")):
        app_resp = client_platform.post(
            f"/platform/templates/requests/{req_a_id}/approve",
            data={"submit_to_meta": "on", "reviewer_notes": "Approved & sent to Meta"},
            follow_redirects=True,
        )
    assert app_resp.status_code == 200
    assert b"Approved tenant template request" in app_resp.data

    with app.app_context(), tenant_context(org_a.id):
        tpl_a = MessageTemplate.query.filter_by(organization_id=org_a.id, event_key="booking_confirmed").first()
        assert tpl_a is not None
        assert tpl_a.meta_status == "pending"
        tpl_a_id = tpl_a.id

    with patch("app.services.template_service._meta_graph_fetch_template_status", return_value=("approved", None)):
        sync_resp = client_platform.post(
            f"/platform/templates/{tpl_a_id}/meta-sync",
            follow_redirects=True,
        )
    assert sync_resp.status_code == 200
    with app.app_context(), tenant_context(org_a.id):
        assert db.session.get(MessageTemplate, tpl_a_id).meta_status == "approved"

    # Preview returns safe JSON for Tenant A
    prev_resp = client_a.post(
        "/admin/templates/preview",
        data={"template_id": str(tpl_a_id)},
    )
    assert prev_resp.status_code == 200
    payload = prev_resp.get_json()
    assert payload["ok"] is True
    assert "Kedarkantha" in payload["body"]

    # Tenant A cannot directly call Meta submit/sync (403 Platform-only)
    assert client_a.post(f"/admin/templates/{tpl_a_id}/meta-submit").status_code == 403
    assert client_a.post(f"/admin/templates/{tpl_a_id}/meta-sync").status_code == 403

    # Tenant B cannot test-send, submit, or sync Tenant A's template (404)
    with client_b.session_transaction() as sess:
        sess["_user_id"] = str(admin_b_id)
    assert client_b.post(f"/admin/templates/{tpl_a_id}/test-send").status_code == 404
    assert client_b.post(f"/admin/templates/{tpl_a_id}/meta-submit").status_code == 404


def test_whatsapp_campaign_requires_approved_meta_template(app, org_a, make_user):
    with app.app_context(), tenant_context(org_a.id):
        admin = make_user(org_a, role="admin", email="wa_gate_admin@example.com")
        pending_tpl = template_service.save_template(
            org_id=org_a.id,
            event_key="campaign_marketing",
            channel="whatsapp",
            body="Spring offer {{ campaign_body }}",
            meta_template_name="pending_spring_offer",
            meta_category="marketing",
            meta_status="pending",
        )
        approved_tpl = template_service.save_template(
            org_id=org_a.id,
            event_key="review_request",
            channel="whatsapp",
            body="Share your review {{ trek_name }}",
            meta_template_name="approved_spring_offer",
            meta_category="marketing",
            meta_status="approved",
        )
        db.session.commit()

        try:
            campaign_service.create_campaign(
                actor=admin,
                org=org_a,
                channel="whatsapp",
                subject=None,
                template_body="Offer!",
                audience_filter={"is_active": True},
                provider_template_name=pending_tpl.meta_template_name,
            )
            assert False, "Pending Meta WhatsApp template should be blocked"
        except template_service.TemplateApprovalError:
            pass

        camp = campaign_service.create_campaign(
            actor=admin,
            org=org_a,
            channel="whatsapp",
            subject=None,
            template_body="Approved offer!",
            audience_filter={"is_active": True},
            provider_template_name=approved_tpl.meta_template_name,
        )
        assert camp.provider_template_name == "approved_spring_offer"


def test_public_policy_resolution_and_platform_defaults(app, org_a, client_a, client_platform, platform_admin):
    client_platform.post(
        "/platform/login",
        data={"email": platform_admin.email, "password": "change-me-platform-password"},
        follow_redirects=False,
    )
    resp = client_platform.post(
        "/platform/policies",
        data={"policy_type": "refund", "title": "Global Refund Rules", "body": "Platform 7-day refund baseline."},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Global Refund Rules" in resp.data

    pub_resp = client_a.get("/policies/refund")
    assert pub_resp.status_code == 200
    assert b"Platform 7-day refund baseline." in pub_resp.data

    with app.app_context(), tenant_context(org_a.id):
        policy_service.publish_policy(org_a.id, "refund", "Tenant A Refunds", "Org A 48-hour express refund.")
        db.session.commit()

    pub_override = client_a.get("/policies/refund")
    assert pub_override.status_code == 200
    assert b"Org A 48-hour express refund." in pub_override.data


def test_platform_default_templates_seed_edit_and_custom_shared_across_tenants(
    app, org_a, org_b, make_user, client_a, client_platform, platform_admin
):
    with app.app_context(), tenant_context(org_a.id):
        admin_a = make_user(org_a, role="admin", email="tpl_shared_admin_a@example.com")
        db.session.get(Organization, org_a.id).tenant_admin_user_id = admin_a.id
        admin_a_id = admin_a.id
        db.session.commit()

    client_platform.post(
        "/platform/login",
        data={"email": platform_admin.email, "password": "change-me-platform-password"},
        follow_redirects=False,
    )
    get_resp = client_platform.get("/platform/templates")
    assert get_resp.status_code == 200
    assert b"js-edit-template" in get_resp.data
    assert b"Platform-Governed Templates" in get_resp.data

    # Edit seeded platform default booking_confirmed
    edit_resp = client_platform.post(
        "/platform/templates",
        data={
            "event_key": "booking_confirmed",
            "channel": "email",
            "subject": "Global Default Confirmed: {{ trek_name }}",
            "body": "Hello {{ first_name }}, shared global message for {{ trek_name }}.",
            "include_policy_footer": "on",
        },
        follow_redirects=True,
    )
    assert edit_resp.status_code == 200
    assert b"Global Default Confirmed" in edit_resp.data

    # Add a custom platform default message
    add_resp = client_platform.post(
        "/platform/templates",
        data={
            "event_key": "booking_confirmed",
            "custom_event_key": "trek_reminder_24h",
            "channel": "email",
            "subject": "24h Trek Reminder: {{ trek_name }}",
            "body": "Hi {{ first_name }}, get ready for {{ trek_name }}!",
            "include_policy_footer": "on",
        },
        follow_redirects=True,
    )
    assert add_resp.status_code == 200
    assert b"trek_reminder_24h" in add_resp.data

    # Both tenants resolve the updated shared default and custom default
    with app.app_context():
        assert template_service.resolve_template(org_a.id, "booking_confirmed", "email").subject == (
            "Global Default Confirmed: {{ trek_name }}"
        )
        assert template_service.resolve_template(org_b.id, "booking_confirmed", "email").subject == (
            "Global Default Confirmed: {{ trek_name }}"
        )
        assert template_service.resolve_template(org_b.id, "trek_reminder_24h", "email", allow_custom=True) is not None

    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(admin_a_id)
    admin_get = client_a.get("/admin/templates")
    assert admin_get.status_code == 200
    assert b"js-edit-template" in admin_get.data
    assert b"trek_reminder_24h" in admin_get.data
    assert b"Platform Governance" in admin_get.data


def test_platform_messages_filter_by_tenant_and_channel(app, org_a, org_b, client_platform, platform_admin):
    from app.models.message_log import MessageLog

    with app.app_context(), tenant_context(org_a.id):
        db.session.add(
            MessageLog(
                organization_id=org_a.id,
                channel="email",
                category="booking",
                template_key="booking_confirmed",
                recipient_address="alpha_msg@example.com",
                status="sent",
            )
        )
        db.session.commit()
    with app.app_context(), tenant_context(org_b.id):
        db.session.add(
            MessageLog(
                organization_id=org_b.id,
                channel="sms",
                category="otp",
                template_key="otp_verification",
                recipient_address="beta_msg@example.com",
                status="sent",
            )
        )
        db.session.commit()

    client_platform.post(
        "/platform/login",
        data={"email": platform_admin.email, "password": "change-me-platform-password"},
        follow_redirects=False,
    )

    all_resp = client_platform.get("/platform/messages")
    assert all_resp.status_code == 200
    assert b"Filter by Tenant" in all_resp.data
    assert b"alpha_msg@example.com" in all_resp.data
    assert b"beta_msg@example.com" in all_resp.data

    org_a_resp = client_platform.get(f"/platform/messages?org_id={org_a.id}")
    assert org_a_resp.status_code == 200
    assert b"alpha_msg@example.com" in org_a_resp.data
    assert b"beta_msg@example.com" not in org_a_resp.data

    org_b_resp = client_platform.get(f"/platform/messages?org_id={org_b.id}&channel=sms&category=otp")
    assert org_b_resp.status_code == 200
    assert b"beta_msg@example.com" in org_b_resp.data
    assert b"alpha_msg@example.com" not in org_b_resp.data

    invalid_resp = client_platform.get("/platform/messages?org_id=not-a-uuid")
    assert invalid_resp.status_code == 200


def test_platform_and_agency_independent_policy_version_history(
    app, org_a, org_b, make_user, client_a, client_b, client_platform, platform_admin
):
    from app.models.policy import Policy

    with app.app_context(), tenant_context(org_a.id):
        admin_a = make_user(org_a, role="admin", email="pol_hist_a@example.com")
        db.session.get(Organization, org_a.id).tenant_admin_user_id = admin_a.id
        admin_a_id = admin_a.id
        db.session.commit()
    with app.app_context(), tenant_context(org_b.id):
        admin_b = make_user(org_b, role="admin", email="pol_hist_b@example.com")
        db.session.get(Organization, org_b.id).tenant_admin_user_id = admin_b.id
        db.session.commit()

    # 1. Platform Admin publishes global privacy default
    with client_platform.session_transaction() as sess:
        sess["platform_admin_id"] = str(platform_admin.id)

    resp_gd = client_platform.post(
        "/platform/policies",
        data={
            "action": "publish",
            "org_id": "",
            "policy_type": "privacy",
            "title": "Global Privacy Baseline",
            "body": "Platform baseline privacy policy body.",
        },
        follow_redirects=True,
    )
    assert resp_gd.status_code == 200
    assert b"Platform baseline privacy policy body." in resp_gd.data

    # 2. Platform Admin updates Org A's independent privacy policy twice (v1 -> v2)
    for idx in (1, 2):
        r_org_a = client_platform.post(
            "/platform/policies",
            data={
                "action": "publish",
                "org_id": str(org_a.id),
                "policy_type": "privacy",
                "title": f"Org A Privacy v{idx}",
                "body": f"Org A privacy rules version {idx}.",
            },
            follow_redirects=True,
        )
        assert r_org_a.status_code == 200
    assert b"Org A privacy rules version 2." in r_org_a.data
    assert b"Platform baseline privacy policy body." not in r_org_a.data

    # 3. Org A Admin publishes v3 via /admin/policies, sees v1/v2/v3, then restores v1 as v4
    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(admin_a_id)

    r_a3 = client_a.post(
        "/admin/policies",
        data={
            "action": "publish",
            "policy_type": "privacy",
            "title": "Org A Privacy v3",
            "body": "Org A agency-authored v3.",
        },
        follow_redirects=True,
    )
    assert r_a3.status_code == 200
    assert b"Agency Saved Versions (3 preserved, none deleted)" in r_a3.data

    with app.app_context(), tenant_context(org_a.id):
        v1_row = Policy.query.filter_by(organization_id=org_a.id, policy_type="privacy", version=1).first()
        assert v1_row is not None
        v1_id = str(v1_row.id)

    r_restore = client_a.post(
        "/admin/policies",
        data={"action": "restore", "version_id": v1_id},
        follow_redirects=True,
    )
    assert r_restore.status_code == 200
    assert b"Restored privacy policy as new saved version v4." in r_restore.data
    assert b"Agency Saved Versions (4 preserved, none deleted)" in r_restore.data

    # Verify Org A public /privacy serves restored v1 text while Org B still serves global baseline
    pub_a = client_a.get("/privacy")
    assert pub_a.status_code == 200
    assert b"Org A privacy rules version 1." in pub_a.data

    pub_b = client_b.get("/privacy")
    assert pub_b.status_code == 200
    assert b"Platform baseline privacy policy body." in pub_b.data

    # 4. Revert Org A to platform default without deleting any of its 4 historical versions
    r_revert = client_a.post(
        "/admin/policies",
        data={"action": "revert_default", "policy_type": "privacy"},
        follow_redirects=True,
    )
    assert r_revert.status_code == 200
    assert b"Agency Saved Versions (4 preserved, none deleted)" in r_revert.data

    pub_a_after = client_a.get("/privacy")
    assert pub_a_after.status_code == 200
    assert b"Platform baseline privacy policy body." in pub_a_after.data

    with app.app_context():
        saved_versions = (
            Policy.query.filter_by(organization_id=org_a.id, policy_type="privacy")
            .order_by(Policy.version.asc())
            .all()
        )
        assert [p.version for p in saved_versions] == [1, 2, 3, 4]


def test_platform_and_tenant_variant_branches_with_tenant_approval(
    app, org_a, org_b, make_user, client_a, client_b, client_platform, platform_admin
):
    from app.models.message_template import MessageTemplateRequest

    with app.app_context(), tenant_context(org_a.id):
        admin_a = make_user(org_a, role="admin", email="var_admin_a@example.com")
        db.session.get(Organization, org_a.id).tenant_admin_user_id = admin_a.id
        admin_a_id = admin_a.id
        db.session.commit()
    with app.app_context(), tenant_context(org_b.id):
        admin_b = make_user(org_b, role="admin", email="var_admin_b@example.com")
        db.session.get(Organization, org_b.id).tenant_admin_user_id = admin_b.id
        admin_b_id = admin_b.id
        db.session.commit()

    with client_platform.session_transaction() as sess:
        sess["platform_admin_id"] = str(platform_admin.id)

    # 1. Platform saves baseline m1 for otp/sms
    r_m1 = client_platform.post(
        "/platform/templates",
        data={
            "event_key": "otp",
            "channel": "sms",
            "body": "Baseline m1 OTP is {{ otp_code }}",
            "variant_label": "m1",
        },
        follow_redirects=True,
    )
    assert r_m1.status_code == 200
    assert b"Baseline m1 OTP" in r_m1.data

    # 2. Platform proposes m1.1 specifically for Org A -> stays awaiting_tenant_approval
    r_prop_a = client_platform.post(
        "/platform/templates",
        data={
            "org_id": str(org_a.id),
            "event_key": "otp",
            "channel": "sms",
            "variant_label": "m1.1",
            "body": "Org A custom m1.1 OTP: {{ otp_code }}",
        },
        follow_redirects=True,
    )
    assert r_prop_a.status_code == 200
    assert b"Tenant Admin approves it" in r_prop_a.data

    with app.app_context(), tenant_context(org_a.id):
        # Still resolves m1 until Tenant A explicitly approves
        assert "Baseline m1" in template_service.resolve_template(org_a.id, "otp", "sms").body
        req_a = MessageTemplateRequest.query.filter_by(organization_id=org_a.id, event_key="otp", channel="sms").first()
        assert req_a is not None and req_a.status == "awaiting_tenant_approval"
        req_a_id = req_a.id

    # Cross-tenant isolation: Org B cannot approve Org A's proposal
    with client_b.session_transaction() as sess:
        sess["_user_id"] = str(admin_b_id)
    assert client_b.post(f"/admin/templates/requests/{req_a_id}/tenant-approve").status_code == 404

    # 3. Tenant A approves m1.1 on /admin/templates -> activates m1.1 for Org A only
    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(admin_a_id)
    view_a = client_a.get("/admin/templates")
    assert b"Message Changes Awaiting Your Tenant Approval" in view_a.data

    app_a = client_a.post(
        f"/admin/templates/requests/{req_a_id}/tenant-approve",
        follow_redirects=True,
    )
    assert app_a.status_code == 200
    assert b"m1.1" in app_a.data

    # 4. Org B creates its own variant m1.2 via request + platform approval -> m1, m1.1, m1.2 all coexist cleanly
    with client_b.session_transaction() as sess:
        sess["_user_id"] = str(admin_b_id)
    client_b.post(
        "/admin/templates",
        data={
            "event_key": "otp",
            "channel": "sms",
            "variant_label": "m1.2",
            "body": "Org B variant m1.2 OTP: {{ otp_code }}",
        },
        follow_redirects=True,
    )
    with app.app_context(), tenant_context(org_b.id):
        req_b = MessageTemplateRequest.query.filter_by(organization_id=org_b.id, event_key="otp", channel="sms").first()
        req_b_id = req_b.id
    client_platform.post(f"/platform/templates/requests/{req_b_id}/approve", follow_redirects=True)

    with app.app_context():
        assert template_service.resolve_template(org_a.id, "otp", "sms").variant_label == "m1.1"
        assert template_service.resolve_template(org_b.id, "otp", "sms").variant_label == "m1.2"
        assert template_service.resolve_template(None, "otp", "sms").variant_label == "m1"

    pf_page = client_platform.get("/platform/templates")
    assert pf_page.status_code == 200
    assert b"m1.1" in pf_page.data
    assert b"m1.2" in pf_page.data
    assert b"Update Existing Message" in pf_page.data
    assert b"Create New Event / Custom Message" in pf_page.data

    # 5. Tenant Admin explicitly switches between 'update_existing' and 'request_new'
    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(admin_a_id)

    tpl_page = client_a.get("/admin/templates")
    assert tpl_page.status_code == 200
    assert b"Update Existing Message" in tpl_page.data
    assert b"Request New Event / Custom Message" in tpl_page.data

    # Submitting request_new with empty custom_event_key fails cleanly
    empty_new = client_a.post(
        "/admin/templates",
        data={"request_mode": "request_new", "custom_event_key": "", "channel": "email", "body": "Hi"},
        follow_redirects=True,
    )
    assert empty_new.status_code == 200
    assert b"Please enter a New System Event Key" in empty_new.data

    # Submitting request_new with a brand-new event creates a custom request cleanly
    ok_new = client_a.post(
        "/admin/templates",
        data={
            "request_mode": "request_new",
            "custom_event_key": "gear_rental_reminder",
            "channel": "email",
            "subject": "Gear Rental Checklist for {{ trek_name }}",
            "body": "Hi {{ first_name }}, remember crampons for {{ trek_name }}.",
        },
        follow_redirects=True,
    )
    assert ok_new.status_code == 200
    assert b"gear_rental_reminder" in ok_new.data
