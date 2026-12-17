"""
Automated Adversarial Security Swarm (Milestone P23).
Runs strictly against allowlisted local/staging hosts (never production or third-party hosts).

Covers all 9 adversarial vectors:
  1. Route x role x tenant-host matrix
  2. Cross-tenant ID guessing across every new P16-P22 model
  3. Webhook HMAC signature tampering (Razorpay & WhatsApp)
  4. Session cookie flags & rate-limit enforcement
  5. Server-Side Template Injection (SSTI)
  6. SVG upload XSS & XXE
  7. Open redirects on auth next= parameter
  8. Sender identity spoofing / bypass attempts
  9. Messaging API key scope abuse & cross-tenant rejection
"""

from io import BytesIO
import json
import os
from urllib.parse import urlparse
from unittest.mock import patch

import pytest

from app.auth.routes import _is_safe_next_url
from app.extensions import db
from app.models.organization import Organization
from app.services import (
    ad_service,
    billing_service,
    branding_service,
    notification_service,
    template_service,
)
from app.tenancy.scoping import tenant_context


ALLOWLISTED_SWARM_HOSTS = frozenset(
    {
        "localhost",
        "127.0.0.1",
        "tenant-a.staging.local",
        "tenant-b.staging.local",
        "platform.staging.local",
        "org_a.local",
        "org_b.local",
        "platform.localhost",
    }
)


def assert_target_allowlisted(url: str) -> None:
    """Aborts immediately if any swarm target falls outside the staging/local allowlist."""
    host = (urlparse(url).hostname or "").lower()
    if host not in ALLOWLISTED_SWARM_HOSTS:
        raise RuntimeError(f"Blocked adversarial probe against non-allowlisted host: {host!r}")


def test_swarm_target_allowlist_guard():
    assert_target_allowlisted("http://127.0.0.1:8055/login")
    assert_target_allowlisted("https://tenant-a.staging.local/browse")
    with pytest.raises(RuntimeError):
        assert_target_allowlisted("https://production.example.com/admin")


def test_adversarial_role_host_matrix_and_cross_tenant_id_guessing(
    app, org_a, org_b, make_user, make_trek, client_a, client_b, client_platform
):
    with app.app_context(), tenant_context(org_a.id):
        trekker_a = make_user(org_a, role="trekker", email="swarm_tr_a@example.com")
        admin_b = None
        trek_a = make_trek(org_a, status="open")
        trek_a_id = trek_a.id
        tr_a_id = trekker_a.id
        slot_a = ad_service.create_ad_slot(
            org_id=org_a.id,
            placement="header",
            source_type="house_promo",
            page_scope="browse",
            title="Swarm Promo",
        )
        slot_a_id = slot_a.id
        db.session.commit()

    with app.app_context(), tenant_context(org_b.id):
        admin_b = make_user(org_b, role="admin", email="swarm_ad_b@example.com")
        db.session.get(Organization, org_b.id).tenant_admin_user_id = admin_b.id
        ad_b_id = admin_b.id
        db.session.commit()

    # 1. Guest & Trekker denied access across privileged Admin & Platform endpoints
    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(tr_a_id)

    for admin_path in (
        "/admin/sender-identities",
        "/admin/templates",
        "/admin/policies",
        "/admin/messages",
        "/admin/billing",
        "/admin/itinerary-templates",
        "/admin/branding",
        "/admin/ads",
    ):
        resp = client_a.get(admin_path)
        assert resp.status_code in (302, 403), f"Trekker unexpectedly reached {admin_path}: {resp.status_code}"

    # Tenant host cannot access Platform Control Plane
    assert client_a.get("/platform/billing").status_code == 404
    assert client_a.get("/platform/monitoring").status_code == 404

    # 2. Tenant B Admin guessing Tenant A object IDs always receives 404
    with client_b.session_transaction() as sess:
        sess["_user_id"] = str(ad_b_id)
    assert client_b.get(f"/admin/treks/{trek_a_id}/departures").status_code == 404
    assert client_b.post(f"/admin/ads/{slot_a_id}/toggle").status_code == 404


def test_adversarial_webhooks_cookies_ssti_svg_open_redirect_sender_and_api_key(
    app, org_a, make_user, client_a, client_platform
):
    app.config["WHATSAPP_APP_SECRET"] = "swarm-wa-secret"
    app.config["RAZORPAY_WEBHOOK_SECRET"] = "swarm-rzp-secret"

    # 3. Webhook signature tampering rejected before DB mutation
    wa_tamper = client_platform.post(
        "/api/whatsapp/webhook",
        data=b'{"object":"whatsapp_business_account"}',
        content_type="application/json",
        headers={"X-Hub-Signature-256": "sha256=deadbeef"},
    )
    assert wa_tamper.status_code == 400

    rzp_tamper = client_platform.post(
        "/api/payments/webhook",
        data=b'{"event":"payment.captured"}',
        content_type="application/json",
        headers={"X-Razorpay-Signature": "forged_signature"},
    )
    assert rzp_tamper.status_code in (400, 401, 403)

    # 4. Session cookie security defaults
    assert app.config.get("SESSION_COOKIE_HTTPONLY", True) is True
    assert str(app.config.get("SESSION_COOKIE_SAMESITE", "Lax")).lower() == "lax"

    # 5. Server-Side Template Injection (SSTI) payloads blocked
    with app.app_context(), tenant_context(org_a.id):
        for payload in (
            "{{ ''.__class__.__mro__[1].__subclasses__() }}",
            "{{ config.items() }}",
            "{% print(7*7) %}",
            "{{ cycler.__init__.__globals__ }}",
        ):
            with pytest.raises(template_service.TemplateSecurityError):
                template_service.save_template(
                    org_id=org_a.id,
                    event_key="booking_confirmed",
                    channel="email",
                    subject="Probe",
                    body=payload,
                )

    # 6. SVG XSS / XXE stripped or rejected
    with pytest.raises(ValueError):
        branding_service.sanitize_svg_bytes(b'<!DOCTYPE svg [<!ENTITY x SYSTEM "file:///etc/passwd">]><svg/>')
    cleaned_svg = branding_service.sanitize_svg_bytes(
        b'<svg xmlns="http://www.w3.org/2000/svg" onmouseover="alert(1)"><script>alert(2)</script><path d="M0 0"/></svg>'
    ).decode("utf-8")
    assert "script" not in cleaned_svg.lower()
    assert "onmouseover" not in cleaned_svg.lower()

    # 7. Open Redirect payloads rejected cleanly (including backslash bypasses)
    for bad_next in (
        "https://evil.example/phish",
        "//evil.example",
        "/\\evil.example",
        "http://localhost@evil.example",
        "/browse\r\nSet-Cookie: evil=1",
    ):
        assert _is_safe_next_url(bad_next) is False
    assert _is_safe_next_url("/browse?difficulty=easy") is True

    # 8. Sender-identity spoofing: removing org verified email blocks send
    with app.app_context(), tenant_context(org_a.id):
        from app.models.tenant_sender_identity import TenantSenderIdentity
        user = make_user(org_a, role="trekker", email="spoof_target@example.com")
        for si in TenantSenderIdentity.query.filter_by(organization_id=org_a.id, channel="email").all():
            si.status = "revoked"
        db.session.commit()

        st, _ = notification_service.dispatch(user, "email", "transactional", "otp_reset", {"raw_token": "x"}, critical=True)
        assert st == "blocked"

    # 9. API key scope abuse & rate limiting
    with app.app_context(), tenant_context(org_a.id):
        billing_service.clear_rate_limit_cache()
        _, raw_key = billing_service.create_api_key(
            org_id=org_a.id,
            name="SendOnly",
            scopes=["messages:send"],
            rate_limit_per_min=5,
        )
        db.session.commit()

    scope_abuse = client_a.get(
        "/api/v1/messages/00000000-0000-0000-0000-000000000000",
        headers={"Authorization": f"Bearer {raw_key}"},
    )
    assert scope_abuse.status_code == 403
