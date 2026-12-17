"""
Billing Router, Usage Metering, Daily Rollups, Threshold Alerts,
Monthly Usage Statements, and Tenant API Key Governance (Milestone P19).
"""

from collections import defaultdict, deque
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import secrets
import threading
from typing import Any, Deque, Dict, List, Optional, Tuple
import uuid

from app.extensions import db
from app.models.billing import (
    BILLING_MODES,
    ORIGINATING_SYSTEMS,
    ChannelPricing,
    DailyUsageRollup,
    TenantApiKey,
    TenantBillingAccount,
    UsageEvent,
)
from app.models.platform_access_log import PlatformAccessLog


class BillingQuotaExceeded(ValueError):
    """Raised when prepaid balance or monthly messaging quota blocks dispatch."""


class ApiKeyAuthError(ValueError):
    """Base error for API key authentication failures."""

    def __init__(self, message: str, status_code: int = 401):
        super().__init__(message)
        self.status_code = status_code


# Thread-safe in-memory per-API-key sliding 60s request counter
_RATE_LOCK = threading.Lock()
_KEY_WINDOW_HITS: Dict[str, Deque[float]] = defaultdict(deque)


def clear_rate_limit_cache() -> None:
    """Clears in-memory API key sliding windows (used in unit tests)."""
    with _RATE_LOCK:
        _KEY_WINDOW_HITS.clear()


def get_or_create_billing_account(org_id: uuid.UUID) -> TenantBillingAccount:
    """Fetches or auto-provisions a postpaid billing account for an organization."""
    acct = TenantBillingAccount.query.filter_by(organization_id=org_id).first()
    if acct is None:
        acct = TenantBillingAccount(
            organization_id=org_id,
            billing_mode="postpaid",
            credit_balance=Decimal("0.0000"),
            monthly_quota_units=10000,
            alert_threshold_pct=80,
        )
        db.session.add(acct)
        db.session.flush()
    return acct


def get_unit_cost(channel: str, dispatch_category: str = "transactional") -> Decimal:
    """Resolves active configured ChannelPricing (category-specific first, then channel fallback)."""
    ch = (channel or "").strip().lower()
    cat = (dispatch_category or "").strip().lower()
    specific = (
        ChannelPricing.query.filter_by(channel=ch, category=cat, is_active=True)
        .order_by(ChannelPricing.effective_from.desc())
        .first()
    )
    if specific is not None:
        return Decimal(str(specific.unit_cost))

    general = (
        ChannelPricing.query.filter(
            ChannelPricing.channel == ch,
            ChannelPricing.category.is_(None),
            ChannelPricing.is_active.is_(True),
        )
        .order_by(ChannelPricing.effective_from.desc())
        .first()
    )
    if general is not None:
        return Decimal(str(general.unit_cost))

    return Decimal("0.0000")


def set_channel_price(
    *,
    channel: str,
    unit_cost: Decimal,
    category: Optional[str] = None,
    currency: str = "INR",
    admin_id: Optional[uuid.UUID] = None,
) -> ChannelPricing:
    """Configures a new active unit rate for a channel/category and logs to PlatformAccessLog."""
    ch = (channel or "").strip().lower()
    if ch not in ("email", "sms", "whatsapp"):
        raise ValueError(f"Unsupported channel: {channel}")
    cost_dec = Decimal(str(unit_cost))
    if cost_dec < Decimal("0"):
        raise ValueError("Unit cost cannot be negative.")

    cat_clean = (category or "").strip().lower() or None
    prev_q = ChannelPricing.query.filter_by(channel=ch, is_active=True)
    if cat_clean is None:
        prev_q = prev_q.filter(ChannelPricing.category.is_(None))
    else:
        prev_q = prev_q.filter_by(category=cat_clean)
    for row in prev_q.all():
        row.is_active = False

    new_price = ChannelPricing(
        channel=ch,
        category=cat_clean,
        unit_cost=cost_dec,
        currency=(currency or "INR").upper()[:8],
        effective_from=datetime.now(timezone.utc),
        is_active=True,
    )
    db.session.add(new_price)
    if admin_id is not None:
        import logging
        logging.getLogger(__name__).info(
            "PlatformAdmin %s set pricing %s/%s = %s %s",
            admin_id,
            ch,
            cat_clean or "all",
            cost_dec,
            new_price.currency,
        )
    db.session.flush()
    return new_price


def get_month_units_used(org_id: uuid.UUID, ref_dt: Optional[datetime] = None) -> int:
    """Returns total billed usage units for the calendar month of ref_dt."""
    now = ref_dt or datetime.now(timezone.utc)
    month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    rows = UsageEvent.query.filter(
        UsageEvent.organization_id == org_id,
        UsageEvent.created_at >= month_start,
    ).all()
    return sum(int(r.units or 0) for r in rows)


def check_billing_eligibility(
    org_id: uuid.UUID,
    channel: str,
    dispatch_category: str = "transactional",
    units: int = 1,
    critical: bool = False,
) -> Tuple[bool, Optional[str]]:
    """
    Billing router gate before sending:
    - Critical OTP / password reset sends are never dropped for low credits unless account is suspended.
    - Prepaid mode blocks when credit_balance < estimated cost.
    - Monthly quota blocks when used + units > monthly_quota_units (if > 0).
    """
    acct = get_or_create_billing_account(org_id)
    if acct.is_suspended:
        return False, "Messaging billing account is suspended."
    if critical:
        return True, None

    unit_cost = get_unit_cost(channel, dispatch_category)
    est_cost = unit_cost * Decimal(units)
    if acct.billing_mode == "prepaid" and Decimal(str(acct.credit_balance)) < est_cost:
        return False, "Insufficient prepaid messaging credits."

    if acct.monthly_quota_units and acct.monthly_quota_units > 0:
        used = get_month_units_used(org_id)
        if used + units > acct.monthly_quota_units:
            return False, f"Monthly messaging quota exceeded ({used}/{acct.monthly_quota_units})."

    return True, None


def record_usage_event(
    *,
    org_id: uuid.UUID,
    channel: str,
    category: str,
    dispatch_category: str,
    originating_system: str = "app",
    api_key_id: Optional[uuid.UUID] = None,
    message_log_id: Optional[uuid.UUID] = None,
    units: int = 1,
) -> UsageEvent:
    """Records a UsageEvent, updates DailyUsageRollup, deducts prepaid balance, and checks quota alerts."""
    sys_name = (originating_system or "app").strip().lower()
    if sys_name not in ORIGINATING_SYSTEMS:
        sys_name = "app"

    unit_cost = get_unit_cost(channel, dispatch_category)
    total_cost = unit_cost * Decimal(units)
    now = datetime.now(timezone.utc)
    today = now.date()

    ev = UsageEvent(
        organization_id=org_id,
        channel=channel,
        category=category or "other",
        dispatch_category=dispatch_category or "transactional",
        originating_system=sys_name,
        api_key_id=api_key_id,
        message_log_id=message_log_id,
        units=units,
        unit_cost=unit_cost,
        total_cost=total_cost,
        created_at=now,
    )
    db.session.add(ev)

    rollup = DailyUsageRollup.query.filter_by(
        organization_id=org_id,
        rollup_date=today,
        channel=channel,
        originating_system=sys_name,
    ).first()
    if rollup is None:
        rollup = DailyUsageRollup(
            organization_id=org_id,
            rollup_date=today,
            channel=channel,
            originating_system=sys_name,
            total_units=units,
            total_cost=total_cost,
            updated_at=now,
        )
        db.session.add(rollup)
    else:
        rollup.total_units = int(rollup.total_units or 0) + units
        rollup.total_cost = Decimal(str(rollup.total_cost or 0)) + total_cost
        rollup.updated_at = now

    acct = get_or_create_billing_account(org_id)
    if acct.billing_mode == "prepaid" and total_cost > Decimal("0"):
        acct.credit_balance = Decimal(str(acct.credit_balance)) - total_cost

    if acct.monthly_quota_units and acct.monthly_quota_units > 0 and acct.alert_threshold_pct:
        # Include the new event just added cleanly
        db.session.flush()
        used = get_month_units_used(org_id, ref_dt=now)
        threshold_units = (acct.monthly_quota_units * acct.alert_threshold_pct) / 100.0
        if used >= threshold_units and acct.alert_sent_at is None:
            acct.alert_sent_at = now

    db.session.flush()
    return ev


def get_monthly_statement(org_id: uuid.UUID, year: Optional[int] = None, month: Optional[int] = None) -> Dict[str, Any]:
    """Aggregates usage units and costs by channel and originating_system for a billing month."""
    now = datetime.now(timezone.utc)
    yr = year or now.year
    mo = month or now.month
    start = datetime(yr, mo, 1, tzinfo=timezone.utc)
    if mo == 12:
        end = datetime(yr + 1, 1, 1, tzinfo=timezone.utc)
    else:
        end = datetime(yr, mo + 1, 1, tzinfo=timezone.utc)

    events = UsageEvent.query.filter(
        UsageEvent.organization_id == org_id,
        UsageEvent.created_at >= start,
        UsageEvent.created_at < end,
    ).all()

    by_channel: Dict[str, Dict[str, Any]] = defaultdict(lambda: {"units": 0, "cost": Decimal("0.0000")})
    by_system: Dict[str, Dict[str, Any]] = defaultdict(lambda: {"units": 0, "cost": Decimal("0.0000")})
    total_units = 0
    total_cost = Decimal("0.0000")

    for ev in events:
        u = int(ev.units or 0)
        c = Decimal(str(ev.total_cost or 0))
        total_units += u
        total_cost += c
        by_channel[ev.channel]["units"] += u
        by_channel[ev.channel]["cost"] += c
        by_system[ev.originating_system]["units"] += u
        by_system[ev.originating_system]["cost"] += c

    acct = get_or_create_billing_account(org_id)
    return {
        "period": f"{yr:04d}-{mo:02d}",
        "account": acct,
        "total_units": total_units,
        "total_cost": total_cost,
        "by_channel": {k: {"units": v["units"], "cost": v["cost"]} for k, v in by_channel.items()},
        "by_system": {k: {"units": v["units"], "cost": v["cost"]} for k, v in by_system.items()},
    }


def _hash_api_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def create_api_key(
    *,
    org_id: uuid.UUID,
    name: str,
    scopes: Optional[List[str]] = None,
    rate_limit_per_min: int = 60,
) -> Tuple[TenantApiKey, str]:
    """Generates a new tenant-scoped API key returning (TenantApiKey, raw_key_once)."""
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("API key name is required.")
    raw_secret = f"tma_live_{secrets.token_urlsafe(24)}"
    row = TenantApiKey(
        organization_id=org_id,
        name=clean_name[:80],
        key_prefix=raw_secret[:12],
        key_hash=_hash_api_key(raw_secret),
        scopes=scopes or ["messages:send"],
        rate_limit_per_min=max(1, int(rate_limit_per_min or 60)),
        is_active=True,
    )
    db.session.add(row)
    db.session.flush()
    return row, raw_secret


def authenticate_api_key(
    raw_key: str,
    *,
    required_scope: Optional[str] = None,
    expected_org_id: Optional[uuid.UUID] = None,
) -> TenantApiKey:
    """Validates hash, active status, host/org barrier, required scope, and per-minute rate limit."""
    token = (raw_key or "").strip()
    if not token:
        raise ApiKeyAuthError("Missing API key.", status_code=401)

    key_hash = _hash_api_key(token)
    key_row = TenantApiKey.query.filter_by(key_hash=key_hash, is_active=True).first()
    if key_row is None:
        raise ApiKeyAuthError("Invalid or revoked API key.", status_code=401)

    if expected_org_id is not None and key_row.organization_id != expected_org_id:
        raise ApiKeyAuthError("API key not found for this host.", status_code=404)

    if required_scope and required_scope not in (key_row.scopes or []):
        raise ApiKeyAuthError(f"Missing required scope '{required_scope}'.", status_code=403)

    now_ts = datetime.now(timezone.utc).timestamp()
    cutoff = now_ts - 60.0
    key_bucket = str(key_row.id)
    with _RATE_LOCK:
        dq = _KEY_WINDOW_HITS[key_bucket]
        while dq and dq[0] < cutoff:
            dq.popleft()
        if len(dq) >= int(key_row.rate_limit_per_min or 60):
            raise ApiKeyAuthError("API key rate limit exceeded.", status_code=429)
        dq.append(now_ts)

    key_row.last_used_at = datetime.now(timezone.utc)
    db.session.flush()
    return key_row
