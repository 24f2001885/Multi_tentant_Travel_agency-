"""Integration tests for P17 Admin/Platform Template & Policy routes, WhatsApp gating, and cross-tenant isolation."""

from unittest.mock import patch

from app.extensions import db
from app.models.message_template import MessageTemplate
from app.models.organization import Organization
from app.services import auth_service, campaign_service, policy_service, template_service
from app.tenancy.scoping import tenant_context


def test_admin_template_crud_preview_and_cross_tenant_404(app, org_a, org_b, make_user, client_a, client_b):
    with app.app_context(), tenant_context(org_a.id):
        admin_a = make_user(org_a, role="admin", email="tpl_admin_a@example.com")
        db.session.get(Organization, org_a.id).tenant_admin_user_id = admin_a.id
        admin_a_id = admin_a.id
        db.session.commit()
    with app.app_context(), tenant_context(org_b.id):
        admin_b = make_user(org_b, role="admin", email="tpl_admin_b@example.com")
        db.session.get(Organization, org_b.id).tenant_admin_user_id = admin_b.id
        admin_b_id = admin_b.id
        db.session.commit()

    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(admin_a_id)
    resp = client_a.post(
        "/admin/templates",
        data={
            "event_key": "booking_confirmed",
            "channel": "email",
            "subject": "Hi {{ first_name }} confirmed!",
            "body": "Booked {{ trek_name }} on {{ org_name }}.",
            "action_button_label": "View booking",
            "action_button_url_var": "booking_url",
            "include_policy_footer": "on",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Saved tenant override for booking_confirmed" in resp.data

    with app.app_context():
        tpl_a = MessageTemplate.query.filter_by(organization_id=org_a.id, event_key="booking_confirmed").first()
        assert tpl_a is not None
        tpl_a_id = tpl_a.id

    # Preview returns safe JSON
    prev_resp = client_a.post(
        "/admin/templates/preview",
        data={"template_id": str(tpl_a_id)},
    )
    assert prev_resp.status_code == 200
    payload = prev_resp.get_json()
    assert payload["ok"] is True
    assert "Kedarkantha" in payload["body"]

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
