"""Unit tests for P19 Usage Metering, Daily Rollups, Billing Router, Threshold Alerts, and API Keys."""

from decimal import Decimal
from unittest.mock import patch
import pytest

from app.extensions import db
from app.models.billing import DailyUsageRollup, TenantBillingAccount, UsageEvent
from app.models.organization import Organization
from app.services import auth_service, billing_service, notification_service
from app.tenancy.scoping import tenant_context


def test_prepaid_deduction_quota_alert_and_system_attribution(app, org_a, make_user):
    with app.app_context(), tenant_context(org_a.id):
        billing_service.set_channel_price(channel="email", unit_cost=Decimal("0.5000"))
        acct = billing_service.get_or_create_billing_account(org_a.id)
        acct.billing_mode = "prepaid"
        acct.credit_balance = Decimal("1.0000")
        acct.monthly_quota_units = 2
        acct.alert_threshold_pct = 50

        user = make_user(org_a, role="trekker", email="bill_user@example.com")
        auth_service.record_consent(user, "email", "transactional", granted=True, source="test")
        db.session.commit()

        with patch("app.services.notification_service._send_email_adapter", return_value=("sent", "b_msg_1")):
            st1, _ = notification_service.dispatch(user, "email", "transactional", "invoice", {"body": "One"})
            st2, _ = notification_service.dispatch(
                user,
                "email",
                "transactional",
                "invoice",
                {"body": "Two", "originating_system": "api_client"},
            )
            db.session.commit()

        assert st1 == "sent"
        assert st2 == "sent"
        assert Decimal(str(acct.credit_balance)) == Decimal("0.0000")
        assert acct.alert_sent_at is not None

        stmt = billing_service.get_monthly_statement(org_a.id)
        assert stmt["total_units"] == 2
        assert stmt["total_cost"] == Decimal("1.0000")
        assert stmt["by_system"]["app"]["units"] == 1
        assert stmt["by_system"]["api_client"]["units"] == 1

        # 3rd non-critical send blocked by insufficient prepaid credits / quota
        st3, _ = notification_service.dispatch(user, "email", "transactional", "invoice", {"body": "Three"})
        assert st3 == "blocked"

        rollup = DailyUsageRollup.query.filter_by(organization_id=org_a.id, channel="email", originating_system="app").first()
        assert rollup.total_units == 1


def test_api_key_creation_scope_and_sliding_rate_limit(app, org_a):
    with app.app_context(), tenant_context(org_a.id):
        billing_service.clear_rate_limit_cache()
        row, raw_key = billing_service.create_api_key(
            org_id=org_a.id,
            name="Test Worker",
            scopes=["messages:send"],
            rate_limit_per_min=2,
        )
        db.session.commit()

        assert billing_service.authenticate_api_key(raw_key, required_scope="messages:send").id == row.id

        with pytest.raises(billing_service.ApiKeyAuthError) as exc_scope:
            billing_service.authenticate_api_key(raw_key, required_scope="messages:read")
        assert exc_scope.value.status_code == 403

        # Consume 2nd hit cleanly, then 3rd hit triggers 429 rate limit
        assert billing_service.authenticate_api_key(raw_key, required_scope="messages:send").id == row.id
        with pytest.raises(billing_service.ApiKeyAuthError) as exc_rl:
            billing_service.authenticate_api_key(raw_key, required_scope="messages:send")
        assert exc_rl.value.status_code == 429


def test_platform_tenant_invoice_generation_autopay_and_due_collection(app, org_a, make_user):
    with app.app_context(), tenant_context(org_a.id):
        owner = make_user(org_a, role="admin", email="owner_billing@example.com")
        org_a.tenant_admin_user_id = owner.id
        billing_service.set_channel_price(channel="email", unit_cost=Decimal("0.2500"))
        billing_service.update_tenant_billing_settings(
            org_a.id,
            billing_mode="plan",
            monthly_rent=Decimal("1500.00"),
            feature_usage_charge=Decimal("250.00"),
            monthly_quota_units=5000,
            autopay_enabled=True,
            autopay_reference="mandate_a_01",
            payment_due_day=7,
        )
        billing_service.record_usage_event(
            org_id=org_a.id,
            channel="email",
            category="booking",
            dispatch_category="transactional",
            units=4,
        )
        db.session.commit()

        # 1. Autopay invoice deduction + email to tenant owner
        with patch("app.services.notification_service._send_email_adapter", return_value=("sent", "msg_inv_1")) as mock_mail:
            inv_auto = billing_service.generate_platform_tenant_invoice(
                org_id=org_a.id,
                gst_rate_pct=Decimal("18.00"),
                deduct_autopay=True,
                send_email=True,
                notes="Dec rent + email usage + custom domain",
            )
            db.session.commit()
            mock_mail.assert_called_once()
            assert mock_mail.call_args.kwargs["recipient"] == "owner_billing@example.com"
            assert len(mock_mail.call_args.kwargs["attachments"]) == 1

        # 1500 + 1.00 (4*0.25) + 250 = 1751.00 + 18% GST (315.18) = 2066.18
        assert inv_auto.status == "autopaid"
        assert inv_auto.autopay_deducted is True
        assert inv_auto.messaging_units == 4
        assert Decimal(str(inv_auto.messaging_amount)) == Decimal("1.00")
        assert Decimal(str(inv_auto.total_amount)) == Decimal("2066.18")
        assert Decimal(str(inv_auto.due_amount)) == Decimal("0.00")
        assert inv_auto.emailed_to == "owner_billing@example.com"

        # 2. Pending due invoice then manual/autopay collection
        inv_due = billing_service.generate_platform_tenant_invoice(
            org_id=org_a.id,
            monthly_rent=Decimal("1000.00"),
            feature_usage_charge=Decimal("0.00"),
            gst_rate_pct=Decimal("0.00"),
            deduct_autopay=False,
            send_email=False,
        )
        db.session.commit()
        assert inv_due.status == "pending"
        assert Decimal(str(inv_due.due_amount)) == Decimal("1001.00")

        ov_before = billing_service.get_tenant_billing_overview(org_a.id)
        assert ov_before["autopay_collected_total"] == Decimal("2066.18")
        assert ov_before["total_due"] == Decimal("1001.00")

        billing_service.collect_invoice_payment(inv_due.id, via_autopay=True)
        db.session.commit()

        ov_after = billing_service.get_tenant_billing_overview(org_a.id)
        assert ov_after["total_due"] == Decimal("0.00")
        assert ov_after["autopay_collected_total"] == Decimal("3067.18")
        assert len(ov_after["transactions"]) >= 3


def test_db_driven_plan_configs_and_settings_increase_decrease(app, org_a, org_b):
    from app.services import platform_config_service

    with app.app_context(), tenant_context(org_a.id):
        # Increase enterprise plan rent & quota in DB
        platform_config_service.update_plan_config(
            "enterprise",
            monthly_rent=Decimal("7999.00"),
            default_monthly_quota_units=75000,
        )
        db.session.commit()

        acct_a = billing_service.get_or_create_billing_account(org_a.id)
        assert Decimal(str(acct_a.monthly_rent)) == Decimal("7999.00")
        assert acct_a.monthly_quota_units == 75000

        # Decrease tenant's monthly_rent to 0.00 directly in DB -> must stay 0.00
        acct_a.monthly_rent = Decimal("0.00")
        db.session.commit()
        assert billing_service.get_effective_monthly_rent(org_a, acct_a) == Decimal("0.00")

        # Decrease platform GST setting in DB to 5.00% -> invoice uses DB GST automatically
        platform_config_service.set_platform_setting("platform_gst_rate_pct", "5.00")
        db.session.commit()
        inv = billing_service.generate_platform_tenant_invoice(
            org_id=org_a.id,
            monthly_rent=Decimal("1000.00"),
            feature_usage_charge=Decimal("0.00"),
            deduct_autopay=False,
            send_email=False,
        )
        assert Decimal(str(inv.gst_amount)) == Decimal("50.00")
        assert Decimal(str(inv.total_amount)) == Decimal("1050.00")

    with app.app_context(), tenant_context(org_b.id):
        # Decrease starter plan rent & quota in DB
        db.session.get(Organization, org_b.id).subscription_tier = "starter"
        platform_config_service.update_plan_config(
            "starter",
            monthly_rent=Decimal("499.00"),
            default_monthly_quota_units=1000,
        )
        db.session.commit()
        acct_b = billing_service.get_or_create_billing_account(org_b.id)
        assert Decimal(str(acct_b.monthly_rent)) == Decimal("499.00")
        assert acct_b.monthly_quota_units == 1000
