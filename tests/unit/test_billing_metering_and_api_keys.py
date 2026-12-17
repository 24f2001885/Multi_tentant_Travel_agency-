"""Unit tests for P19 Usage Metering, Daily Rollups, Billing Router, Threshold Alerts, and API Keys."""

from decimal import Decimal
from unittest.mock import patch
import pytest

from app.extensions import db
from app.models.billing import DailyUsageRollup, TenantBillingAccount, UsageEvent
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
