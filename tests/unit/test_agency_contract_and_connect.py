"""Unit tests for P27 Platform <-> Agency Contracts, Billing Alignment & Discussion Connect."""

from datetime import date, timedelta
from decimal import Decimal
import pytest

from app.extensions import db
from app.models.billing import TenantBillingAccount
from app.models.organization import Organization
from app.services import contract_connect_service
from app.tenancy.scoping import tenant_context


def test_contract_lifecycle_activation_supersedes_and_syncs_billing(app, org_a, make_user):
    with app.app_context(), tenant_context(org_a.id):
        admin_a = make_user(org_a, role="admin", email="owner_ctr@a.example.com")

        c1 = contract_connect_service.create_contract(
            org_a.id,
            title="Starter Initial Contract",
            subscription_tier="starter",
            billing_mode="postpaid",
            billing_cycle="monthly",
            monthly_rent=Decimal("999.00"),
            feature_addon_fee=Decimal("100.00"),
            monthly_quota_units=2000,
            platform_commission_pct=Decimal("3.00"),
            payment_due_day=10,
            initial_status="active",
        )
        db.session.commit()
        c1_id = c1.id

        acct = TenantBillingAccount.query.filter_by(organization_id=org_a.id).first()
        assert acct is not None
        assert acct.monthly_rent == Decimal("999.00")
        assert acct.monthly_quota_units == 2000
        assert acct.billing_mode == "postpaid"
        assert acct.payment_due_day == 10

        c2 = contract_connect_service.create_contract(
            org_a.id,
            title="Growth Annual Upgrade",
            subscription_tier="growth",
            billing_mode="plan",
            billing_cycle="annual",
            monthly_rent=Decimal("2499.00"),
            feature_addon_fee=Decimal("350.00"),
            monthly_quota_units=15000,
            platform_commission_pct=Decimal("2.00"),
            payment_due_day=15,
            initial_status="draft",
        )
        assert c2.status == "draft"
        c2 = contract_connect_service.send_contract_for_acceptance(c2.id, org_a.id)
        assert c2.status == "pending_acceptance"

        c2 = contract_connect_service.activate_contract(
            c2.id,
            org_a.id,
            accepted_by_user_id=admin_a.id,
            accepted_by_name="Owner A",
            sync_billing=True,
        )
        db.session.commit()

        db.session.expire_all()
        c1_refreshed = db.session.get(type(c1), c1_id)
        org_refreshed = db.session.get(Organization, org_a.id)
        acct_refreshed = TenantBillingAccount.query.filter_by(organization_id=org_a.id).first()

        assert c2.status == "active"
        assert c2.accepted_by_name == "Owner A"
        assert c1_refreshed.status == "superseded"
        assert org_refreshed.subscription_tier == "growth"
        assert acct_refreshed.billing_mode == "plan"
        assert acct_refreshed.monthly_rent == Decimal("2499.00")
        assert acct_refreshed.feature_usage_charge == Decimal("350.00")
        assert acct_refreshed.monthly_quota_units == 15000
        assert acct_refreshed.payment_due_day == 15


def test_contract_validation_and_pdf_render(app, org_a):
    with app.app_context(), tenant_context(org_a.id):
        with pytest.raises(ValueError, match="negative"):
            contract_connect_service.create_contract(
                org_a.id,
                title="Bad Rent",
                monthly_rent=Decimal("-10.00"),
            )

        with pytest.raises(ValueError, match="commission"):
            contract_connect_service.create_contract(
                org_a.id,
                title="Bad Commission",
                platform_commission_pct=Decimal("150.00"),
            )

        with pytest.raises(ValueError, match="end date"):
            contract_connect_service.create_contract(
                org_a.id,
                title="Bad Dates",
                start_date=date.today(),
                end_date=date.today() - timedelta(days=1),
            )

        c = contract_connect_service.create_contract(
            org_a.id,
            title="PDF Check Contract",
            initial_status="pending_acceptance",
        )
        pdf_bytes = contract_connect_service.render_contract_pdf(c, org_a)
        assert len(pdf_bytes) > 50
        assert c.contract_number.encode("utf-8") in pdf_bytes


def test_discussion_threads_internal_note_isolation_and_cross_org_refs(app, org_a, org_b, platform_admin, make_user):
    with app.app_context(), tenant_context(org_b.id):
        c_b = contract_connect_service.create_contract(
            org_b.id,
            title="Org B Agreement",
            initial_status="active",
        )
        db.session.commit()
        c_b_id = c_b.id

    with app.app_context(), tenant_context(org_a.id):
        admin_a = make_user(org_a, role="admin", email="talk_a@a.example.com")

        # Cannot link Org B contract to Org A thread
        with pytest.raises(ValueError, match="does not belong"):
            contract_connect_service.create_thread(
                org_a.id,
                subject="Cross ref attempt",
                initial_message="Hello",
                opened_by_role="tenant_admin",
                opened_by_name="Admin A",
                contract_id=c_b_id,
            )

        th = contract_connect_service.create_thread(
            org_a.id,
            subject="Need clarity on March billing rent",
            category="billing_dispute",
            priority="high",
            initial_message="Please explain the messaging line item.",
            opened_by_role="tenant_admin",
            opened_by_name=admin_a.name,
            opened_by_email=admin_a.email,
            sender_user_id=admin_a.id,
        )
        assert th.status == "awaiting_platform"

        # Internal note must NOT flip status or leak to public_messages()
        internal_msg = contract_connect_service.post_message(
            th.id,
            org_a.id,
            sender_role="platform_admin",
            sender_name=platform_admin.name,
            sender_email=platform_admin.email,
            body="INTERNAL ONLY: verify autopay webhook retries before replying.",
            sender_platform_admin_id=platform_admin.id,
            is_internal_note=True,
        )
        assert internal_msg.is_internal_note is True
        assert th.status == "awaiting_platform"

        pub_msg = contract_connect_service.post_message(
            th.id,
            org_a.id,
            sender_role="platform_admin",
            sender_name=platform_admin.name,
            sender_email=platform_admin.email,
            body="We verified your March statement and attached the updated summary.",
            sender_platform_admin_id=platform_admin.id,
            is_internal_note=False,
        )
        db.session.commit()

        assert pub_msg.is_internal_note is False
        assert th.status == "awaiting_agency"
        public_bodies = [m.body for m in th.public_messages()]
        assert len(public_bodies) == 2
        assert all("INTERNAL ONLY" not in b for b in public_bodies)
