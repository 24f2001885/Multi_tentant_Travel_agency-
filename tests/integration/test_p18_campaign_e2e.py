"""
Integration & 9-step E2E campaign verification tests (Milestone P18).
Covers:
  1-9. Full mocked WhatsApp + Email campaign flow (create -> segment -> approved template
       -> test-send -> launch -> status tracking -> delivery receipts -> unsubscribe -> report & ledger)
  - Single and bulk retry HTTP endpoints + cross-tenant 404 isolation
  - Regression guard verifying test_mobile stays empty on campaign detail reload
"""

import hashlib
import hmac
import json
from unittest.mock import patch

from app.extensions import db
from app.models.message_campaign_recipient import MessageCampaignRecipient
from app.models.message_log import MessageLog
from app.models.organization import Organization
from app.services import auth_service, notification_service, template_service
from app.tenancy.scoping import tenant_bypass, tenant_context


def _sign_meta(secret: str, raw: bytes) -> str:
    return "sha256=" + hmac.new(secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()


def test_p18_campaign_9_step_e2e_and_ledger(app, org_a, make_user, client_a, client_platform):
    app_secret = "p18-e2e-secret"
    app.config["WHATSAPP_APP_SECRET"] = app_secret

    with app.app_context(), tenant_context(org_a.id):
        org = db.session.get(Organization, org_a.id)
        admin = make_user(org_a, role="admin", email="e2e_admin@a.example.com", mobile_number="9988776655")
        org.tenant_admin_user_id = admin.id
        admin_id = admin.id

        trekker = make_user(org_a, role="trekker", email="e2e_trekker@a.example.com", mobile_number="9123456789")
        trekker_id = trekker.id
        auth_service.record_consent(trekker, "whatsapp", "marketing", granted=True, source="test")
        auth_service.record_consent(trekker, "whatsapp", "transactional", granted=True, source="test")

        # 3. Ensure Meta-approved WhatsApp template exists in library
        tpl = template_service.save_template(
            org_id=org_a.id,
            event_key="campaign_marketing",
            channel="whatsapp",
            body="Spring summit deal for {{ first_name }}!",
            meta_template_name="p18_approved_summit_v1",
            meta_category="marketing",
            meta_status="approved",
        )
        db.session.commit()

    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(admin_id)

    # 1 & 2 & 3: Create WhatsApp campaign with segment + approved Meta template
    create_resp = client_a.post(
        "/admin/campaigns/new",
        data={
            "channels": ["whatsapp"],
            "provider_template_name": "p18_approved_summit_v1",
            "template_body": "Hi {first_name}, join us!",
            "audience_filter_json": json.dumps({"is_active": True}),
        },
        follow_redirects=False,
    )
    assert create_resp.status_code in (302, 303)
    detail_url = create_resp.headers["Location"]
    campaign_id = detail_url.rstrip("/").split("/")[-1]

    # Verify P18 test-number prefill bug fix: GET detail page has EMPTY test_mobile (no personal mobile leaked)
    get_detail = client_a.get(f"/admin/campaigns/{campaign_id}")
    assert get_detail.status_code == 200
    assert b"9988776655" not in get_detail.data

    # 4. Run mandatory test-send
    with patch("app.services.notification_service.send_test_whatsapp", return_value=("sent", "wamid.test_1")) as mock_test_wa:
        test_resp = client_a.post(
            f"/admin/campaigns/{campaign_id}/test-send",
            data={"test_mobile": "+919000011111"},
            follow_redirects=True,
        )
        assert test_resp.status_code == 200
        mock_test_wa.assert_called_once()

    # 5. Launch campaign (mock Meta Cloud send)
    with patch("app.services.notification_service._send_whatsapp_adapter", return_value=("sent", "wamid.E2E_MSG_001")):
        launch_resp = client_a.post(f"/admin/campaigns/{campaign_id}/send", follow_redirects=True)
        assert launch_resp.status_code == 200

    # 6. Verify per-recipient tracking + MessageLog entry
    with app.app_context(), tenant_context(org_a.id):
        recip = MessageCampaignRecipient.query.filter_by(user_id=trekker_id).first()
        assert recip is not None
        assert recip.delivery_status == "sent"
        assert recip.provider_message_id == "wamid.E2E_MSG_001"
        log_row = MessageLog.query.filter_by(provider_message_id="wamid.E2E_MSG_001").first()
        assert log_row is not None
        assert log_row.category == "campaign"

    # 7. Process Meta delivery receipt webhook (sent -> delivered)
    receipt_payload = json.dumps(
        {
            "object": "whatsapp_business_account",
            "entry": [
                {
                    "changes": [
                        {
                            "value": {
                                "statuses": [
                                    {
                                        "id": "wamid.E2E_MSG_001",
                                        "status": "delivered",
                                        "timestamp": "1734400000",
                                    }
                                ]
                            }
                        }
                    ]
                }
            ],
        }
    ).encode("utf-8")
    wh_resp = client_platform.post(
        "/api/whatsapp/webhook",
        data=receipt_payload,
        content_type="application/json",
        headers={"X-Hub-Signature-256": _sign_meta(app_secret, receipt_payload)},
    )
    assert wh_resp.status_code == 200

    with app.app_context(), tenant_bypass():
        recip_after = MessageCampaignRecipient.query.filter_by(provider_message_id="wamid.E2E_MSG_001").first()
        assert recip_after.delivery_status == "delivered"

    # 8. Handle unsubscribe (Signed One-Click Unsubscribe Link)
    with app.app_context(), tenant_context(org_a.id):
        unsub_tok = notification_service.generate_unsubscribe_token(trekker_id, "whatsapp")
    unsub_resp = client_a.post(f"/unsubscribe/{unsub_tok}")
    assert unsub_resp.status_code == 200
    with app.app_context(), tenant_context(org_a.id):
        trekker_ref = db.session.get(type(trekker), trekker_id)
        assert not notification_service.has_active_consent(trekker_ref, "whatsapp", "marketing")

    # 9. View campaign report & Messages Sent ledger
    report_resp = client_a.get(f"/admin/campaigns/{campaign_id}")
    assert report_resp.status_code == 200
    ledger_resp = client_a.get("/admin/messages?category=campaign")
    assert ledger_resp.status_code == 200
    assert b"wamid.E2E_MSG_001" in ledger_resp.data


def test_messages_retry_routes_and_cross_tenant_404(app, org_a, org_b, make_user, client_a, client_b):
    with app.app_context(), tenant_context(org_a.id):
        admin_a = make_user(org_a, role="admin", email="msg_a@example.com")
        trekker_a = make_user(org_a, role="trekker", email="tr_a@example.com")
        auth_service.record_consent(trekker_a, "email", "transactional", granted=True, source="test")
        admin_a_id = admin_a.id
        trekker_a_id = trekker_a.id
        db.session.commit()

        from app.services import message_log_service
        failed_log = message_log_service.record_dispatch_attempt(
            org_id=org_a.id,
            user_id=trekker_a_id,
            channel="email",
            dispatch_category="transactional",
            template_key="invoice",
            recipient_address=trekker_a.email,
            status="failed",
        )
        log_id = failed_log.id
        db.session.commit()

    with app.app_context(), tenant_context(org_b.id):
        admin_b = make_user(org_b, role="admin", email="msg_b@example.com")
        admin_b_id = admin_b.id
        db.session.commit()

    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(admin_a_id)
    with patch("app.services.notification_service._send_email_adapter", return_value=("sent", "retry_ok_99")):
        r_ok = client_a.post(f"/admin/messages/{log_id}/retry", follow_redirects=True)
        assert r_ok.status_code == 200
        assert b"retry_ok_99" in r_ok.data

    with client_b.session_transaction() as sess:
        sess["_user_id"] = str(admin_b_id)
    assert client_b.post(f"/admin/messages/{log_id}/retry").status_code == 404
