"""Integration tests for P19 Messaging REST API, Admin/Platform Billing UI, and Route Monitoring."""

from unittest.mock import patch

from app.extensions import db
from app.models.billing import TenantApiKey, UsageEvent
from app.models.organization import Organization
from app.services import auth_service, billing_service
from app.tenancy.scoping import tenant_context


def test_messaging_api_send_status_scope_and_cross_tenant_block(
    app, org_a, org_b, make_user, client_a, client_b
):
    with app.app_context(), tenant_context(org_a.id):
        billing_service.clear_rate_limit_cache()
        trekker_a = make_user(org_a, role="trekker", email="api_tr_a@example.com")
        auth_service.record_consent(trekker_a, "email", "transactional", granted=True, source="test")
        _, raw_key_a = billing_service.create_api_key(
            org_id=org_a.id,
            name="Org A Client",
            scopes=["messages:send", "messages:read"],
            rate_limit_per_min=10,
        )
        trekker_a_id = trekker_a.id
        db.session.commit()

    with app.app_context(), tenant_context(org_b.id):
        trekker_b = make_user(org_b, role="trekker", email="api_tr_b@example.com")
        auth_service.record_consent(trekker_b, "email", "transactional", granted=True, source="test")
        db.session.commit()

    with patch("app.services.notification_service._send_email_adapter", return_value=("sent", "api_msg_1")):
        resp = client_a.post(
            "/api/v1/messages/send",
            json={
                "user_id": trekker_a_id,
                "channel": "email",
                "category": "transactional",
                "template_key": "invoice",
                "subject": "API Invoice",
                "body": "Issued via REST API.",
            },
            headers={"Authorization": f"Bearer {raw_key_a}"},
        )
    assert resp.status_code == 202
    assert resp.get_json()["provider_message_id"] == "api_msg_1"

    with app.app_context(), tenant_context(org_a.id):
        ev = UsageEvent.query.filter_by(organization_id=org_a.id, originating_system="api_client").first()
        assert ev is not None
        assert ev.message_log_id is not None
        msg_log_id = ev.message_log_id

    # Lookup via messages:read scope
    status_resp = client_a.get(
        f"/api/v1/messages/{msg_log_id}",
        headers={"X-API-Key": raw_key_a},
    )
    assert status_resp.status_code == 200
    assert status_resp.get_json()["status"] == "sent"

    # Org A's API key on Org B host is rejected (401/404)
    cross_host_resp = client_b.post(
        "/api/v1/messages/send",
        json={"recipient_email": "api_tr_b@example.com", "channel": "email", "body": "Hi"},
        headers={"Authorization": f"Bearer {raw_key_a}"},
    )
    assert cross_host_resp.status_code in (401, 404)


def test_admin_platform_billing_and_monitoring_telemetry(
    app, org_a, org_b, make_user, client_a, client_b, client_platform, platform_admin
):
    with app.app_context(), tenant_context(org_a.id):
        admin_a = make_user(org_a, role="admin", email="bill_a@example.com")
        db.session.get(Organization, org_a.id).tenant_admin_user_id = admin_a.id
        admin_a_id = admin_a.id
        db.session.commit()
    with app.app_context(), tenant_context(org_b.id):
        admin_b = make_user(org_b, role="admin", email="bill_b@example.com")
        db.session.get(Organization, org_b.id).tenant_admin_user_id = admin_b.id
        admin_b_id = admin_b.id
        db.session.commit()

    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(admin_a_id)

    create_resp = client_a.post(
        "/admin/billing/api-keys",
        data={"name": "Admin UI Key", "scopes": ["messages:send"], "rate_limit_per_min": "30"},
        follow_redirects=True,
    )
    assert create_resp.status_code == 200
    assert b"tma_live_" in create_resp.data

    with app.app_context(), tenant_context(org_a.id):
        k_id = TenantApiKey.query.filter_by(organization_id=org_a.id, name="Admin UI Key").first().id

    with client_b.session_transaction() as sess:
        sess["_user_id"] = str(admin_b_id)
    assert client_b.post(f"/admin/billing/api-keys/{k_id}/revoke").status_code == 404

    # Platform admin configures pricing + visits monitoring telemetry
    client_platform.post(
        "/platform/login",
        data={"email": platform_admin.email, "password": "change-me-platform-password"},
        follow_redirects=False,
    )
    p_resp = client_platform.post(
        "/platform/billing/pricing",
        data={"channel": "whatsapp", "category": "marketing", "unit_cost": "0.7500"},
        follow_redirects=True,
    )
    assert p_resp.status_code == 200
    assert b"0.7500" in p_resp.data

    mon_resp = client_platform.get("/platform/monitoring")
    assert mon_resp.status_code == 200
    assert b"Per-Route Latency" in mon_resp.data


def test_platform_billing_invoices_org_detail_and_tenant_pdf_isolation(
    app, org_a, org_b, make_user, client_a, client_b, client_platform, platform_admin
):
    from app.models.billing import PlatformTenantInvoice

    with app.app_context(), tenant_context(org_a.id):
        admin_a = make_user(org_a, role="admin", email="owner_a_inv@example.com")
        db.session.get(Organization, org_a.id).tenant_admin_user_id = admin_a.id
        admin_a_id = admin_a.id
        db.session.commit()
    with app.app_context(), tenant_context(org_b.id):
        admin_b = make_user(org_b, role="admin", email="owner_b_inv@example.com")
        db.session.get(Organization, org_b.id).tenant_admin_user_id = admin_b.id
        admin_b_id = admin_b.id
        db.session.commit()

    client_platform.post(
        "/platform/login",
        data={"email": platform_admin.email, "password": "change-me-platform-password"},
        follow_redirects=False,
    )

    billing_get = client_platform.get("/platform/billing")
    assert billing_get.status_code == 200
    assert b"How Billing Mode, Quota &amp; Monthly Units Work" in billing_get.data

    upd_resp = client_platform.post(
        f"/platform/billing/{org_a.id}/update",
        data={
            "billing_mode": "plan",
            "monthly_rent": "1999.00",
            "feature_usage_charge": "300.00",
            "credit_balance": "0.00",
            "monthly_quota_units": "20000",
            "payment_due_day": "10",
            "autopay_enabled": "on",
            "autopay_reference": "mandate_live_001",
            "next": "org_detail",
        },
        follow_redirects=True,
    )
    assert upd_resp.status_code == 200
    assert b"Tenant Billing, Monthly Rent, Autopay" in upd_resp.data

    with patch("app.services.notification_service._send_email_adapter", return_value=("sent", "smtp_inv_ok")):
        gen_resp = client_platform.post(
            f"/platform/billing/{org_a.id}/generate-invoice",
            data={
                "monthly_rent": "1999.00",
                "feature_usage_charge": "300.00",
                "gst_rate_pct": "18.00",
                "deduct_autopay": "on",
                "send_email": "on",
                "next": "org_detail",
            },
            follow_redirects=True,
        )
    assert gen_resp.status_code == 200
    assert b"owner_a_inv@example.com" in gen_resp.data
    assert b"autopay_deduction" in gen_resp.data

    with app.app_context(), tenant_context(org_a.id):
        inv = PlatformTenantInvoice.query.filter_by(organization_id=org_a.id).first()
        assert inv is not None
        inv_id = inv.id

    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(admin_a_id)
    admin_billing = client_a.get("/admin/billing")
    assert admin_billing.status_code == 200
    assert inv.invoice_number.encode("utf-8") in admin_billing.data

    pdf_a = client_a.get(f"/admin/billing/invoices/{inv_id}/pdf")
    assert pdf_a.status_code == 200
    assert pdf_a.mimetype == "application/pdf"

    with client_b.session_transaction() as sess:
        sess["_user_id"] = str(admin_b_id)
    assert client_b.get(f"/admin/billing/invoices/{inv_id}/pdf").status_code == 404


def test_platform_billing_dynamic_plan_and_settings_routes(client_platform, platform_admin):
    client_platform.post(
        "/platform/login",
        data={"email": platform_admin.email, "password": "change-me-platform-password"},
        follow_redirects=False,
    )

    plan_resp = client_platform.post(
        "/platform/billing/plans/growth/update",
        data={"monthly_rent": "3199.00", "default_monthly_quota_units": "15000"},
        follow_redirects=True,
    )
    assert plan_resp.status_code == 200
    assert b"3199.00" in plan_resp.data

    set_resp = client_platform.post(
        "/platform/billing/settings",
        data={"setting_platform_gst_rate_pct": "12.00"},
        follow_redirects=True,
    )
    assert set_resp.status_code == 200
    assert b"12.00" in set_resp.data


def test_per_tenant_platform_parameter_overrides_ui_and_invoicing(
    app, client_platform, platform_admin, org_a, org_b
):
    from decimal import Decimal
    from app.models.billing import PlatformTenantInvoice

    client_platform.post(
        "/platform/login",
        data={"email": platform_admin.email, "password": "change-me-platform-password"},
        follow_redirects=False,
    )

    # Set custom 5% platform GST and 4 MB brand asset limit strictly for Org A
    resp = client_platform.post(
        f"/platform/organizations/{org_a.id}/settings",
        data={
            "tenant_setting_platform_gst_rate_pct": "5.00",
            "tenant_setting_max_brand_asset_mb": "4",
            "tenant_setting_razorpay_commission_percent": "1.25",
            "next": "org_detail",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Custom" in resp.data

    # Check Org A vs Org B invoices reflect different effective GST rates (5% vs global 18%)
    with app.app_context(), tenant_context(org_a.id):
        inv_a = billing_service.generate_platform_tenant_invoice(
            org_id=org_a.id,
            monthly_rent=Decimal("1000.00"),
            feature_usage_charge=Decimal("0.00"),
            send_email=False,
        )
        assert inv_a.gst_amount == Decimal("50.00")
        db.session.commit()

    with app.app_context(), tenant_context(org_b.id):
        inv_b = billing_service.generate_platform_tenant_invoice(
            org_id=org_b.id,
            monthly_rent=Decimal("1000.00"),
            feature_usage_charge=Decimal("0.00"),
            send_email=False,
        )
        assert inv_b.gst_amount == Decimal("180.00")
        db.session.commit()

    # Verify /platform/billing selector also renders Org A overrides cleanly
    bill_page = client_platform.get(f"/platform/billing?org_id={org_a.id}")
    assert bill_page.status_code == 200
    assert b"Override" in bill_page.data
    assert b"1.25" in bill_page.data

    # Clearing override reverts Org A back to global default
    clear_resp = client_platform.post(
        f"/platform/organizations/{org_a.id}/settings",
        data={"tenant_setting_platform_gst_rate_pct": ""},
        follow_redirects=True,
    )
    assert clear_resp.status_code == 200
    with app.app_context(), tenant_context(org_a.id):
        inv_a2 = billing_service.generate_platform_tenant_invoice(
            org_id=org_a.id,
            monthly_rent=Decimal("1000.00"),
            feature_usage_charge=Decimal("0.00"),
            send_email=False,
        )
        assert inv_a2.gst_amount == Decimal("180.00")
        assert PlatformTenantInvoice.query.filter_by(organization_id=org_a.id).count() == 2


def test_platform_billing_per_tenant_commission_matrix_and_reset(
    app, org_a, org_b, platform_admin, client_platform
):
    from app.services import platform_config_service

    client_platform.post(
        "/platform/login",
        data={"email": platform_admin.email, "password": "change-me-platform-password"},
        follow_redirects=False,
    )

    # Update Org A to 2.25% and Org B to 7.75% independently via /platform/organizations/<id>/commission
    r_a = client_platform.post(
        f"/platform/organizations/{org_a.id}/commission",
        data={
            "action": "save",
            "razorpay_commission_percent": "2.25",
            "monitoring_commission_rate_pct": "2.25",
        },
        follow_redirects=True,
    )
    assert r_a.status_code == 200
    assert b"Per-Tenant Booking &amp; Telemetry Commissions" in r_a.data
    assert b"2.25%" in r_a.data

    r_b = client_platform.post(
        f"/platform/organizations/{org_b.id}/commission",
        data={
            "action": "save",
            "razorpay_commission_percent": "7.75",
            "monitoring_commission_rate_pct": "7.75",
        },
        follow_redirects=True,
    )
    assert r_b.status_code == 200
    assert b"7.75%" in r_b.data
    assert b"2.25%" in r_b.data

    # Reject > 100% cleanly without crashing
    r_bad = client_platform.post(
        f"/platform/organizations/{org_a.id}/commission",
        data={"action": "save", "razorpay_commission_percent": "120"},
        follow_redirects=True,
    )
    assert r_bad.status_code == 200
    assert b"cannot exceed 100%" in r_bad.data

    # Reset Org A back to global default; Org B keeps 7.75%
    r_reset = client_platform.post(
        f"/platform/organizations/{org_a.id}/commission",
        data={"action": "reset"},
        follow_redirects=True,
    )
    assert r_reset.status_code == 200
    with app.app_context():
        assert platform_config_service.get_effective_commission_rates(org_a.id)["route_is_overridden"] is False
        assert platform_config_service.get_effective_commission_rates(org_b.id)["route_effective_pct"] == "7.75"

    mon = client_platform.get("/platform/monitoring")
    assert mon.status_code == 200
    assert b"7.75%" in mon.data


def test_platform_billing_tier_assign_one_few_and_all_routes(
    app, org_a, org_b, platform_admin, client_platform
):
    from decimal import Decimal
    from app.models.organization import Organization

    client_platform.post(
        "/platform/login",
        data={"email": platform_admin.email, "password": "change-me-platform-password"},
        follow_redirects=False,
    )

    # 1. Assign Starter to ONLY Org A ("one tenant")
    r_one = client_platform.post(
        "/platform/billing/plans/assign",
        data={
            "tier_key": "starter",
            "target_mode": "selected",
            "org_ids": [str(org_a.id)],
            "sync_billing": "on",
        },
        follow_redirects=True,
    )
    assert r_one.status_code == 200
    assert b"Starter" in r_one.data

    with app.app_context():
        assert db.session.get(Organization, org_a.id).subscription_tier == "starter"
        assert db.session.get(Organization, org_b.id).subscription_tier == "enterprise"

    # 2. Update Starter pricing + sync matching tenants ("matching_tenants")
    r_sync = client_platform.post(
        "/platform/billing/plans/starter/update",
        data={
            "monthly_rent": "1199.00",
            "default_monthly_quota_units": "3500",
            "apply_scope": "matching_tenants",
        },
        follow_redirects=True,
    )
    assert r_sync.status_code == 200
    with app.app_context(), tenant_context(org_a.id):
        assert billing_service.get_or_create_billing_account(org_a.id).monthly_rent == Decimal("1199.00")
    with app.app_context(), tenant_context(org_b.id):
        assert billing_service.get_or_create_billing_account(org_b.id).monthly_rent == Decimal("4999.00")

    # 3. Assign Custom tier with custom rent/quota to ALL tenants ("all")
    r_all = client_platform.post(
        "/platform/billing/plans/assign",
        data={
            "tier_key": "custom",
            "target_mode": "all",
            "monthly_rent": "2999.00",
            "monthly_quota_units": "15000",
            "sync_billing": "on",
        },
        follow_redirects=True,
    )
    assert r_all.status_code == 200
    with app.app_context():
        for oid in (org_a.id, org_b.id):
            assert db.session.get(Organization, oid).subscription_tier == "custom"
            with tenant_context(oid):
                acct = billing_service.get_or_create_billing_account(oid)
                assert acct.monthly_rent == Decimal("2999.00")
                assert acct.monthly_quota_units == 15000
