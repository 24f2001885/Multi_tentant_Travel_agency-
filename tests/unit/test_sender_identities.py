"""Unit tests for P16 TenantSenderIdentity encryption, strict dispatch blocking, and ownership checks."""

from unittest.mock import MagicMock, patch

from app.extensions import db
from app.models.organization import Organization
from app.models.tenant_sender_identity import TenantSenderIdentity
from app.services import auth_service, notification_service, sender_identity_service
from app.tenancy.scoping import tenant_bypass, tenant_context


def test_credential_encryption_roundtrip(app):
    """Encrypted provider credentials round-trip accurately and never expose plaintext."""
    with app.app_context():
        secret_creds = {"whatsapp_access_token": "EAAG_secret_123", "whatsapp_phone_number_id": "998877"}
        cipher = sender_identity_service.encrypt_credentials(secret_creds)
        assert cipher is not None
        assert "EAAG_secret_123" not in cipher
        decoded = sender_identity_service.decrypt_credentials(cipher)
        assert decoded == secret_creds


def test_dispatch_blocks_when_tenant_has_no_verified_sender_identity(app, platform_admin, make_user):
    """Strict enforcement: dispatch() blocks sending if org lacks a verified TenantSenderIdentity."""
    with app.app_context(), tenant_bypass():
        isolated_org = Organization(
            name="Unverified Sender Org",
            status="active",
            created_by_platform_admin_id=platform_admin.id,
        )
        db.session.add(isolated_org)
        db.session.commit()

        user = make_user(isolated_org, role="trekker", email="blocked@unverified.org")
        auth_service.record_consent(user, "email", "transactional", granted=True, source="test")
        # Add only a pending identity (not verified)
        pending = TenantSenderIdentity(
            organization_id=isolated_org.id,
            channel="email",
            kind="email_from",
            value="noreply@unverified.org",
            status="pending",
        )
        db.session.add(pending)
        db.session.commit()

        with patch("app.services.notification_service._send_email_adapter") as mock_email:
            status, msg_id = notification_service.dispatch(
                user=user,
                channel="email",
                category="transactional",
                template_key="booking_confirmed",
                context={"subject": "Confirmed", "body": "Hi"},
            )
            assert status == "blocked"
            assert msg_id is None
            assert not mock_email.called


def test_dispatch_passes_decrypted_tenant_credentials(app, platform_admin, make_user):
    """Verified TenantSenderIdentity decrypts and passes tenant-specific credentials to adapters."""
    with app.app_context(), tenant_bypass():
        org = Organization(
            name="Custom Creds Org",
            status="active",
            created_by_platform_admin_id=platform_admin.id,
        )
        db.session.add(org)
        db.session.flush()
        user = make_user(org, role="trekker", email="wa_custom@example.com", mobile_number="9876543210")
        auth_service.record_consent(user, "whatsapp", "marketing", granted=True, source="test")

        ident = sender_identity_service.request_identity(
            organization_id=org.id,
            channel="whatsapp",
            kind="whatsapp_phone_id",
            value="5544332211",
            credentials={"whatsapp_access_token": "tenant_meta_tok_xyz", "whatsapp_phone_number_id": "5544332211"},
        )
        sender_identity_service.platform_verify_identity(ident, platform_admin)
        db.session.commit()

        with patch("app.services.notification_service._send_whatsapp_adapter", return_value=("sent", "wamid.1")) as mock_wa:
            status, msg_id = notification_service.dispatch(
                user=user,
                channel="whatsapp",
                category="marketing",
                template_key="promo_v1",
                context={"body": "Hello"},
            )
            assert status == "sent"
            assert msg_id == "wamid.1"
            assert mock_wa.called
            kwargs = mock_wa.call_args.kwargs
            assert kwargs["sender_creds"]["whatsapp_access_token"] == "tenant_meta_tok_xyz"
            assert kwargs["sender_identity"].value == "5544332211"


def test_sms_otp_challenge_and_waba_and_dns_seams(app, org_a):
    """Ownership helper functions handle SMS OTP, Meta WABA check, and DNS SPF check cleanly."""
    with app.app_context(), tenant_context(org_a.id):
        ident = sender_identity_service.request_identity(
            organization_id=org_a.id,
            channel="sms",
            kind="sms_number",
            value="+919888877777",
        )
        otp = sender_identity_service.send_sms_otp_challenge(ident)
        assert len(otp) == 6
        assert sender_identity_service.verify_sms_otp_challenge(ident, "000000") is False
        assert sender_identity_service.verify_sms_otp_challenge(ident, otp) is True
        assert "otp_verified_at" in (ident.verification_metadata or {})

    mock_resp = MagicMock(status_code=200)
    mock_resp.json.return_value = {"id": "12345"}
    with patch("app.services.sender_identity_service.requests.get", return_value=mock_resp):
        res = sender_identity_service.verify_whatsapp_waba("waba_1", "phone_1", "tok_1")
        assert res["verified"] is True

    mock_rdata = MagicMock()
    mock_rdata.strings = [b"v=spf1 include:sendgrid.net ~all"]
    with patch("dns.resolver.resolve", return_value=[mock_rdata]):
        dns_res = sender_identity_service.check_email_dns("noreply@example.com")
        assert dns_res["spf_present"] is True
