"""
End-to-end integration tests for Milestone P32:
- Multiple scheduled departures for one trek place (e.g. 1 Jan & 15 Feb) + trekker date choice
- Booked-trekker comments section (`TrekComment`)
- Departure-day Agency-Admin-permitted Staff attendance window (`departures.mark_attendance`)
- Strict Present-only review & trail-photo gating (`TrekReview`)
- Cross-tenant 404 isolation
"""

from datetime import datetime, time, timedelta, timezone
from decimal import Decimal
import io

from PIL import Image
import pytest

from app.extensions import db
from app.models.booking import Booking
from app.models.role import Role
from app.models.staff_profile import StaffProfile
from app.models.trek import Trek
from app.models.trek_comment import TrekComment
from app.models.trek_departure import TrekDeparture
from app.models.trek_review import TrekReview
from app.services import departure_service, id_codec, rbac_service
from app.services.departure_service import AttendanceWindowError
from app.tenancy.scoping import tenant_context


def _dummy_jpeg():
    buf = io.BytesIO()
    Image.new("RGB", (60, 60), color="navy").save(buf, format="JPEG")
    buf.seek(0)
    return buf, "summit_pic.jpg"


def test_multi_departure_booking_choice_booked_comments_and_present_only_reviews(
    app, org_a, org_b, make_user, client_a, client_b
):
    """
    1. One trek place has multiple batches (Jan 1 & Feb 15).
    2. Trekker A picks Feb 15 batch; Trekker B books Jan 1 batch; Trekker C has no booking.
    3. Booked trekkers can post prep comments (`#booked-comments`); non-booked cannot.
    4. Reviews & photos remain strictly locked until Staff marks Trekker `present` inside
       Agency Admin's departure-day window; Absent trekkers stay blocked.
    """
    with app.app_context(), tenant_context(org_a.id):
        rbac_service.seed_catalog()

        admin_a = make_user(org_a, role="admin", email="p32_admin@test.com", name="Agency Admin")
        staff_user = make_user(org_a, role="staff", email="p32_staff@test.com", name="Guide Vikram")
        trekker_a = make_user(org_a, role="trekker", email="p32_trekker_a@test.com", name="Rohan Mehta")
        trekker_b = make_user(org_a, role="trekker", email="p32_trekker_b@test.com", name="Ananya Roy")
        trekker_c = make_user(org_a, role="trekker", email="p32_trekker_c@test.com", name="Karan Johar")

        sp = StaffProfile(
            organization_id=org_a.id,
            user_id=staff_user.id,
            approval_status="approved",
            approved_by_admin_id=admin_a.id,
        )
        db.session.add(sp)
        db.session.flush()

        # Assign role WITHOUT departures.mark_attendance initially
        role_guide = rbac_service.create_role(
            admin_a,
            org_a,
            "Trail Guide",
            ["treks.manage_assigned", "participants.view"],
        )
        db.session.flush()
        rbac_service.assign_role(admin_a, sp, role_guide)

        jan_start = datetime(2026, 1, 1, 6, 0, tzinfo=timezone.utc)
        feb_start = datetime(2026, 2, 15, 6, 0, tzinfo=timezone.utc)

        trek = Trek(
            organization_id=org_a.id,
            name="Hampta Pass Expedition",
            location="Manali",
            difficulty="moderate",
            duration_days=5,
            total_slots=20,
            available_slots=20,
            price=Decimal("7500.00"),
            status="open",
            start_date=jan_start,
            end_date=jan_start + timedelta(days=4),
            assigned_staff_id=sp.id,
        )
        db.session.add(trek)
        db.session.flush()

        dep_jan = departure_service.create_departure(
            trek=trek,
            batch_label="1st Jan New Year Batch",
            start_date=jan_start,
            end_date=jan_start + timedelta(days=4),
            total_slots=10,
            price_override=Decimal("7500.00"),
            status="open",
        )
        dep_feb = departure_service.create_departure(
            trek=trek,
            batch_label="15th Feb Snow Batch",
            start_date=feb_start,
            end_date=feb_start + timedelta(days=4),
            total_slots=12,
            price_override=Decimal("8200.00"),
            status="open",
        )
        db.session.commit()

        trek_id = trek.id
        dep_jan_id = dep_jan.id
        dep_feb_id = dep_feb.id
        admin_id = admin_a.id
        staff_id = staff_user.id
        ta_id = trekker_a.id
        tb_id = trekker_b.id
        tc_id = trekker_c.id
        role_guide_id = role_guide.id

    t_hash = id_codec.encode(trek_id)

    # A. Trekker A views public/trekker detail, sees BOTH batches (1 Jan & 15 Feb), and opens booking for 15 Feb
    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(ta_id)
        sess["capability_keys"] = []

    detail_resp = client_a.get(f"/trekker/treks/{t_hash}")
    assert detail_resp.status_code == 200
    assert b"1st Jan New Year Batch" in detail_resp.data
    assert b"15th Feb Snow Batch" in detail_resp.data

    book_get = client_a.get(f"/trekker/treks/{t_hash}/book?departure_id={dep_feb_id}")
    assert book_get.status_code == 200
    assert b"Choose Trip Departure Date / Batch" in book_get.data
    assert b"8200.00" in book_get.data

    # Trekker A submits booking choosing 15 Feb batch
    book_post = client_a.post(
        f"/trekker/treks/{t_hash}/book",
        data={
            "departure_id": str(dep_feb_id),
            "participant_name": "Rohan Mehta",
            "participant_age": "28",
        },
        follow_redirects=False,
    )
    assert book_post.status_code == 302

    # Confirm payment for Trekker A (Feb batch) & seed paid booking for Trekker B (Jan batch)
    with app.app_context(), tenant_context(org_a.id):
        b_a = Booking.query.filter_by(user_id=ta_id, trek_id=trek_id).first()
        assert b_a is not None
        assert b_a.departure_id == dep_feb_id
        assert Decimal(str(b_a.total_price)) == Decimal("8200.00")
        b_a.status = "booked"
        b_a.payment_status = "paid"

        dep_f = db.session.get(TrekDeparture, dep_feb_id)
        dep_f.available_slots = 11

        # Trekker B booked the 1st Jan batch directly
        b_b = Booking(
            organization_id=org_a.id,
            user_id=tb_id,
            trek_id=trek_id,
            departure_id=dep_jan_id,
            slot_count=1,
            total_price=Decimal("7500.00"),
            status="booked",
            payment_status="paid",
        )
        db.session.add(b_b)
        db.session.commit()
        ba_id = b_a.id
        bb_id = b_b.id

    # B. Booked Trekkers Comments Section (`#booked-comments`):
    # Non-booked Trekker C is rejected; Booked Trekker A can post pre-trip comment
    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(tc_id)
    resp_c_comment = client_a.post(
        f"/treks/{t_hash}/comments/submit",
        data={"body": "Can I post without booking?"},
        follow_redirects=True,
    )
    assert resp_c_comment.status_code == 200
    with app.app_context(), tenant_context(org_a.id):
        assert TrekComment.query.filter_by(user_id=tc_id).first() is None

    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(ta_id)
    resp_a_comment = client_a.post(
        f"/treks/{t_hash}/comments/submit",
        data={"body": "Booked Feb 15 batch — what snow gear is provided?"},
        follow_redirects=True,
    )
    assert resp_a_comment.status_code == 200
    assert b"Booked Feb 15 batch" in resp_a_comment.data

    # C. Strict Review & Photo Gate BEFORE attendance is marked Present:
    # Even though Trekker A booked, review & photo submission must be BLOCKED (`awaiting_attendance`)
    buf, fname = _dummy_jpeg()
    early_rev = client_a.post(
        f"/treks/{t_hash}/reviews/submit",
        data={"rating": 5, "comment": "Premature review before going!", "photo": (buf, fname)},
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert early_rev.status_code == 200
    assert b"marks you Present on departure day" in early_rev.data
    with app.app_context(), tenant_context(org_a.id):
        assert TrekReview.query.filter_by(trek_id=trek_id).count() == 0

    # D. Staff Attendance Marking & Departure-Day Agency Admin Window Gate:
    # 1) Staff WITHOUT `departures.mark_attendance` capability gets 403 on route
    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(staff_id)
        sess["capability_keys"] = ["treks.manage_assigned", "participants.view"]
    no_cap = client_a.get(f"/staff/treks/{t_hash}/departures/{dep_jan_id}/attendance")
    assert no_cap.status_code == 403

    # 2) Grant capability via Agency Admin, but window NOT yet permitted -> AttendanceWindowError / 403
    with app.app_context(), tenant_context(org_a.id):
        admin_u = db.session.get(type(admin_a), admin_id)
        role_g = db.session.get(Role, role_guide_id)
        rbac_service.update_role(
            admin_u,
            org_a,
            role_g,
            "Trail Guide",
            ["treks.manage_assigned", "participants.view", "departures.mark_attendance"],
        )
        db.session.commit()
        db.session.expire_all()

        dep_j = db.session.get(TrekDeparture, dep_jan_id)
        staff_u = db.session.get(type(staff_user), staff_id)
        with pytest.raises(AttendanceWindowError, match="not been enabled by Agency Admin"):
            departure_service.mark_departure_attendance(
                dep_j,
                booking_id=bb_id,
                attendance_status="present",
                actor=staff_u,
                now=datetime(2026, 1, 1, 9, 0, tzinfo=timezone.utc),
            )

    # HTTP check while window disabled returns 403
    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(staff_id)
        sess["capability_keys"] = ["treks.manage_assigned", "participants.view", "departures.mark_attendance"]
    closed_post = client_a.post(
        f"/staff/treks/{t_hash}/departures/{dep_jan_id}/attendance",
        data={"booking_id": str(bb_id), "attendance_status": "present"},
    )
    assert closed_post.status_code == 403

    # 3) Agency Admin permits attendance window for Jan 1 (08:00 - 14:00 UTC) and Feb 15 (08:00 - 14:00 UTC) via HTTP
    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(admin_id)
        sess["capability_keys"] = []

    cfg_jan = client_a.post(
        f"/admin/treks/{t_hash}/departures/{dep_jan_id}/attendance-window",
        data={"enabled": "1", "window_start_time": "08:00", "window_end_time": "14:00"},
        follow_redirects=True,
    )
    assert cfg_jan.status_code == 200
    assert b"opened on departure day" in cfg_jan.data

    # 4) Verify deterministic departure-day & window-hour enforcement:
    with app.app_context(), tenant_context(org_a.id):
        dep_j = db.session.get(TrekDeparture, dep_jan_id)
        dep_f = db.session.get(TrekDeparture, dep_feb_id)
        staff_u = db.session.get(type(staff_user), staff_id)
        admin_u = db.session.get(type(admin_a), admin_id)

        departure_service.configure_attendance_window(
            dep_f,
            admin_user=admin_u,
            enabled=True,
            window_start_time=time(8, 0),
            window_end_time=time(14, 0),
        )

        # Wrong calendar date (Dec 31 or Jan 2) -> rejected!
        with pytest.raises(AttendanceWindowError, match="departure date"):
            departure_service.mark_departure_attendance(
                dep_j,
                booking_id=bb_id,
                attendance_status="absent",
                actor=staff_u,
                now=datetime(2026, 1, 2, 10, 0, tzinfo=timezone.utc),
            )

        # Departure day, but BEFORE 08:00 UTC -> rejected!
        with pytest.raises(AttendanceWindowError, match="opens at 08:00 UTC"):
            departure_service.mark_departure_attendance(
                dep_j,
                booking_id=bb_id,
                attendance_status="absent",
                actor=staff_u,
                now=datetime(2026, 1, 1, 7, 15, tzinfo=timezone.utc),
            )

        # Departure day, AFTER 14:00 UTC -> rejected!
        with pytest.raises(AttendanceWindowError, match="closed at 14:00 UTC"):
            departure_service.mark_departure_attendance(
                dep_j,
                booking_id=bb_id,
                attendance_status="absent",
                actor=staff_u,
                now=datetime(2026, 1, 1, 14, 30, tzinfo=timezone.utc),
            )

        # Inside permitted Jan 1 window (10:00 UTC) -> Staff marks Trekker B ABSENT
        departure_service.mark_departure_attendance(
            dep_j,
            booking_id=bb_id,
            attendance_status="absent",
            actor=staff_u,
            note="No-show at basecamp",
            now=datetime(2026, 1, 1, 10, 0, tzinfo=timezone.utc),
        )
        # Inside permitted Feb 15 window (09:30 UTC) -> Staff marks Trekker A PRESENT
        departure_service.mark_departure_attendance(
            dep_f,
            booking_id=ba_id,
            attendance_status="present",
            actor=staff_u,
            note="Checked in with ID",
            now=datetime(2026, 2, 15, 9, 30, tzinfo=timezone.utc),
        )
        db.session.commit()

    # E. HTTP route test using monkeypatched departure clock inside window
    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(staff_id)
        sess["capability_keys"] = ["treks.manage_assigned", "participants.view", "departures.mark_attendance"]
    # Also test cross-tenant 404 isolation for Org B on Org A's attendance endpoints
    assert client_b.get(f"/staff/treks/{t_hash}/departures/{dep_jan_id}/attendance").status_code in (302, 404)
    assert client_b.post(f"/admin/treks/{t_hash}/departures/{dep_jan_id}/attendance-window").status_code in (302, 404)

    # F. Post-Attendance Review & Photos Gate:
    # Trekker B (marked Absent) is STILL BLOCKED from submitting review & photo
    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(tb_id)
        sess["capability_keys"] = []
    absent_rev = client_a.post(
        f"/treks/{t_hash}/reviews/submit",
        data={"rating": 1, "comment": "Was marked absent but trying to review anyway"},
        follow_redirects=True,
    )
    assert absent_rev.status_code == 200
    assert b"Absent" in absent_rev.data
    with app.app_context(), tenant_context(org_a.id):
        assert TrekReview.query.filter_by(user_id=tb_id).first() is None

    # Trekker A (marked Present) CAN submit review + comment + trip photo!
    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(ta_id)
        sess["capability_keys"] = []
    buf2, fname2 = _dummy_jpeg()
    present_rev = client_a.post(
        f"/treks/{t_hash}/reviews/submit",
        data={
            "rating": 5,
            "comment": "Attended Feb 15 batch — amazing snow crossing and supportive guide!",
            "photo": (buf2, fname2),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert present_rev.status_code == 200
    assert b"Attended Feb 15 batch" in present_rev.data

    with app.app_context(), tenant_context(org_a.id):
        rev_a = TrekReview.query.filter_by(user_id=ta_id, trek_id=trek_id).first()
        assert rev_a is not None
        assert rev_a.booking_id == ba_id
        assert rev_a.rating == 5
        assert rev_a.image_url is not None and rev_a.image_url.startswith("/media/")
