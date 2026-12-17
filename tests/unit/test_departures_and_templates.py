"""Unit tests for P20 TrekDeparture slot isolation, review rollups, and ItineraryTemplate library."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import pytest

from app.extensions import db
from app.models.itinerary_template import ItineraryTemplate
from app.models.payment import Payment
from app.models.trek_itinerary_day import TrekItineraryDay
from app.models.trek_review import TrekReview
from app.services import booking_service, departure_service, itinerary_template_service, payment_service
from app.tenancy.scoping import tenant_context


def test_departure_slot_isolation_price_override_and_review_rollup(app, org_a, make_user, make_trek):
    with app.app_context(), tenant_context(org_a.id):
        trek = make_trek(org_a, status="open", price=Decimal("5000.00"), total_slots=10, available_slots=10)
        now = datetime.now(timezone.utc)
        dep_a = departure_service.create_departure(
            trek=trek,
            batch_label="Jan Batch",
            start_date=now + timedelta(days=15),
            end_date=now + timedelta(days=18),
            total_slots=3,
            price_override=Decimal("6000.00"),
        )
        dep_b = departure_service.create_departure(
            trek=trek,
            batch_label="Feb Batch",
            start_date=now + timedelta(days=45),
            end_date=now + timedelta(days=48),
            total_slots=5,
            price_override=None,
        )
        trekker = make_user(org_a, role="trekker", email="dep_tr@example.com")
        db.session.commit()

        b1 = booking_service.initiate_booking(
            user_id=trekker.id,
            trek_id=trek.id,
            participants=[{"name": "A", "age": 25}, {"name": "B", "age": 26}],
            departure_id=dep_a.id,
        )
        assert Decimal(str(b1.total_price)) == Decimal("12000.00")

        # Same user CAN book separate departure Batch B simultaneously
        b2 = booking_service.initiate_booking(
            user_id=trekker.id,
            trek_id=trek.id,
            participants=[{"name": "A", "age": 25}],
            departure_id=dep_b.id,
        )
        assert Decimal(str(b2.total_price)) == Decimal("5000.00")

        pay1 = Payment(
            organization_id=org_a.id,
            booking_id=b1.id,
            amount=b1.total_price,
            channel="razorpay",
            gateway_order_id="ord_dep_a_1",
            status="initiated",
        )
        db.session.add(pay1)
        db.session.commit()
        payment_service.confirm_payment(
            gateway_order_id="ord_dep_a_1",
            gateway_status="success",
            transaction_id="pay_dep_a_1",
        )
        db.session.commit()

        assert dep_a.available_slots == 1
        assert dep_b.available_slots == 5

        rev = TrekReview(
            organization_id=org_a.id,
            trek_id=trek.id,
            booking_id=b1.id,
            user_id=trekker.id,
            rating=5,
            comment="Awesome batch!",
        )
        db.session.add(rev)
        db.session.commit()
        summary = departure_service.get_trek_review_rollup(trek.id, org_a.id)
        assert summary["count"] == 1
        assert summary["average_rating"] == 5.0


def test_itinerary_template_copy_on_apply_and_premium_purchase(app, org_a, make_user, make_trek):
    with app.app_context(), tenant_context(org_a.id):
        itinerary_template_service.ensure_curated_templates()
        trek = make_trek(org_a, status="open")
        user = make_user(org_a, role="admin", email="tpl_buyer@example.com")
        db.session.commit()

        free_tpl = ItineraryTemplate.query.filter_by(slug="weekend-valley-trail-2d").first()
        days = itinerary_template_service.apply_template_to_trek(trek=trek, template=free_tpl, org_id=org_a.id)
        assert len(days) == 2

        # Modifying template afterward must NOT affect cloned trek itinerary days
        free_tpl.days_payload = [{"day_number": 1, "title": "Mutated Title", "description": "Changed"}]
        db.session.commit()
        live_days = TrekItineraryDay.query.filter_by(trek_id=trek.id).order_by(TrekItineraryDay.day_number.asc()).all()
        assert live_days[0].title == "Basecamp to Meadow Ridge"

        # Premium template gated until Razorpay purchase confirmed
        prem_tpl = ItineraryTemplate.query.filter_by(slug="high-altitude-summit-6d").first()
        with pytest.raises(PermissionError):
            itinerary_template_service.apply_template_to_trek(trek=trek, template=prem_tpl, org_id=org_a.id)

        po = itinerary_template_service.initiate_template_purchase(
            org_id=org_a.id,
            template=prem_tpl,
            buyer_user_id=user.id,
        )
        itinerary_template_service.confirm_template_purchase(po.razorpay_order_id, "pay_tpl_ok", org_a.id)
        db.session.commit()

        prem_days = itinerary_template_service.apply_template_to_trek(trek=trek, template=prem_tpl, org_id=org_a.id)
        assert len(prem_days) == 6
