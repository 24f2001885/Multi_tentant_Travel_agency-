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
