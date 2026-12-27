"""
Billing Router, Usage Metering, Daily Rollups, Threshold Alerts,
Monthly Usage Statements, and Tenant API Key Governance (Milestone P19).
"""

from collections import defaultdict, deque
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import logging
import os
import secrets
import threading
from typing import Any, Deque, Dict, List, Optional, Tuple
import uuid

from flask import render_template

from app.extensions import db
from app.models.billing import (
    BILLING_MODES,
    ORIGINATING_SYSTEMS,
    ChannelPricing,
    DailyUsageRollup,
    PlatformBillingTransaction,
    PlatformTenantInvoice,
    TenantApiKey,
    TenantBillingAccount,
    UsageEvent,
)
from app.models.organization import Organization

logger = logging.getLogger(__name__)

TIER_MONTHLY_RENT: Dict[str, Decimal] = {
    "starter": Decimal("999.00"),
    "growth": Decimal("2499.00"),
    "enterprise": Decimal("4999.00"),
    "custom": Decimal("3499.00"),
}

DEFAULT_CHANNEL_RATES: Dict[str, Decimal] = {
    "email": Decimal("0.1000"),
    "sms": Decimal("0.3500"),
    "whatsapp": Decimal("0.7500"),
}

BILLING_MODE_DESCRIPTIONS: Dict[str, str] = {
    "plan": "Fixed Monthly Plan — Includes monthly platform rent and messaging up to Monthly Quota; combined rent + usage + feature invoice generated per cycle.",
    "prepaid": "Prepaid Wallet Credits — Deducts each sent message's unit cost from Credit Balance in real time; blocks non-critical sends if credits run out.",
    "postpaid": "Postpaid Metered + Rent — Allows messaging up to Monthly Quota and settles monthly rent, messaging usage, and feature add-ons on cycle invoice or Autopay.",
}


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
    """Fetches or auto-provisions a billing account from DB plan configs and platform settings."""
    from app.services import platform_config_service

    acct = TenantBillingAccount.query.filter_by(organization_id=org_id).first()
    if acct is None:
        org = db.session.get(Organization, org_id)
        tier = (getattr(org, "subscription_tier", None) or "enterprise").strip().lower()
        default_rent = platform_config_service.get_tier_monthly_rent(tier)
        quota_override = platform_config_service.get_tenant_override_str(org_id, "default_monthly_quota_units")
        default_quota = (
            int(Decimal(quota_override))
            if quota_override is not None
            else platform_config_service.get_tier_default_quota(tier)
        )
        due_day = platform_config_service.get_setting_int("default_payment_due_day", 5, org_id=org_id)
        alert_pct = platform_config_service.get_setting_int("default_alert_threshold_pct", 80, org_id=org_id)
        acct = TenantBillingAccount(
            organization_id=org_id,
            billing_mode="postpaid",
            credit_balance=Decimal("0.0000"),
            monthly_quota_units=default_quota,
            monthly_rent=default_rent,
            feature_usage_charge=Decimal("0.00"),
            autopay_enabled=False,
            payment_due_day=due_day,
            alert_threshold_pct=alert_pct,
        )
        db.session.add(acct)
        db.session.flush()
    return acct


def ensure_default_channel_pricing() -> int:
    """Seeds baseline INR unit pricing per channel when no active ChannelPricing rules exist."""
    existing = ChannelPricing.query.filter_by(is_active=True).count()
    if existing > 0:
        return 0
    created = 0
    for channel, rate in DEFAULT_CHANNEL_RATES.items():
        set_channel_price(channel=channel, unit_cost=rate, category=None, currency="INR")
        created += 1
    db.session.flush()
    return created


def get_effective_monthly_rent(org: Optional[Organization], acct: TenantBillingAccount) -> Decimal:
    """Returns the tenant's configured DB monthly_rent directly (including 0.00 if reduced to zero)."""
    return Decimal(str(acct.monthly_rent if acct.monthly_rent is not None else 0)).quantize(Decimal("0.01"))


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
    from app.models.message_log import MessageLog

    sent_log_count = MessageLog.query.filter(
        MessageLog.organization_id == org_id,
        MessageLog.status.in_(("sent", "delivered")),
        MessageLog.created_at >= start,
        MessageLog.created_at < end,
    ).count()
    return {
        "period": f"{yr:04d}-{mo:02d}",
        "account": acct,
        "total_units": total_units,
        "total_cost": total_cost,
        "sent_log_count": sent_log_count,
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


def update_tenant_billing_settings(
    org_id: uuid.UUID,
    *,
    billing_mode: Optional[str] = None,
    credit_balance: Optional[Decimal] = None,
    monthly_quota_units: Optional[int] = None,
    monthly_rent: Optional[Decimal] = None,
    feature_usage_charge: Optional[Decimal] = None,
    autopay_enabled: Optional[bool] = None,
    autopay_reference: Optional[str] = None,
    payment_due_day: Optional[int] = None,
) -> TenantBillingAccount:
    """Updates billing mode, rent, feature charges, quota, credit balance, and autopay settings."""
    acct = get_or_create_billing_account(org_id)
    if billing_mode is not None:
        mode = billing_mode.strip().lower()
        if mode not in BILLING_MODES:
            raise ValueError(f"Unsupported billing_mode: {billing_mode}")
        acct.billing_mode = mode
    if credit_balance is not None:
        acct.credit_balance = Decimal(str(credit_balance))
    if monthly_quota_units is not None:
        acct.monthly_quota_units = max(0, int(monthly_quota_units))
    if monthly_rent is not None:
        rent_dec = Decimal(str(monthly_rent)).quantize(Decimal("0.01"))
        if rent_dec < Decimal("0"):
            raise ValueError("Monthly rent cannot be negative.")
        acct.monthly_rent = rent_dec
    if feature_usage_charge is not None:
        feat_dec = Decimal(str(feature_usage_charge)).quantize(Decimal("0.01"))
        if feat_dec < Decimal("0"):
            raise ValueError("Feature usage charge cannot be negative.")
        acct.feature_usage_charge = feat_dec
    if autopay_enabled is not None:
        acct.autopay_enabled = bool(autopay_enabled)
    if autopay_reference is not None:
        acct.autopay_reference = autopay_reference.strip()[:120] or None
    if payment_due_day is not None:
        acct.payment_due_day = min(28, max(1, int(payment_due_day)))
    db.session.flush()
    return acct


def get_feature_usage_summary(org: Optional[Organization], org_id: uuid.UUID) -> Dict[str, Any]:
    """Summarizes enabled SaaS features and active resource usage for platform billing."""
    from app.models.ad_slot import AdSlot
    from app.models.domain import Domain
    from app.models.tenant_backup import TenantBackup

    enabled_features = list(getattr(org, "features", None) or [])
    custom_domains = Domain.query.filter_by(organization_id=org_id).count()
    ad_slots = AdSlot.query.filter_by(organization_id=org_id, is_active=True).count()
    backups_count = TenantBackup.query.filter_by(organization_id=org_id).count()
    return {
        "enabled_features": enabled_features,
        "feature_count": len(enabled_features),
        "domains_count": custom_domains,
        "active_ad_slots": ad_slots,
        "backups_count": backups_count,
    }


def _next_cycle_due_date(due_day: int, ref_date: Optional[date] = None) -> date:
    """Computes the next monthly payment deadline date for the configured due day (1-28)."""
    today = ref_date or date.today()
    day = min(28, max(1, int(due_day or 5)))
    if today.day <= day:
        return today.replace(day=day)
    if today.month == 12:
        return date(today.year + 1, 1, day)
    return date(today.year, today.month + 1, day)


def get_tenant_owner_email(org: Optional[Organization]) -> Optional[str]:
    """Resolves the primary email address of the tenant owner / admin for billing notices."""
    if not org:
        return None
    if org.tenant_admin and getattr(org.tenant_admin, "email", None):
        return org.tenant_admin.email
    return (org.contact_email or "").strip() or None


def get_tenant_billing_overview(
    org_id: uuid.UUID,
    year: Optional[int] = None,
    month: Optional[int] = None,
) -> Dict[str, Any]:
    """Returns full tenant billing state: usage statement, rent, autopay collections, due balance, invoices, and txns."""
    org = db.session.get(Organization, org_id)
    statement = get_monthly_statement(org_id, year=year, month=month)
    acct = statement["account"]
    monthly_rent = get_effective_monthly_rent(org, acct)
    feature_charge = Decimal(str(acct.feature_usage_charge or 0)).quantize(Decimal("0.01"))
    feature_summary = get_feature_usage_summary(org, org_id)

    invoices = (
        PlatformTenantInvoice.query.filter_by(organization_id=org_id)
        .order_by(PlatformTenantInvoice.created_at.desc())
        .all()
    )
    transactions = (
        PlatformBillingTransaction.query.filter_by(organization_id=org_id)
        .order_by(PlatformBillingTransaction.created_at.desc())
        .limit(50)
        .all()
    )

    autopay_collected = sum(
        (Decimal(str(t.amount or 0)) for t in transactions if t.transaction_type == "autopay_deduction" and t.status == "success"),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"))
    total_paid = sum(
        (Decimal(str(inv.paid_amount or 0)) for inv in invoices if inv.status != "void"),
        Decimal("0.00"),
    ).quantize(Decimal("0.01"))
    open_invoices = [inv for inv in invoices if inv.status in ("pending", "partial", "overdue")]
    total_due = sum((Decimal(str(inv.due_amount or 0)) for inv in open_invoices), Decimal("0.00")).quantize(
        Decimal("0.01")
    )
    earliest_due_date = min((inv.due_date for inv in open_invoices if inv.due_date), default=None)
    next_due_date = earliest_due_date or _next_cycle_due_date(acct.payment_due_day)

    estimated_cycle_total = (
        monthly_rent + Decimal(str(statement["total_cost"])).quantize(Decimal("0.01")) + feature_charge
    ).quantize(Decimal("0.01"))

    return {
        "org": org,
        "owner_email": get_tenant_owner_email(org),
        "statement": statement,
        "account": acct,
        "monthly_rent": monthly_rent,
        "feature_usage_charge": feature_charge,
        "feature_summary": feature_summary,
        "estimated_cycle_total": estimated_cycle_total,
        "autopay_collected_total": autopay_collected,
        "total_paid": total_paid,
        "total_due": total_due,
        "next_due_date": next_due_date,
        "invoices": invoices,
        "transactions": transactions,
    }


def render_platform_invoice_pdf(inv: PlatformTenantInvoice, org: Organization) -> bytes:
    """Renders PDF bytes for a PlatformTenantInvoice and persists it to disk."""
    recipient_email = inv.emailed_to or get_tenant_owner_email(org)
    html_content = render_template(
        "email/platform_tenant_invoice_pdf.html",
        invoice=inv,
        org=org,
        recipient_email=recipient_email,
        breakdown=inv.breakdown_json or {},
        issued_date=(inv.created_at or datetime.now(timezone.utc)).strftime("%d %b %Y"),
    )
    try:
        from weasyprint import HTML

        pdf_bytes = HTML(string=html_content).write_pdf()
    except Exception:
        pdf_bytes = b"%PDF-1.4\n" + html_content.encode("utf-8")

    pdf_dir = os.path.join(os.getcwd(), "instance", "platform_invoices", str(org.id))
    os.makedirs(pdf_dir, exist_ok=True)
    pdf_abs = os.path.join(pdf_dir, f"{inv.invoice_number}.pdf")
    with open(pdf_abs, "wb") as fh:
        fh.write(pdf_bytes)
    inv.pdf_path = f"instance/platform_invoices/{org.id}/{inv.invoice_number}.pdf"
    db.session.flush()
    return pdf_bytes


def send_platform_tenant_invoice_email(inv: PlatformTenantInvoice, org: Optional[Organization] = None) -> bool:
    """Emails the itemized platform invoice (with PDF attachment) to the tenant owner's email."""
    from app.services import notification_service

    target_org = org or db.session.get(Organization, inv.organization_id)
    recipient_email = get_tenant_owner_email(target_org)
    if not recipient_email:
        return False

    pdf_bytes: Optional[bytes] = None
    if inv.pdf_path:
        abs_path = inv.pdf_path if os.path.isabs(inv.pdf_path) else os.path.join(os.getcwd(), inv.pdf_path)
        if os.path.exists(abs_path):
            with open(abs_path, "rb") as fh:
                pdf_bytes = fh.read()
    if pdf_bytes is None and target_org is not None:
        pdf_bytes = render_platform_invoice_pdf(inv, target_org)

    html_body = render_template(
        "email/platform_tenant_invoice.html",
        invoice=inv,
        org=target_org,
        breakdown=inv.breakdown_json or {},
    )
    subject = (
        f"[Autopay Receipt & Invoice] {inv.invoice_number} ({inv.billing_period}) — {target_org.name}"
        if inv.autopay_deducted
        else f"[Platform Billing Invoice] {inv.invoice_number} ({inv.billing_period}) — {target_org.name}"
    )
    attachments = []
    if pdf_bytes:
        attachments.append(
            {
                "filename": f"{inv.invoice_number}.pdf",
                "content_type": "application/pdf",
                "data": pdf_bytes,
            }
        )
    status, _ = notification_service._send_email_adapter(
        recipient=recipient_email,
        subject=subject,
        html_body=html_body,
        attachments=attachments,
    )
    if status in ("sent", "delivered"):
        inv.emailed_to = recipient_email
        inv.emailed_at = datetime.now(timezone.utc)
        db.session.flush()
        return True
    return False


def generate_platform_tenant_invoice(
    *,
    org_id: uuid.UUID,
    year: Optional[int] = None,
    month: Optional[int] = None,
    monthly_rent: Optional[Decimal] = None,
    feature_usage_charge: Optional[Decimal] = None,
    gst_rate_pct: Optional[Decimal] = None,
    due_date: Optional[date] = None,
    deduct_autopay: bool = False,
    send_email: bool = True,
    notes: Optional[str] = None,
    admin_id: Optional[uuid.UUID] = None,
) -> PlatformTenantInvoice:
    """
    Generates a Platform-to-Tenant invoice combining monthly fixed rent, messaging usage worth,
    and other feature usage charges, optionally deducting via Autopay and emailing the tenant owner.
    """
    from app.services import platform_config_service

    org = db.session.get(Organization, org_id)
    if org is None:
        raise ValueError("Organization not found.")

    statement = get_monthly_statement(org_id, year=year, month=month)
    acct = statement["account"]
    period = statement["period"]
    rent_amt = (
        Decimal(str(monthly_rent)).quantize(Decimal("0.01"))
        if monthly_rent is not None
        else get_effective_monthly_rent(org, acct)
    )
    feat_amt = (
        Decimal(str(feature_usage_charge)).quantize(Decimal("0.01"))
        if feature_usage_charge is not None
        else Decimal(str(acct.feature_usage_charge or 0)).quantize(Decimal("0.01"))
    )
    msg_amt = Decimal(str(statement["total_cost"] or 0)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if rent_amt < Decimal("0") or feat_amt < Decimal("0"):
        raise ValueError("Rental and feature usage amounts cannot be negative.")

    resolved_gst = (
        gst_rate_pct
        if gst_rate_pct is not None
        else platform_config_service.get_setting_decimal(
            "platform_gst_rate_pct", Decimal("18.00"), org_id=org_id
        )
    )
    gst_pct = Decimal(str(resolved_gst or 0)).quantize(Decimal("0.01"))
    subtotal = (rent_amt + msg_amt + feat_amt).quantize(Decimal("0.01"))
    gst_amt = (subtotal * gst_pct / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    total_amt = (subtotal + gst_amt).quantize(Decimal("0.01"))

    yr_part, mo_part = period.split("-")
    org_tag = str(org_id).replace("-", "")[:6].upper()
    existing_count = PlatformTenantInvoice.query.filter_by(billing_period=period).count()
    inv_number = f"PTINV-{yr_part}{mo_part}-{org_tag}-{existing_count + 1:04d}"
    while PlatformTenantInvoice.query.filter_by(invoice_number=inv_number).first() is not None:
        existing_count += 1
        inv_number = f"PTINV-{yr_part}{mo_part}-{org_tag}-{existing_count + 1:04d}"

    resolved_due_date = due_date or _next_cycle_due_date(acct.payment_due_day)
    paid_amt = total_amt if deduct_autopay else Decimal("0.00")
    due_amt = Decimal("0.00") if deduct_autopay else total_amt
    status = "autopaid" if deduct_autopay else "pending"

    feat_summary = get_feature_usage_summary(org, org_id)
    breakdown = {
        "period": period,
        "tier": (org.subscription_tier or "enterprise").lower(),
        "billing_mode": acct.billing_mode,
        "by_channel": {
            ch: {"units": int(vals["units"]), "cost": str(Decimal(str(vals["cost"])).quantize(Decimal("0.01")))}
            for ch, vals in statement["by_channel"].items()
        },
        "by_system": {
            sys_n: {"units": int(vals["units"]), "cost": str(Decimal(str(vals["cost"])).quantize(Decimal("0.01")))}
            for sys_n, vals in statement["by_system"].items()
        },
        "enabled_features": feat_summary["enabled_features"],
        "domains_count": feat_summary["domains_count"],
        "active_ad_slots": feat_summary["active_ad_slots"],
        "gst_rate_pct": str(gst_pct),
        "feature_note": (notes or "").strip()[:120] or "Platform add-ons & module entitlements",
    }

    inv = PlatformTenantInvoice(
        organization_id=org_id,
        invoice_number=inv_number,
        billing_period=period,
        billing_mode=acct.billing_mode,
        monthly_rent_amount=rent_amt,
        messaging_units=int(statement["total_units"]),
        messaging_amount=msg_amt,
        feature_usage_amount=feat_amt,
        subtotal_amount=subtotal,
        gst_amount=gst_amt,
        total_amount=total_amt,
        paid_amount=paid_amt,
        due_amount=due_amt,
        due_date=resolved_due_date,
        status=status,
        autopay_deducted=bool(deduct_autopay),
        breakdown_json=breakdown,
        notes=(notes or "").strip() or None,
        created_by_platform_admin_id=admin_id,
    )
    db.session.add(inv)
    acct.last_billed_period = period
    db.session.flush()

    if deduct_autopay:
        txn = PlatformBillingTransaction(
            organization_id=org_id,
            invoice_id=inv.id,
            transaction_type="autopay_deduction",
            payment_method="autopay",
            amount=total_amt,
            status="success",
            reference_id=acct.autopay_reference or f"AUTO-{uuid.uuid4().hex[:10].upper()}",
            description=f"Autopay deduction for {inv.invoice_number} ({period}): rent + {inv.messaging_units} msgs + features.",
        )
    else:
        txn = PlatformBillingTransaction(
            organization_id=org_id,
            invoice_id=inv.id,
            transaction_type="invoice_issued",
            payment_method="system",
            amount=total_amt,
            status="pending",
            reference_id=inv.invoice_number,
            description=f"Invoice {inv.invoice_number} issued for {period} (due {resolved_due_date.isoformat()}).",
        )
    db.session.add(txn)
    db.session.flush()

    render_platform_invoice_pdf(inv, org)
    if send_email:
        send_platform_tenant_invoice_email(inv, org)

    return inv


def collect_invoice_payment(
    invoice_id: uuid.UUID,
    *,
    amount: Optional[Decimal] = None,
    via_autopay: bool = False,
    reference_id: Optional[str] = None,
) -> PlatformTenantInvoice:
    """Records an Autopay collection or manual settlement against a PlatformTenantInvoice."""
    inv = db.session.get(PlatformTenantInvoice, invoice_id)
    if inv is None:
        raise ValueError("Platform invoice not found.")
    if inv.status in ("void", "paid", "autopaid"):
        raise ValueError(f"Invoice {inv.invoice_number} is already settled or void ({inv.status}).")

    pay_amt = Decimal(str(amount if amount is not None else inv.due_amount)).quantize(Decimal("0.01"))
    if pay_amt <= Decimal("0"):
        raise ValueError("Payment amount must be positive.")

    current_due = Decimal(str(inv.due_amount or 0)).quantize(Decimal("0.01"))
    applied = min(pay_amt, current_due)
    inv.paid_amount = (Decimal(str(inv.paid_amount or 0)) + applied).quantize(Decimal("0.01"))
    inv.due_amount = max(Decimal("0.00"), (Decimal(str(inv.total_amount)) - inv.paid_amount).quantize(Decimal("0.01")))
    if inv.due_amount == Decimal("0.00"):
        inv.status = "autopaid" if via_autopay else "paid"
        if via_autopay:
            inv.autopay_deducted = True
    else:
        inv.status = "partial"

    txn = PlatformBillingTransaction(
        organization_id=inv.organization_id,
        invoice_id=inv.id,
        transaction_type="autopay_deduction" if via_autopay else "manual_payment",
        payment_method="autopay" if via_autopay else "bank_transfer",
        amount=applied,
        status="success",
        reference_id=(reference_id or "").strip() or (
            f"AUTO-{uuid.uuid4().hex[:10].upper()}" if via_autopay else f"PAY-{uuid.uuid4().hex[:10].upper()}"
        ),
        description=f"{'Autopay collection' if via_autopay else 'Manual payment'} for {inv.invoice_number}.",
    )
    db.session.add(txn)
    db.session.flush()
    return inv
