"""
Message Ledger, Daily/Category Analytics, and Audited Idempotent Retry Service (Milestone P18).
"""

from collections import defaultdict
from datetime import datetime, timedelta, timezone
import json
from typing import Any, Dict, List, Optional
import uuid

from app.extensions import db
from app.models.audit_log import AuditLog
from app.models.message_log import MESSAGE_CATEGORIES, MessageLog, SavedTestRecipient


SUBTAB_FILTERS = (
    ("all", "All"),
    ("otp", "OTP"),
    ("reset_link", "Reset link"),
    ("invoice", "Invoice"),
    ("campaign", "Campaign"),
    ("offer", "Offers"),
)


def map_event_category(template_key: str, dispatch_category: str, context: Optional[Dict[str, Any]] = None) -> str:
    """Maps a dispatch template_key/category into one of the canonical ledger categories."""
    ctx = context or {}
    if ctx.get("ledger_category") in MESSAGE_CATEGORIES:
        return ctx["ledger_category"]

    key = (template_key or "").strip().lower()
    if "otp" in key and "reset" not in key:
        return "otp"
    if key in ("otp_reset", "reset_link", "password_reset"):
        return "reset_link"
    if "invoice" in key:
        return "invoice"
    if "waitlist" in key:
        return "waitlist"
    if "booking" in key:
        return "booking"
    if "offer" in key or "review_request" in key or "promo" in key:
        return "offer"
    if dispatch_category == "marketing" or key == "campaign_marketing" or ctx.get("campaign") is not None:
        return "campaign"
    return "other"


def _sanitize_snapshot(context: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Extracts JSON-safe primitive payload fields for retry without keeping ORM objects."""
    ctx = context or {}
    snap: Dict[str, Any] = {}
    for k in ("subject", "body", "html_body", "raw_token", "poster_url", "reason_note"):
        val = ctx.get(k)
        if isinstance(val, (str, int, float, bool)):
            snap[k] = val
    return snap


def record_dispatch_attempt(
    *,
    org_id: uuid.UUID,
    user_id: Optional[int],
    channel: str,
    dispatch_category: str,
    template_key: str,
    recipient_address: str,
    status: str,
    provider_message_id: Optional[str] = None,
    error_message: Optional[str] = None,
    critical: bool = False,
    sender_identity_id: Optional[uuid.UUID] = None,
    campaign_id: Optional[uuid.UUID] = None,
    idempotency_key: Optional[str] = None,
    context: Optional[Dict[str, Any]] = None,
    max_attempts: int = 3,
) -> MessageLog:
    """Writes a MessageLog ledger row and returns it (flushed)."""
    ledger_cat = map_event_category(template_key, dispatch_category, context)
    norm_status = status if status in ("pending", "sent", "delivered", "failed", "dead_letter", "skipped", "blocked") else "failed"
    campaign_obj = (context or {}).get("campaign")
    resolved_campaign_id = campaign_id or getattr(campaign_obj, "id", None)

    next_retry = None
    if norm_status == "failed" and max_attempts > 1:
        next_retry = datetime.now(timezone.utc) + timedelta(minutes=2)

    entry = MessageLog(
        organization_id=org_id,
        user_id=user_id,
        campaign_id=resolved_campaign_id,
        channel=channel,
        category=ledger_cat,
        dispatch_category=dispatch_category or "transactional",
        template_key=(template_key or "unknown")[:128],
        recipient_address=(recipient_address or "unknown")[:255],
        status=norm_status,
        provider_message_id=provider_message_id,
        error_message=error_message,
        attempt_count=1,
        max_attempts=max_attempts,
        next_retry_at=next_retry,
        idempotency_key=idempotency_key or uuid.uuid4().hex,
        critical=bool(critical),
        payload_snapshot=_sanitize_snapshot(context),
        sender_identity_id=sender_identity_id,
    )
    db.session.add(entry)
    db.session.flush()
    return entry


def get_daily_summary(
    logs: List[MessageLog],
) -> Dict[str, Any]:
    """Computes aggregated counts by day, channel, category, and status over a list of MessageLogs."""
    by_day: Dict[str, int] = defaultdict(int)
    by_channel: Dict[str, int] = defaultdict(int)
    by_category: Dict[str, int] = defaultdict(int)
    by_status: Dict[str, int] = defaultdict(int)

    for row in logs:
        day_str = row.created_at.strftime("%Y-%m-%d") if row.created_at else "unknown"
        by_day[day_str] += 1
        by_channel[row.channel] += 1
        by_category[row.category] += 1
        by_status[row.status] += 1

    return {
        "total": len(logs),
        "by_day": sorted(by_day.items(), reverse=True),
        "by_channel": dict(by_channel),
        "by_category": dict(by_category),
        "by_status": dict(by_status),
    }


def retry_message(
    entry: MessageLog,
    actor: Optional[Any] = None,
    bypass_backoff: bool = True,
) -> str:
    """
    Retries a failed MessageLog safely:
    - Transitions to dead_letter when max_attempts is reached or exceeded
    - Enforces exponential backoff unless explicitly manually triggered (bypass_backoff=True)
    - Re-checks consent at retry time (honoring critical carve-out)
    - Updates the existing ledger row and writes an AuditLog entry
    """
    from app.services import notification_service

    if entry.status == "dead_letter":
        return "dead_letter"
    if entry.status not in ("failed", "pending"):
        return entry.status

    now = datetime.now(timezone.utc)
    if entry.attempt_count >= entry.max_attempts:
        entry.status = "dead_letter"
        entry.next_retry_at = None
        entry.error_message = entry.error_message or "Max retry attempts reached."
        _write_retry_audit(entry, actor, "message.dead_letter")
        db.session.flush()
        return "dead_letter"

    if not bypass_backoff and entry.next_retry_at:
        nra = entry.next_retry_at if entry.next_retry_at.tzinfo else entry.next_retry_at.replace(tzinfo=timezone.utc)
        if nra > now:
            return "backoff_wait"

    user = entry.user
    if user is None:
        entry.status = "dead_letter"
        entry.error_message = "Associated recipient user no longer exists."
        _write_retry_audit(entry, actor, "message.dead_letter")
        db.session.flush()
        return "dead_letter"

    # Re-check consent at retry time unless critical carve-out applies
    if not entry.critical and not notification_service.has_active_consent(
        user, entry.channel, entry.dispatch_category or "transactional"
    ):
        entry.status = "blocked"
        entry.next_retry_at = None
        entry.error_message = "Consent revoked prior to retry."
        _write_retry_audit(entry, actor, "message.retry_blocked_consent")
        db.session.flush()
        return "blocked"

    retry_idem_key = f"{entry.idempotency_key or entry.id}:attempt:{entry.attempt_count + 1}"
    entry.attempt_count += 1
    ctx = dict(entry.payload_snapshot or {})
    ctx["retry_idempotency_key"] = retry_idem_key

    status, prov_id = notification_service.dispatch(
        user=user,
        channel=entry.channel,
        category=entry.dispatch_category or "transactional",
        template_key=entry.template_key,
        context=ctx,
        critical=bool(entry.critical),
        skip_new_log=True,
    )

    entry.updated_at = now
    if status in ("sent", "delivered"):
        entry.status = status
        entry.provider_message_id = prov_id or entry.provider_message_id
        entry.error_message = None
        entry.next_retry_at = None
        _write_retry_audit(entry, actor, "message.retried_success")
        db.session.flush()
        return status

    if entry.attempt_count >= entry.max_attempts:
        entry.status = "dead_letter"
        entry.next_retry_at = None
        entry.error_message = f"Failed after {entry.attempt_count} attempts (status={status})."
        _write_retry_audit(entry, actor, "message.dead_letter")
    else:
        entry.status = "failed"
        delay_minutes = 2 ** entry.attempt_count
        entry.next_retry_at = now + timedelta(minutes=delay_minutes)
        entry.error_message = f"Retry #{entry.attempt_count} returned status={status}."
        _write_retry_audit(entry, actor, "message.retried_failed")

    db.session.flush()
    return entry.status


def bulk_retry_failed(org_id: uuid.UUID, log_ids: List[uuid.UUID], actor: Any) -> Dict[str, int]:
    """Retries selected failed messages within an organization and summarizes outcomes."""
    counts = {"sent": 0, "failed": 0, "dead_letter": 0, "blocked": 0, "skipped": 0}
    rows = MessageLog.query.filter(
        MessageLog.organization_id == org_id,
        MessageLog.id.in_(log_ids),
    ).all()
    for row in rows:
        res = retry_message(row, actor=actor, bypass_backoff=True)
        if res in counts:
            counts[res] += 1
        elif res == "delivered":
            counts["sent"] += 1
        else:
            counts["skipped"] += 1
    db.session.flush()
    return counts


def _write_retry_audit(entry: MessageLog, actor: Optional[Any], action: str) -> None:
    actor_id = getattr(actor, "id", None)
    if actor_id is not None and not isinstance(actor_id, int):
        actor_id = None  # AuditLog.actor_user_id is Integer FK to users.id
    audit = AuditLog(
        organization_id=entry.organization_id,
        actor_user_id=actor_id,
        action=action,
        target_type="message_log",
        target_id=0,
        details=json.dumps(
            {
                "message_log_id": str(entry.id),
                "channel": entry.channel,
                "category": entry.category,
                "attempt_count": entry.attempt_count,
                "status": entry.status,
                "idempotency_key": entry.idempotency_key,
            }
        ),
    )
    db.session.add(audit)


def list_saved_test_recipients(org_id: uuid.UUID, user_id: int) -> List[SavedTestRecipient]:
    """Returns per-user saved test recipients (always starts empty until user adds one)."""
    return (
        SavedTestRecipient.query.filter_by(organization_id=org_id, user_id=user_id)
        .order_by(SavedTestRecipient.created_at.desc())
        .all()
    )


def add_saved_test_recipient(
    *,
    org_id: uuid.UUID,
    user_id: int,
    label: str,
    email: Optional[str] = None,
    mobile: Optional[str] = None,
) -> SavedTestRecipient:
    clean_label = (label or "").strip()
    clean_email = (email or "").strip().lower() or None
    clean_mobile = (mobile or "").strip() or None
    if not clean_label:
        raise ValueError("Recipient label is required.")
    if not clean_email and not clean_mobile:
        raise ValueError("Provide an email or mobile number.")
    rec = SavedTestRecipient(
        organization_id=org_id,
        user_id=user_id,
        label=clean_label[:80],
        email=clean_email,
        mobile=clean_mobile,
    )
    db.session.add(rec)
    db.session.flush()
    return rec
