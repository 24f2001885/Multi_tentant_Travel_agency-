"""Unit tests for P18 MessageLog categorization, retry/dead-letter backoff, consent re-checks, and SavedTestRecipient."""

from datetime import datetime, timedelta, timezone
import os
from unittest.mock import patch

from app.extensions import db
from app.models.audit_log import AuditLog
from app.models.message_log import MessageLog, SavedTestRecipient
from app.services import auth_service, message_log_service, notification_service
from app.tenancy.scoping import tenant_context


def test_dispatch_writes_message_log_with_mapped_categories(app, org_a, make_user):
    with app.app_context(), tenant_context(org_a.id):
        user = make_user(org_a, role="trekker", email="log_cat@example.com")
        auth_service.record_consent(user, "email", "transactional", granted=True, source="test")
        db.session.commit()

        with patch("app.services.notification_service._send_email_adapter", return_value=("sent", "msg_otp_1")):
            notification_service.dispatch(user, "email", "transactional", "otp_reset", {"raw_token": "tok"}, critical=True)
            notification_service.dispatch(user, "email", "transactional", "invoice", {"body": "Inv"})
            db.session.commit()

        logs = MessageLog.query.filter_by(user_id=user.id).order_by(MessageLog.created_at.asc()).all()
        cats = {l.template_key: l.category for l in logs}
        assert cats["otp_reset"] == "reset_link"
        assert cats["invoice"] == "invoice"


def test_retry_backoff_dead_letter_and_consent_recheck(app, org_a, make_user):
    with app.app_context(), tenant_context(org_a.id):
        admin = make_user(org_a, role="admin", email="retry_admin@example.com")
        trekker = make_user(org_a, role="trekker", email="retry_trekker@example.com")
        auth_service.record_consent(trekker, "email", "transactional", granted=True, source="test")
        db.session.commit()

        # 1. Failed send -> records failed + next_retry_at
        with patch("app.services.notification_service._send_email_adapter", return_value=("failed", None)):
            notification_service.dispatch(
                trekker,
                "email",
                "transactional",
                "booking_confirmed",
                {"body": "Test"},
            )
            db.session.commit()

        entry = MessageLog.query.filter_by(user_id=trekker.id, template_key="booking_confirmed").first()
        assert entry.status == "failed"
        assert entry.attempt_count == 1
        assert entry.next_retry_at is not None

        # Backoff enforcement when bypass_backoff=False
        entry.next_retry_at = datetime.now(timezone.utc) + timedelta(minutes=10)
        assert message_log_service.retry_message(entry, actor=admin, bypass_backoff=False) == "backoff_wait"

        # 2. Failed retries until max_attempts (3) -> dead_letter + AuditLog
        with patch("app.services.notification_service._send_email_adapter", return_value=("failed", None)):
            assert message_log_service.retry_message(entry, actor=admin, bypass_backoff=True) == "failed"
            assert entry.attempt_count == 2
            assert message_log_service.retry_message(entry, actor=admin, bypass_backoff=True) == "dead_letter"
            assert entry.attempt_count == 3
            db.session.commit()

        dead_audit = AuditLog.query.filter_by(target_type="message_log", action="message.dead_letter").first()
        assert dead_audit is not None
        assert str(entry.id) in (dead_audit.details or "")

        # 3. Revoked consent blocks non-critical retry, but critical=True still succeeds
        non_crit = message_log_service.record_dispatch_attempt(
            org_id=org_a.id,
            user_id=trekker.id,
            channel="email",
            dispatch_category="marketing",
            template_key="campaign_marketing",
            recipient_address=trekker.email,
            status="failed",
            critical=False,
        )
        crit_log = message_log_service.record_dispatch_attempt(
            org_id=org_a.id,
            user_id=trekker.id,
            channel="email",
            dispatch_category="transactional",
            template_key="otp_reset",
            recipient_address=trekker.email,
            status="failed",
            critical=True,
            context={"raw_token": "tok_retry"},
        )
        auth_service.record_consent(trekker, "email", "marketing", granted=False, source="test")
        auth_service.record_consent(trekker, "email", "transactional", granted=False, source="test")
        db.session.commit()

        assert message_log_service.retry_message(non_crit, actor=admin, bypass_backoff=True) == "blocked"
        with patch("app.services.notification_service._send_email_adapter", return_value=("sent", "crit_ok_1")):
            assert message_log_service.retry_message(crit_log, actor=admin, bypass_backoff=True) == "sent"


def test_saved_test_recipient_empty_and_no_hardcoded_personal_numbers(app, org_a, make_user):
    with app.app_context(), tenant_context(org_a.id):
        admin = make_user(org_a, role="admin", email="empty_rec@example.com")
        db.session.commit()
        assert message_log_service.list_saved_test_recipients(org_a.id, admin.id) == []

    # Assert forbidden personal test number never appears in app/
    app_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "app"))
    for root, _, files in os.walk(app_root):
        for fname in files:
            if fname.endswith((".py", ".html", ".js")):
                fpath = os.path.join(root, fname)
                with open(fpath, "r", encoding="utf-8", errors="ignore") as f:
                    assert "6394843151" not in f.read(), f"Hardcoded number found in {fpath}"
