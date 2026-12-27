"""Unit tests for P17 Message Templates, SSTI Sandboxing, Meta Governance, and Policies."""

from unittest.mock import patch
import pytest

from app.extensions import db
from app.models.policy import PolicyAcceptance
from app.models.tenant_sender_identity import TenantSenderIdentity
from app.services import auth_service, policy_service, sender_identity_service, template_service
from app.tenancy.scoping import tenant_context


def test_template_resolution_order_and_starter_library(app, org_a, org_b):
    with app.app_context():
        # Starter fallback when DB has no rows yet
        starter = template_service.resolve_template(org_a.id, "booking_confirmed", "email")
        assert starter.action_button_label == "View booking"
        assert starter.id is None

        # Platform default overrides starter fallback
        plat = template_service.save_template(
            org_id=None,
            event_key="booking_confirmed",
            channel="email",
            subject="Platform Booking {{ trek_name }}",
            body="Platform body for {{ first_name }}.",
            action_button_label="View booking",
            action_button_url_var="booking_url",
        )
        db.session.commit()
        resolved_a = template_service.resolve_template(org_a.id, "booking_confirmed", "email")
        assert resolved_a.id == plat.id

        # Tenant override takes precedence only for org_a, never leaking to org_b
        override_a = template_service.save_template(
            org_id=org_a.id,
            event_key="booking_confirmed",
            channel="email",
            subject="Org A Booking {{ trek_name }}",
            body="Custom Org A body for {{ first_name }}.",
            action_button_label="View booking",
            action_button_url_var="booking_url",
        )
        db.session.commit()

        assert template_service.resolve_template(org_a.id, "booking_confirmed", "email").id == override_a.id
        assert template_service.resolve_template(org_b.id, "booking_confirmed", "email").id == plat.id


def test_template_ssti_injection_blocked(app, org_a):
    with app.app_context():
        with pytest.raises(template_service.TemplateSecurityError):
            template_service.save_template(
                org_id=org_a.id,
                event_key="booking_confirmed",
                channel="email",
                subject="Bad",
                body="{{ ''.__class__.__mro__[1].__subclasses__() }}",
            )

        with pytest.raises(template_service.TemplateSecurityError):
            template_service.save_template(
                org_id=org_a.id,
                event_key="booking_confirmed",
                channel="email",
                subject="Bad",
                body="{% for x in config %}{{ x }}{% endfor %}",
            )


def test_template_renders_action_button_and_policy_footer(app, org_a):
    with app.app_context():
        tpl = template_service.save_template(
            org_id=org_a.id,
            event_key="invoice",
            channel="email",
            subject="Invoice {{ invoice_number }}",
            body="Hi {{ first_name }}, invoice {{ invoice_number }} is ₹{{ amount }}.",
            action_button_label="Download invoice",
            action_button_url_var="invoice_url",
            include_policy_footer=True,
        )
        db.session.commit()
        ctx = template_service.build_sample_context("invoice", org=org_a)
        rendered = template_service.render_template_object(tpl, ctx)
        assert "INV-2026-0009" in rendered["subject"]
        assert "Download invoice" in rendered["html_body"]
        assert "/policies/terms" in rendered["html_body"]
        assert "/policies/refund" in rendered["html_body"]


def test_whatsapp_meta_submit_and_sync_lifecycle(app, org_a):
    with app.app_context(), tenant_context(org_a.id):
        wa_ident = TenantSenderIdentity.query.filter_by(organization_id=org_a.id, channel="whatsapp").first()
        wa_ident.credentials_encrypted = sender_identity_service.encrypt_credentials(
            {"waba_id": "waba_12345", "access_token": "tok_secret_xyz", "phone_number_id": "pn_12345"}
        )
        tpl = template_service.save_template(
            org_id=org_a.id,
            event_key="waitlist_offer",
            channel="whatsapp",
            body="Hi {{ first_name }}, claim your spot on {{ trek_name }}!",
            meta_template_name="waitlist_promo_v2",
            meta_category="utility",
        )
        db.session.commit()
        assert tpl.meta_status == "not_submitted"

        with patch(
            "app.services.template_service._meta_graph_submit_template",
            return_value=("meta_tpl_999", "pending"),
        ):
            template_service.submit_whatsapp_template_to_meta(tpl, org_a.id)
            db.session.commit()
            assert tpl.meta_status == "pending"
            assert tpl.meta_template_id == "meta_tpl_999"

        with patch(
            "app.services.template_service._meta_graph_fetch_template_status",
            return_value=("approved", None),
        ):
            template_service.sync_whatsapp_template_status(tpl, org_a.id)
            db.session.commit()
            assert tpl.meta_status == "approved"


def test_policy_versioning_and_acceptance_ledger(app, org_a):
    with app.app_context(), tenant_context(org_a.id):
        p1 = policy_service.publish_policy(org_a.id, "terms", "Org A Terms", "Version 1 terms text.")
        db.session.commit()
        assert p1.version == 1

        p2 = policy_service.publish_policy(org_a.id, "terms", "Org A Terms", "Version 2 updated terms.")
        db.session.commit()
        assert p2.version == 2
        assert policy_service.resolve_policy(org_a.id, "terms").version == 2

        user = auth_service.register_user(
            name="Policy Trekker",
            email="policy_ledger@example.com",
            password="StrongPass123!",
            role="trekker",
            mobile_country_code="+91",
            mobile_number="9876543219",
            accept_terms=True,
        )
        rows = PolicyAcceptance.query.filter_by(user_id=user.id).all()
        accepted_types = {r.policy_type: r.policy_version for r in rows}
        assert accepted_types["terms"] == 2
        assert "privacy" in accepted_types


def test_policy_independent_tenants_restore_and_never_delete(app, org_a, org_b):
    with app.app_context():
        # Platform defaults keep every version intact
        gd1 = policy_service.publish_policy(None, "refund", "Global Refund v1", "Platform refund v1")
        gd2 = policy_service.publish_policy(None, "refund", "Global Refund v2", "Platform refund v2")
        db.session.commit()
        assert (gd1.version, gd2.version) == (1, 2)
        assert len(policy_service.list_policy_history(None, "refund")) == 2

        with tenant_context(org_a.id):
            a1 = policy_service.publish_policy(org_a.id, "refund", "Org A Refund v1", "Org A rules v1")
            a2 = policy_service.publish_policy(org_a.id, "refund", "Org A Refund v2", "Org A rules v2")
            db.session.commit()
            assert (a1.version, a2.version) == (1, 2)

            # Restoring v1 creates v3; v1 and v2 remain preserved
            a3 = policy_service.restore_policy_version(org_a.id, a1.id)
            db.session.commit()
            assert a3.version == 3
            assert a3.body == "Org A rules v1"
            history_a = policy_service.list_policy_history(org_a.id, "refund")
            assert [p.version for p in history_a] == [3, 2, 1]

        # Org B remains isolated and unaffected by Org A's policies
        with tenant_context(org_b.id):
            assert policy_service.resolve_policy(org_b.id, "refund").id == gd2.id
            assert policy_service.list_policy_history(org_b.id, "refund") == []
            import pytest

            with pytest.raises(ValueError, match="not found"):
                policy_service.restore_policy_version(org_b.id, a1.id)

        # Reverting Org A back to platform default preserves all 3 saved agency versions
        with tenant_context(org_a.id):
            policy_service.revert_to_platform_default(org_a.id, "refund")
            db.session.commit()
            assert policy_service.resolve_policy(org_a.id, "refund").id == gd2.id
            assert len(policy_service.list_policy_history(org_a.id, "refund")) == 3


def test_custom_template_creation_and_matrix(app, org_a):
    with app.app_context(), tenant_context(org_a.id):
        plat_custom = template_service.save_template(
            org_id=None,
            event_key="trek_reminder_24h",
            channel="email",
            subject="Reminder for {{ trek_name }}",
            body="Hi {{ first_name }}, your trek {{ trek_name }} starts tomorrow!",
            allow_custom=True,
        )
        db.session.commit()
        assert plat_custom.organization_id is None
        assert plat_custom.event_key == "trek_reminder_24h"

        matrix = template_service.list_catalog_matrix(org_a.id)
        custom_rows = [r for r in matrix if r["event_key"] == "trek_reminder_24h" and r["channel"] == "email"]
        assert len(custom_rows) == 1
        assert custom_rows[0]["source"] == "platform_default"

        template_service.save_template(
            org_id=org_a.id,
            event_key="trek_reminder_24h",
            channel="email",
            subject="Tenant Override Reminder for {{ trek_name }}",
            body="Hi {{ first_name }}, bring rain gear for {{ trek_name }}.",
            allow_custom=True,
        )
        db.session.commit()

        matrix2 = template_service.list_catalog_matrix(org_a.id)
        custom_rows2 = [r for r in matrix2 if r["event_key"] == "trek_reminder_24h" and r["channel"] == "email"]
        assert len(custom_rows2) == 1
        assert custom_rows2[0]["source"] == "tenant_override"


def test_whatsapp_meta_submit_accepts_ui_credential_keys(app, org_a):
    with app.app_context(), tenant_context(org_a.id):
        wa_ident = TenantSenderIdentity.query.filter_by(organization_id=org_a.id, channel="whatsapp").first()
        wa_ident.credentials_encrypted = sender_identity_service.encrypt_credentials(
            {"whatsapp_waba_id": "waba_ui_999", "whatsapp_access_token": "tok_ui_secret"}
        )
        tpl = template_service.save_template(
            org_id=org_a.id,
            event_key="waitlist_offer",
            channel="whatsapp",
            body="Hi {{ first_name }}, claim your spot on {{ trek_name }}!",
            meta_template_name="waitlist_ui_v1",
            meta_category="utility",
        )
        db.session.commit()

        with patch(
            "app.services.template_service._meta_graph_submit_template",
            return_value=("meta_ui_123", "pending"),
        ) as mock_submit:
            template_service.submit_whatsapp_template_to_meta(tpl, org_a.id)
            mock_submit.assert_called_once()
            assert mock_submit.call_args.kwargs["waba_id"] == "waba_ui_999"
            assert mock_submit.call_args.kwargs["access_token"] == "tok_ui_secret"


def test_tenant_template_request_review_and_platform_meta_submission(app, org_a, make_user):
    with app.app_context(), tenant_context(org_a.id):
        admin_a = make_user(org_a, role="admin", email="req_owner_a@example.com")
        wa_ident = TenantSenderIdentity.query.filter_by(organization_id=org_a.id, channel="whatsapp").first()
        wa_ident.credentials_encrypted = sender_identity_service.encrypt_credentials(
            {"waba_id": "waba_req_1", "access_token": "tok_req_1"}
        )
        req = template_service.submit_template_change_request(
            org_id=org_a.id,
            requested_by_user_id=admin_a.id,
            event_key="booking_confirmed",
            channel="whatsapp",
            subject=None,
            body="Hi {{ first_name }}, welcome to {{ trek_name }}!",
            meta_template_name="tenant_req_booking_v1",
            meta_category="utility",
        )
        db.session.commit()
        assert req.status == "pending"

        # Before Platform Admin approval, active DB override does NOT exist (only starter fallback)
        assert (
            template_service.resolve_template(org_a.id, "booking_confirmed", "whatsapp").id
            is None
        )

        with patch(
            "app.services.template_service._meta_graph_submit_template",
            return_value=("meta_req_77", "pending"),
        ) as mock_sub:
            tpl = template_service.approve_template_change_request(
                req,
                submit_to_meta=True,
                reviewer_notes="Approved and submitted to Meta.",
            )
            db.session.commit()
            mock_sub.assert_called_once()

        assert req.status == "approved"
        assert req.approved_template_id == tpl.id
        assert tpl.meta_status == "pending"
        assert tpl.meta_template_id == "meta_req_77"


def test_per_tenant_message_branches_m1_1_m1_2_and_tenant_approval_gate(app, org_a, org_b, make_user):
    from app.models.organization import Organization

    with app.app_context():
        creator_id = db.session.get(Organization, org_a.id).created_by_platform_admin_id
        org_c = Organization(
            name="Other Default Org",
            subscription_tier="enterprise",
            created_by_platform_admin_id=creator_id,
        )
        db.session.add(org_c)
        db.session.commit()

        # Platform base message m1
        m1 = template_service.save_template(
            org_id=None,
            event_key="otp",
            channel="sms",
            body="Platform m1 code: {{ otp_code }}",
        )
        db.session.commit()
        assert m1.variant_label == "m1"

        # Tenant 1 branch -> m1.1; Tenant 2 branch -> m1.2; Tenant 3 keeps using m1
        m1_1 = template_service.save_template(
            org_id=org_a.id,
            event_key="otp",
            channel="sms",
            body="Tenant A m1.1 OTP: {{ otp_code }}",
        )
        m1_2 = template_service.save_template(
            org_id=org_b.id,
            event_key="otp",
            channel="sms",
            body="Tenant B m1.2 OTP: {{ otp_code }}",
        )
        db.session.commit()
        assert m1_1.variant_label == "m1.1"
        assert m1_2.variant_label == "m1.2"
        assert template_service.resolve_template(org_a.id, "otp", "sms").variant_label == "m1.1"
        assert template_service.resolve_template(org_b.id, "otp", "sms").variant_label == "m1.2"
        assert template_service.resolve_template(org_c.id, "otp", "sms").variant_label == "m1"

        # Platform-proposed edit for Tenant A enters awaiting_tenant_approval and CANNOT activate without Tenant Admin approval
        with tenant_context(org_a.id):
            admin_a = make_user(org_a, role="admin", email="m1_1_admin_a@example.com")
            admin_a_id = admin_a.id

        prop = template_service.propose_template_change_for_tenant(
            org_id=org_a.id,
            admin_id=None,
            event_key="otp",
            channel="sms",
            subject=None,
            body="Tenant A m1.1 updated wording: {{ otp_code }}",
        )
        db.session.commit()
        assert prop.status == "awaiting_tenant_approval"
        # Active message MUST still be old m1.1 until tenant approves
        assert "Tenant A m1.1 OTP:" in template_service.resolve_template(org_a.id, "otp", "sms").body

        import pytest

        with pytest.raises(ValueError, match="awaiting Tenant Admin approval"):
            template_service.approve_template_change_request(prop)

        activated = template_service.tenant_approve_template_request(
            prop, org_a.id, tenant_user_id=admin_a_id
        )
        db.session.commit()
        assert prop.status == "approved"
        assert activated.variant_label == "m1.1"
        assert activated.version == 2
        assert "updated wording" in template_service.resolve_template(org_a.id, "otp", "sms").body
        # Other tenants remain unaffected
        assert template_service.resolve_template(org_c.id, "otp", "sms").variant_label == "m1"
