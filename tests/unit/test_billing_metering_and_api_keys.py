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


def test_per_tenant_setting_override_isolation_and_runtime_precedence(app, org_a, org_b):
    from app.services import branding_service, platform_config_service

    with app.app_context():
        platform_config_service.set_platform_setting("max_brand_asset_mb", "2")
        platform_config_service.set_platform_setting("razorpay_commission_percent", "5.00")
        db.session.commit()

    with app.app_context(), tenant_context(org_a.id):
        platform_config_service.set_tenant_setting_override(org_a.id, "max_brand_asset_mb", "5")
        platform_config_service.set_tenant_setting_override(org_a.id, "razorpay_commission_percent", "1.50")
        platform_config_service.set_tenant_setting_override(org_a.id, "default_payment_due_day", "12")
        db.session.commit()

        assert platform_config_service.get_setting_int("max_brand_asset_mb", 2, org_id=org_a.id) == 5
        assert (
            platform_config_service.get_env_or_db_decimal_str(
                "RAZORPAY_PLATFORM_COMMISSION_PERCENT", "razorpay_commission_percent", "", org_id=org_a.id
            )
            == "1.50"
        )
        acct_a = billing_service.get_or_create_billing_account(org_a.id)
        assert acct_a.payment_due_day == 12

        # Valid 3 MB SVG asset succeeds for Org A (limit 5 MB)
        oversize_payload = b'<svg xmlns="http://www.w3.org/2000/svg"><!-- ' + (b"x" * (3 * 1024 * 1024)) + b' --></svg>'
        asset_a = branding_service.save_brand_asset(
            org_id=org_a.id,
            kind="primary_logo",
            file_storage_or_bytes=oversize_payload,
            filename="big.svg",
        )
        assert asset_a.id is not None

    with app.app_context(), tenant_context(org_b.id):
        # Org B keeps global default (2 MB) and rejects the exact same 3 MB upload
        assert platform_config_service.get_setting_int("max_brand_asset_mb", 2, org_id=org_b.id) == 2
        with pytest.raises(ValueError, match="exceeds 2 MB"):
            branding_service.save_brand_asset(
                org_id=org_b.id,
                kind="primary_logo",
                file_storage_or_bytes=oversize_payload,
                filename="big.svg",
            )


def test_per_tenant_commission_monitoring_and_contract_sync(app, org_a, org_b, make_user):
    from datetime import date, timedelta
    from decimal import Decimal
    from app.models.booking import Booking
    from app.models.trek import Trek
    from app.services import contract_connect_service, monitoring_service, platform_config_service
    from app.tenancy.scoping import tenant_bypass

    with app.app_context():
        platform_config_service.set_platform_setting("razorpay_commission_percent", "5.00")
        platform_config_service.set_platform_setting("monitoring_commission_rate_pct", "5.00")
        db.session.commit()

    with app.app_context(), tenant_context(org_a.id):
        # Contract activation for Org A sets its independent 2.00% commission
        c_a = contract_connect_service.create_contract(
            org_a.id,
            title="Org A Custom Commission Deal",
            platform_commission_pct=Decimal("2.00"),
            initial_status="active",
        )
        assert c_a.platform_commission_pct == Decimal("2.00")
        db.session.commit()

    with app.app_context(), tenant_context(org_b.id):
        # Org B overrides directly to 8.00%
        platform_config_service.set_tenant_setting_override(org_b.id, "razorpay_commission_percent", "8.00")
        platform_config_service.set_tenant_setting_override(org_b.id, "monitoring_commission_rate_pct", "8.00")
        db.session.commit()

    with app.app_context(), tenant_context(org_a.id):
        u_a = make_user(org_a, role="trekker", email="comm_a@example.com")
        t_a = Trek(
            organization_id=org_a.id,
            name="Comm Trek A",
            location="Himalayas",
            price=Decimal("1000.00"),
            duration_days=3,
            total_slots=10,
            available_slots=9,
            start_date=date.today() + timedelta(days=10),
            end_date=date.today() + timedelta(days=12),
            status="approved",
        )
        db.session.add(t_a)
        db.session.flush()
        db.session.add(
            Booking(
                organization_id=org_a.id,
                user_id=u_a.id,
                trek_id=t_a.id,
                slot_count=1,
                total_price=Decimal("1000.00"),
                status="confirmed",
            )
        )
        db.session.commit()

    with app.app_context(), tenant_context(org_b.id):
        u_b = make_user(org_b, role="trekker", email="comm_b@example.com")
        t_b = Trek(
            organization_id=org_b.id,
            name="Comm Trek B",
            location="Alps",
            price=Decimal("1000.00"),
            duration_days=3,
            total_slots=10,
            available_slots=9,
            start_date=date.today() + timedelta(days=10),
            end_date=date.today() + timedelta(days=12),
            status="approved",
        )
        db.session.add(t_b)
        db.session.flush()
        db.session.add(
            Booking(
                organization_id=org_b.id,
                user_id=u_b.id,
                trek_id=t_b.id,
                slot_count=1,
                total_price=Decimal("1000.00"),
                status="confirmed",
            )
        )
        db.session.commit()

    with app.app_context(), tenant_bypass():
        metrics = monitoring_service.get_platform_business_metrics()
        # Org A: 2% of 1000 = 20.0; Org B: 8% of 1000 = 80.0 => total 100.0 across 2000 GMV
        by_id = {row["id"]: row for row in metrics["tenants"]}
        assert by_id[str(org_a.id)]["commission_rate"] == 2.0
        assert by_id[str(org_a.id)]["estimated_commission"] == 20.0
        assert by_id[str(org_b.id)]["commission_rate"] == 8.0
        assert by_id[str(org_b.id)]["estimated_commission"] == 80.0
        assert metrics["estimated_commission"] == 100.0

        # Validation rejects > 100%
        with pytest.raises(ValueError, match="cannot exceed 100%"):
            platform_config_service.set_tenant_setting_override(org_a.id, "razorpay_commission_percent", "105")


def test_apply_subscription_tier_one_few_and_all_tenants(app, org_a, org_b):
    from decimal import Decimal
    from app.models.organization import Organization
    from app.services import billing_service, platform_config_service
    from app.tenancy.scoping import tenant_bypass

    with app.app_context(), tenant_bypass():
        platform_config_service.ensure_default_plan_configs()
        creator_id = db.session.get(Organization, org_a.id).created_by_platform_admin_id
        org_c = Organization(
            name="Gamma Expeditions",
            subscription_tier="enterprise",
            created_by_platform_admin_id=creator_id,
        )
        db.session.add(org_c)
        db.session.commit()

        # Assign Starter to ONLY Org A and Org C (leaving Org B on enterprise)
        updated_few = platform_config_service.apply_subscription_tier_to_tenants(
            "starter",
            org_ids=[org_a.id, org_c.id],
            sync_billing=True,
        )
        assert {o.id for o in updated_few} == {org_a.id, org_c.id}
        db.session.commit()

        assert db.session.get(Organization, org_a.id).subscription_tier == "starter"
        assert db.session.get(Organization, org_c.id).subscription_tier == "starter"
        assert db.session.get(Organization, org_b.id).subscription_tier == "enterprise"
        assert billing_service.get_or_create_billing_account(org_a.id).monthly_rent == Decimal("999.00")

        # Update Starter plan globally & sync ONLY matching Starter tenants -> updates Org A & Org C, leaves Org B untouched
        platform_config_service.update_plan_config(
            "starter", monthly_rent=Decimal("1299.00"), default_monthly_quota_units=3000
        )
        synced = platform_config_service.apply_subscription_tier_to_tenants(
            "starter",
            matching_only=True,
            monthly_rent=Decimal("1299.00"),
            monthly_quota_units=3000,
            sync_billing=True,
        )
        db.session.commit()
        assert {o.id for o in synced} == {org_a.id, org_c.id}
        assert billing_service.get_or_create_billing_account(org_a.id).monthly_rent == Decimal("1299.00")
        assert billing_service.get_or_create_billing_account(org_b.id).monthly_rent == Decimal("4999.00")

        # Apply Growth to ALL tenants cleanly
        updated_all = platform_config_service.apply_subscription_tier_to_tenants(
            "growth", apply_to_all=True, sync_billing=True
        )
        db.session.commit()
        assert len(updated_all) >= 3
        for oid in (org_a.id, org_b.id, org_c.id):
            assert db.session.get(Organization, oid).subscription_tier == "growth"
            assert billing_service.get_or_create_billing_account(oid).monthly_rent == Decimal("2499.00")
