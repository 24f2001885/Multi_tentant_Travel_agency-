"""
Canonical Event Catalog, Starter Templates, Sandboxed Jinja2 Rendering,
Policy Footers, and Meta WhatsApp Template Submission/Sync (Milestone P17).
"""

from datetime import datetime, timezone
import html
import os
import re
from typing import Any, Dict, List, Optional, Tuple
import uuid

from jinja2 import exceptions as jinja_exceptions
from jinja2.sandbox import SandboxedEnvironment

from app.extensions import db
from app.models.message_template import MessageTemplate, MessageTemplateRequest
from app.services import policy_service, sender_identity_service


class TemplateSecurityError(ValueError):
    """Raised when a template contains or triggers an unsafe Jinja2 expression."""


class TemplateApprovalError(ValueError):
    """Raised when attempting to use an unapproved WhatsApp template."""


CHANNELS = ("email", "sms", "whatsapp")
META_CATEGORIES = ("utility", "marketing", "authentication")

ALLOWED_TEMPLATE_VARIABLES = frozenset(
    {
        "user_name",
        "first_name",
        "org_name",
        "otp_code",
        "reset_url",
        "trek_name",
        "booking_id",
        "booking_status",
        "booking_url",
        "payment_url",
        "amount",
        "invoice_number",
        "invoice_url",
        "refund_amount",
        "reason_note",
        "ticket_subject",
        "ticket_reply",
        "ticket_url",
        "departure_date",
        "review_url",
        "unsubscribe_url",
        "campaign_body",
    }
)

EVENT_CATALOG: Dict[str, Dict[str, Any]] = {
    "otp": {
        "label": "Verification OTP",
        "category": "transactional",
        "meta_category": "authentication",
        "variables": ["user_name", "first_name", "otp_code", "org_name"],
    },
    "reset_link": {
        "label": "Password Reset Link",
        "category": "transactional",
        "meta_category": "authentication",
        "variables": ["user_name", "first_name", "reset_url", "org_name"],
    },
    "booking_confirmed": {
        "label": "Booking Confirmed",
        "category": "transactional",
        "meta_category": "utility",
        "variables": ["first_name", "trek_name", "booking_id", "amount", "booking_url", "org_name"],
    },
    "booking_cancelled": {
        "label": "Booking Cancelled",
        "category": "transactional",
        "meta_category": "utility",
        "variables": ["first_name", "trek_name", "booking_id", "reason_note", "booking_url", "org_name"],
    },
    "waitlist_offer": {
        "label": "Waitlist Slot Offer",
        "category": "transactional",
        "meta_category": "utility",
        "variables": ["first_name", "trek_name", "payment_url", "booking_url", "org_name"],
    },
    "invoice": {
        "label": "GST Invoice Issued",
        "category": "transactional",
        "meta_category": "utility",
        "variables": ["first_name", "trek_name", "invoice_number", "amount", "invoice_url", "org_name"],
    },
    "refund_processed": {
        "label": "Refund Processed",
        "category": "transactional",
        "meta_category": "utility",
        "variables": ["first_name", "trek_name", "booking_id", "refund_amount", "booking_url", "org_name"],
    },
    "payment_failed": {
        "label": "Payment Failed",
        "category": "transactional",
        "meta_category": "utility",
        "variables": ["first_name", "trek_name", "booking_id", "payment_url", "reason_note", "org_name"],
    },
    "staff_approved": {
        "label": "Staff Account Approved",
        "category": "transactional",
        "meta_category": "utility",
        "variables": ["first_name", "user_name", "org_name"],
    },
    "ticket_reply": {
        "label": "Support Ticket Reply",
        "category": "transactional",
        "meta_category": "utility",
        "variables": ["first_name", "ticket_subject", "ticket_reply", "ticket_url", "org_name"],
    },
    "departure_reminder": {
        "label": "Departure Reminder",
        "category": "transactional",
        "meta_category": "utility",
        "variables": ["first_name", "trek_name", "departure_date", "booking_url", "org_name"],
    },
    "review_request": {
        "label": "Post-Trek Review Request",
        "category": "marketing",
        "meta_category": "marketing",
        "variables": ["first_name", "trek_name", "review_url", "unsubscribe_url", "org_name"],
    },
    "campaign_marketing": {
        "label": "Promotional Campaign",
        "category": "marketing",
        "meta_category": "marketing",
        "variables": ["first_name", "campaign_body", "unsubscribe_url", "org_name"],
    },
}

EVENT_ALIASES: Dict[str, str] = {
    "otp_reset": "reset_link",
    "ticket_response": "ticket_reply",
}

# Event -> default (email subject, body, action_button_label, action_button_url_var)
STARTER_LIBRARY: Dict[str, Dict[str, Any]] = {
    "otp": {
        "subject": "Your Verification Code — {{ org_name }}",
        "body": "Hello {{ first_name }}, your verification code is {{ otp_code }}. It expires in 10 minutes.",
        "action_button_label": None,
        "action_button_url_var": None,
        "meta_template_name": "tma_auth_otp_v1",
    },
    "reset_link": {
        "subject": "Reset Your Password — {{ org_name }}",
        "body": "Hello {{ first_name }}, use the link below to reset your password safely.",
        "action_button_label": "Reset password",
        "action_button_url_var": "reset_url",
        "meta_template_name": "tma_password_reset_v1",
    },
    "booking_confirmed": {
        "subject": "Booking Confirmed: {{ trek_name }}",
        "body": "Hi {{ first_name }}, your booking {{ booking_id }} for {{ trek_name }} (₹{{ amount }}) is confirmed.",
        "action_button_label": "View booking",
        "action_button_url_var": "booking_url",
        "meta_template_name": "booking_confirmation_v1",
    },
    "booking_cancelled": {
        "subject": "Booking Cancelled: {{ trek_name }}",
        "body": "Hi {{ first_name }}, your booking {{ booking_id }} for {{ trek_name }} was cancelled. {{ reason_note }}",
        "action_button_label": "View booking",
        "action_button_url_var": "booking_url",
        "meta_template_name": "booking_cancellation_v1",
    },
    "waitlist_offer": {
        "subject": "Spot Available for {{ trek_name }}!",
        "body": "Good news {{ first_name }}! A spot opened up for {{ trek_name }}. Complete payment before the offer expires.",
        "action_button_label": "Pay now",
        "action_button_url_var": "payment_url",
        "meta_template_name": "waitlist_offer_v1",
    },
    "invoice": {
        "subject": "GST Tax Invoice {{ invoice_number }} — {{ org_name }}",
        "body": "Hi {{ first_name }}, your invoice {{ invoice_number }} for {{ trek_name }} (₹{{ amount }}) is ready.",
        "action_button_label": "Download invoice",
        "action_button_url_var": "invoice_url",
        "meta_template_name": "gst_invoice_v1",
    },
    "refund_processed": {
        "subject": "Refund Processed: {{ trek_name }}",
        "body": "Hi {{ first_name }}, a refund of ₹{{ refund_amount }} for booking {{ booking_id }} ({{ trek_name }}) has been processed.",
        "action_button_label": "View booking",
        "action_button_url_var": "booking_url",
        "meta_template_name": "refund_processed_v1",
    },
    "payment_failed": {
        "subject": "Action Required: Payment Failed for {{ trek_name }}",
        "body": "Hi {{ first_name }}, your payment attempt for {{ trek_name }} ({{ booking_id }}) did not complete. {{ reason_note }}",
        "action_button_label": "Pay now",
        "action_button_url_var": "payment_url",
        "meta_template_name": "payment_failed_v1",
    },
    "staff_approved": {
        "subject": "Staff Access Approved — {{ org_name }}",
        "body": "Welcome {{ first_name }}, your staff account for {{ org_name }} is now approved.",
        "action_button_label": None,
        "action_button_url_var": None,
        "meta_template_name": "staff_approved_v1",
    },
    "ticket_reply": {
        "subject": "Update on Support Ticket: {{ ticket_subject }}",
        "body": "Hi {{ first_name }}, our team replied to your ticket '{{ ticket_subject }}': {{ ticket_reply }}",
        "action_button_label": "Reply to ticket",
        "action_button_url_var": "ticket_url",
        "meta_template_name": "ticket_reply_v1",
    },
    "departure_reminder": {
        "subject": "Upcoming Trek Departure: {{ trek_name }} on {{ departure_date }}",
        "body": "Hi {{ first_name }}, get ready! Your {{ trek_name }} departure is scheduled for {{ departure_date }}.",
        "action_button_label": "View booking",
        "action_button_url_var": "booking_url",
        "meta_template_name": "departure_reminder_v1",
    },
    "review_request": {
        "subject": "How was {{ trek_name }}? Share your review",
        "body": "Hi {{ first_name }}, thank you for trekking {{ trek_name }} with {{ org_name }}! Tell fellow trekkers about your experience.",
        "action_button_label": "Leave a review",
        "action_button_url_var": "review_url",
        "meta_template_name": "review_request_v1",
    },
    "campaign_marketing": {
        "subject": "Expedition Update from {{ org_name }}",
        "body": "Hi {{ first_name }}, {{ campaign_body }}",
        "action_button_label": None,
        "action_button_url_var": None,
        "meta_template_name": None,
    },
}

_FORBIDDEN_TEMPLATE_PATTERNS = (
    re.compile(r"__[a-zA-Z0-9_]+__"),
    re.compile(r"\{\%"),
    re.compile(r"\b(config|request|session|g|self|cycler|joiner|namespace|lipsum|url_for|get_flashed_messages)\b"),
)

_SANDBOX_ENV = SandboxedEnvironment(autoescape=True)
_SANDBOX_ENV.globals.clear()


class StarterTemplateFallback:
    """Ephemeral starter template when no DB row exists yet."""

    def __init__(self, event_key: str, channel: str, organization_id: Optional[uuid.UUID] = None):
        canonical_key = normalize_event_key(event_key)
        meta = EVENT_CATALOG[canonical_key]
        starter = STARTER_LIBRARY[canonical_key]
        self.id = None
        self.organization_id = organization_id
        self.event_key = canonical_key
        self.channel = channel
        self.locale = "en"
        self.subject = starter["subject"]
        self.body = starter["body"]
        self.action_button_label = starter["action_button_label"] if channel == "email" else None
        self.action_button_url_var = starter["action_button_url_var"] if channel == "email" else None
        self.variable_schema = list(meta["variables"])
        self.version = 1
        self.variant_label = "m1"
        self.is_active = True
        self.meta_template_name = starter["meta_template_name"] if channel == "whatsapp" else None
        self.meta_category = meta["meta_category"] if channel == "whatsapp" else None
        self.meta_status = "approved" if (channel == "whatsapp" and starter["meta_template_name"]) else None
        self.meta_template_id = None
        self.meta_rejection_reason = None
        self.include_policy_footer = True
        self.is_platform_default = True


_CUSTOM_EVENT_KEY_RE = re.compile(r"^[a-z0-9][a-z0-9_]{1,78}[a-z0-9]$")


def normalize_event_key(event_key: str, allow_custom: bool = False) -> str:
    key = (event_key or "").strip().lower()
    key = EVENT_ALIASES.get(key, key)
    if key in EVENT_CATALOG:
        return key
    if allow_custom and _CUSTOM_EVENT_KEY_RE.match(key):
        return key
    raise ValueError(f"Unsupported event_key: {event_key}")


def validate_template_syntax(text: str) -> None:
    """Rejects unsafe Jinja tags/attributes before persistence and verifies sandbox compilation."""
    if not text:
        return
    for pat in _FORBIDDEN_TEMPLATE_PATTERNS:
        if pat.search(text):
            raise TemplateSecurityError("Template contains disallowed Jinja directive or internal identifier.")
    try:
        _SANDBOX_ENV.parse(text)
    except jinja_exceptions.TemplateSyntaxError as exc:
        raise ValueError(f"Invalid template syntax: {exc}") from exc


def _build_safe_context(
    event_key: str,
    raw_context: Optional[Dict[str, Any]],
    extra_schema: Optional[List[str]] = None,
) -> Dict[str, Any]:
    if event_key in EVENT_CATALOG:
        allowed = set(EVENT_CATALOG[event_key]["variables"])
    else:
        allowed = set(ALLOWED_TEMPLATE_VARIABLES)
    if extra_schema:
        allowed.update(k for k in extra_schema if k in ALLOWED_TEMPLATE_VARIABLES)
    allowed &= ALLOWED_TEMPLATE_VARIABLES

    safe: Dict[str, Any] = {}
    src = raw_context or {}
    for key in allowed:
        val = src.get(key, "")
        if val is None:
            safe[key] = ""
        elif isinstance(val, (str, int, float, bool)):
            safe[key] = val
        else:
            safe[key] = str(val)
    return safe


def render_template_object(
    template_obj: Any,
    raw_context: Optional[Dict[str, Any]],
    include_footer: Optional[bool] = None,
) -> Dict[str, Any]:
    """
    Safely renders subject, body, optional email CTA button, and policy/unsubscribe footer
    using Jinja2 SandboxedEnvironment and a strict variable whitelist.
    """
    event_key = normalize_event_key(template_obj.event_key, allow_custom=True)
    safe_ctx = _build_safe_context(
        event_key,
        raw_context,
        getattr(template_obj, "variable_schema", None),
    )

    for field_text in (template_obj.subject or "", template_obj.body or ""):
        validate_template_syntax(field_text)

    try:
        rendered_subject = (
            _SANDBOX_ENV.from_string(template_obj.subject).render(**safe_ctx)
            if template_obj.subject
            else ""
        )
        rendered_body = _SANDBOX_ENV.from_string(template_obj.body or "").render(**safe_ctx)
    except jinja_exceptions.SecurityError as exc:
        raise TemplateSecurityError(f"Blocked unsafe template evaluation: {exc}") from exc

    org_id = getattr(template_obj, "organization_id", None) or (raw_context or {}).get("organization_id")
    use_footer = (
        include_footer
        if include_footer is not None
        else bool(getattr(template_obj, "include_policy_footer", True))
    )

    action_url = None
    action_label = getattr(template_obj, "action_button_label", None)
    url_var = getattr(template_obj, "action_button_url_var", None)
    if action_label and url_var and url_var in safe_ctx and safe_ctx[url_var]:
        action_url = str(safe_ctx[url_var])

    html_parts = [f"<div class='tma-email-body'><p>{rendered_body}</p>"]
    if template_obj.channel == "email" and action_label and action_url:
        escaped_url = html.escape(action_url, quote=True)
        escaped_label = html.escape(action_label)
        html_parts.append(
            f"<p style='margin:16px 0;'><a href='{escaped_url}' "
            "style='display:inline-block;padding:10px 18px;background:#0d6efd;color:#fff;"
            f"text-decoration:none;border-radius:6px;font-weight:600;'>{escaped_label}</a></p>"
        )

    if template_obj.channel == "email" and use_footer:
        links = policy_service.get_policy_footer_links(org_id)
        footer_anchors = " · ".join(
            f"<a href='{html.escape(item['path'], quote=True)}'>{html.escape(item['title'])}</a>"
            for item in links
        )
        unsub_line = ""
        if safe_ctx.get("unsubscribe_url"):
            unsub_href = html.escape(str(safe_ctx["unsubscribe_url"]), quote=True)
            unsub_line = f" | <a href='{unsub_href}'>Unsubscribe</a>"
        html_parts.append(
            f"<hr style='margin-top:24px;border:none;border-top:1px solid #dee2e6;'/>"
            f"<p style='font-size:12px;color:#6c757d;'>Policies: {footer_anchors}{unsub_line}</p>"
        )
    elif use_footer and EVENT_CATALOG.get(event_key, {}).get("category") == "marketing":
        rendered_body = f"{rendered_body} (Reply STOP to opt out)"

    html_parts.append("</div>")

    return {
        "subject": rendered_subject,
        "body": rendered_body,
        "html_body": "\n".join(html_parts),
        "action_label": action_label if action_url else None,
        "action_url": action_url,
    }


def resolve_template(
    org_id: Optional[uuid.UUID],
    event_key: str,
    channel: str,
    locale: str = "en",
    allow_custom: bool = False,
) -> Any:
    """
    Resolution order:
    1. Active tenant override (organization_id == org_id)
    2. Active platform default (organization_id IS NULL)
    3. Built-in STARTER_LIBRARY baseline
    """
    canonical_key = normalize_event_key(event_key, allow_custom=allow_custom)
    ch = (channel or "").strip().lower()
    if ch not in CHANNELS:
        raise ValueError(f"Unsupported channel: {channel}")
    loc = (locale or "en").strip().lower()

    if org_id is not None:
        tenant_tpl = (
            MessageTemplate.query.filter_by(
                organization_id=org_id,
                event_key=canonical_key,
                channel=ch,
                locale=loc,
                is_active=True,
            )
            .order_by(MessageTemplate.version.desc())
            .first()
        )
        if tenant_tpl is not None:
            return tenant_tpl

    platform_tpl = (
        MessageTemplate.query.filter(
            MessageTemplate.organization_id.is_(None),
            MessageTemplate.event_key == canonical_key,
            MessageTemplate.channel == ch,
            MessageTemplate.locale == loc,
            MessageTemplate.is_active.is_(True),
        )
        .order_by(MessageTemplate.version.desc())
        .first()
    )
    if platform_tpl is not None:
        return platform_tpl

    if canonical_key in STARTER_LIBRARY:
        return StarterTemplateFallback(canonical_key, ch, organization_id=org_id)
    return None


def list_catalog_matrix(org_id: Optional[uuid.UUID]) -> List[Dict[str, Any]]:
    """Returns resolved template status per (event_key, channel) including custom templates."""
    rows: List[Dict[str, Any]] = []
    seen: set[Tuple[str, str]] = set()
    for key, meta in EVENT_CATALOG.items():
        for ch in CHANNELS:
            tpl = resolve_template(org_id, key, ch)
            source = "starter"
            if getattr(tpl, "id", None) is not None:
                source = "tenant_override" if tpl.organization_id else "platform_default"
            seen.add((key, ch))
            rows.append(
                {
                    "event_key": key,
                    "event_label": meta["label"],
                    "category": meta["category"],
                    "channel": ch,
                    "template": tpl,
                    "source": source,
                }
            )

    # Include any custom templates added by Platform Admin or this Tenant
    custom_q = MessageTemplate.query.filter(
        MessageTemplate.is_active.is_(True),
        ~MessageTemplate.event_key.in_(list(EVENT_CATALOG.keys())),
    )
    if org_id is None:
        custom_q = custom_q.filter(MessageTemplate.organization_id.is_(None))
    else:
        custom_q = custom_q.filter(
            (MessageTemplate.organization_id == org_id) | MessageTemplate.organization_id.is_(None)
        )
    custom_rows = custom_q.order_by(
        MessageTemplate.event_key.asc(),
        MessageTemplate.channel.asc(),
        MessageTemplate.version.desc(),
    ).all()
    selected_custom: Dict[Tuple[str, str], MessageTemplate] = {}
    for tpl in custom_rows:
        pair = (tpl.event_key, tpl.channel)
        if pair in seen:
            continue
        existing = selected_custom.get(pair)
        if existing is None or (tpl.organization_id is not None and existing.organization_id is None):
            selected_custom[pair] = tpl
    for (event_key, ch), tpl in selected_custom.items():
        seen.add((event_key, ch))
        source = "tenant_override" if tpl.organization_id else "platform_default"
        rows.append(
            {
                "event_key": event_key,
                "event_label": event_key.replace("_", " ").title(),
                "category": tpl.meta_category or "transactional",
                "channel": ch,
                "template": tpl,
                "source": source,
            }
        )
    return rows


def _next_variant_label(
    org_id: Optional[uuid.UUID],
    event_key: str,
    channel: str,
    locale: str = "en",
    *,
    next_version: int = 1,
    explicit_label: Optional[str] = None,
) -> str:
    clean = (explicit_label or "").strip()[:48]
    if clean:
        return clean
    if org_id is None:
        return f"m{next_version}"

    platform_tpl = (
        MessageTemplate.query.filter(
            MessageTemplate.organization_id.is_(None),
            MessageTemplate.event_key == event_key,
            MessageTemplate.channel == channel,
            MessageTemplate.locale == locale,
            MessageTemplate.is_active.is_(True),
        )
        .order_by(MessageTemplate.version.desc())
        .first()
    )
    base_m = platform_tpl.version if platform_tpl is not None else 1

    existing_self = (
        MessageTemplate.query.filter_by(
            organization_id=org_id,
            event_key=event_key,
            channel=channel,
            locale=locale,
        )
        .order_by(MessageTemplate.version.desc())
        .first()
    )
    if existing_self is not None and getattr(existing_self, "variant_label", None):
        return existing_self.variant_label

    other_orgs = (
        MessageTemplate.query.filter(
            MessageTemplate.organization_id.isnot(None),
            MessageTemplate.organization_id != org_id,
            MessageTemplate.event_key == event_key,
            MessageTemplate.channel == channel,
            MessageTemplate.locale == locale,
        )
        .with_entities(MessageTemplate.organization_id)
        .distinct()
        .all()
    )
    branch_idx = len(other_orgs) + 1
    return f"m{base_m}.{branch_idx}"


def save_template(
    *,
    org_id: Optional[uuid.UUID],
    event_key: str,
    channel: str,
    body: str,
    subject: Optional[str] = None,
    locale: str = "en",
    action_button_label: Optional[str] = None,
    action_button_url_var: Optional[str] = None,
    meta_template_name: Optional[str] = None,
    meta_category: Optional[str] = None,
    meta_status: Optional[str] = None,
    include_policy_footer: bool = True,
    allow_custom: bool = False,
    variant_label: Optional[str] = None,
) -> MessageTemplate:
    """Creates/updates a versioned tenant override or platform default after SSTI validation."""
    canonical_key = normalize_event_key(event_key, allow_custom=allow_custom)
    ch = (channel or "").strip().lower()
    if ch not in CHANNELS:
        raise ValueError(f"Unsupported channel: {channel}")

    validate_template_syntax(subject or "")
    validate_template_syntax(body or "")
    if not (body or "").strip():
        raise ValueError("Template body is required.")

    loc = (locale or "en").strip().lower()
    if org_id is None:
        previous = (
            MessageTemplate.query.filter(
                MessageTemplate.organization_id.is_(None),
                MessageTemplate.event_key == canonical_key,
                MessageTemplate.channel == ch,
                MessageTemplate.locale == loc,
            )
            .order_by(MessageTemplate.version.desc())
            .all()
        )
    else:
        previous = (
            MessageTemplate.query.filter_by(
                organization_id=org_id,
                event_key=canonical_key,
                channel=ch,
                locale=loc,
            )
            .order_by(MessageTemplate.version.desc())
            .all()
        )

    next_ver = (previous[0].version + 1) if previous else 1
    for prev in previous:
        if prev.is_active:
            prev.is_active = False

    clean_meta_cat = None
    clean_meta_status = None
    clean_meta_name = (meta_template_name or "").strip() or None
    default_meta_cat = EVENT_CATALOG.get(canonical_key, {}).get("meta_category", "utility")
    if ch == "whatsapp":
        clean_meta_cat = (meta_category or default_meta_cat).strip().lower()
        if clean_meta_cat not in META_CATEGORIES:
            raise ValueError(f"Invalid Meta category: {meta_category}")
        if meta_status in ("pending", "approved", "rejected", "not_submitted"):
            clean_meta_status = meta_status
        else:
            clean_meta_status = "not_submitted"

    clean_url_var = (action_button_url_var or "").strip() or None
    if clean_url_var and clean_url_var not in ALLOWED_TEMPLATE_VARIABLES:
        raise ValueError(f"Disallowed action URL variable: {clean_url_var}")

    resolved_variant = _next_variant_label(
        org_id,
        canonical_key,
        ch,
        loc,
        next_version=next_ver,
        explicit_label=variant_label,
    )
    schema_vars = list(EVENT_CATALOG[canonical_key]["variables"]) if canonical_key in EVENT_CATALOG else sorted(ALLOWED_TEMPLATE_VARIABLES)
    tpl = MessageTemplate(
        organization_id=org_id,
        event_key=canonical_key,
        channel=ch,
        locale=loc,
        subject=(subject or "").strip() or None,
        body=body.strip(),
        action_button_label=(action_button_label or "").strip() or None,
        action_button_url_var=clean_url_var,
        variable_schema=schema_vars,
        version=next_ver,
        variant_label=resolved_variant,
        is_active=True,
        meta_template_name=clean_meta_name,
        meta_category=clean_meta_cat,
        meta_status=clean_meta_status,
        include_policy_footer=bool(include_policy_footer),
    )
    db.session.add(tpl)
    db.session.flush()
    return tpl


def build_sample_context(event_key: str, org: Any = None) -> Dict[str, Any]:
    """Builds realistic sample variable data for previewing and test-sending templates."""
    org_name = getattr(org, "name", None) or "TMA Expeditions"
    return {
        "user_name": "Aarav Sharma",
        "first_name": "Aarav",
        "org_name": org_name,
        "otp_code": "482913",
        "reset_url": "https://demo.example.com/auth/reset/sample-token",
        "trek_name": "Kedarkantha Winter Summit",
        "booking_id": "BK-2026-0042",
        "booking_status": "confirmed",
        "booking_url": "https://demo.example.com/trekker/bookings/sample",
        "payment_url": "https://demo.example.com/trekker/pay/sample",
        "amount": "12,500.00",
        "invoice_number": "INV-2026-0009",
        "invoice_url": "https://demo.example.com/trekker/invoice/sample",
        "refund_amount": "5,000.00",
        "reason_note": "Weather advisory rescheduling.",
        "ticket_subject": "Gear rental sizing query",
        "ticket_reply": "Medium crampons and gaiters are reserved for your batch.",
        "ticket_url": "https://demo.example.com/trekker/tickets/sample",
        "departure_date": "15 Jan 2027",
        "review_url": "https://demo.example.com/treks/sample/review",
        "unsubscribe_url": "https://demo.example.com/unsubscribe/sample",
        "campaign_body": "Early-bird winter batches are now open!",
        "organization_id": getattr(org, "id", None),
    }


def _meta_graph_submit_template(
    waba_id: str,
    access_token: str,
    template_name: str,
    category: str,
    body_text: str,
    language: str = "en_US",
) -> Tuple[str, str]:
    """HTTP seam for Meta Cloud API template submission."""
    import requests

    url = f"https://graph.facebook.com/v19.0/{waba_id}/message_templates"
    payload = {
        "name": template_name,
        "category": category.upper(),
        "language": language,
        "components": [{"type": "BODY", "text": body_text}],
    }
    resp = requests.post(
        url,
        headers={"Authorization": f"Bearer {access_token}", "Content-Type": "application/json"},
        json=payload,
        timeout=15,
    )
    if resp.status_code >= 400:
        raise ValueError(f"Meta template submission failed ({resp.status_code}): {resp.text[:200]}")
    data = resp.json()
    return str(data.get("id") or ""), str(data.get("status") or "PENDING").lower()


def _meta_graph_fetch_template_status(
    waba_id: str,
    access_token: str,
    template_name: str,
) -> Tuple[str, Optional[str]]:
    """HTTP seam for Meta Cloud API template status polling."""
    import requests

    url = f"https://graph.facebook.com/v19.0/{waba_id}/message_templates"
    resp = requests.get(
        url,
        headers={"Authorization": f"Bearer {access_token}"},
        params={"name": template_name},
        timeout=15,
    )
    if resp.status_code >= 400:
        raise ValueError(f"Meta status sync failed ({resp.status_code}): {resp.text[:200]}")
    items = resp.json().get("data") or []
    if not items:
        return "pending", None
    top = items[0]
    raw_status = str(top.get("status") or "PENDING").lower()
    if raw_status not in ("pending", "approved", "rejected"):
        raw_status = "pending"
    return raw_status, top.get("rejected_reason")


def _resolve_waba_credentials(org_id: Optional[uuid.UUID]) -> Tuple[str, str]:
    """Resolves verified WABA ID and access token for a tenant or platform fallback."""
    resolved = None
    if org_id is not None:
        resolved = sender_identity_service.resolve_verified_sender(
            org_id, "whatsapp", "campaign"
        ) or sender_identity_service.resolve_verified_sender(org_id, "whatsapp", "transactional")
    if resolved is None:
        resolved = sender_identity_service.resolve_verified_sender(
            None, "whatsapp", "campaign"
        ) or sender_identity_service.resolve_verified_sender(None, "whatsapp", "transactional")

    if resolved is not None:
        identity, creds = resolved
        waba_id = (
            creds.get("waba_id")
            or creds.get("whatsapp_waba_id")
            or creds.get("whatsapp_phone_number_id")
            or identity.value
            or ""
        ).strip()
        token = (creds.get("access_token") or creds.get("whatsapp_access_token") or "").strip()
        if waba_id and token:
            return waba_id, token

    env_waba = (os.environ.get("WHATSAPP_WABA_ID") or os.environ.get("WHATSAPP_PHONE_NUMBER_ID") or "").strip()
    env_token = (os.environ.get("WHATSAPP_ACCESS_TOKEN") or "").strip()
    if env_waba and env_token:
        return env_waba, env_token

    if resolved is None:
        raise ValueError("No verified WhatsApp sender identity or Meta WABA credentials configured.")
    raise ValueError("WhatsApp credentials (waba_id and access_token) are incomplete.")


def submit_whatsapp_template_to_meta(
    template: MessageTemplate,
    org_id: Optional[uuid.UUID] = None,
) -> MessageTemplate:
    """Submits a WhatsApp MessageTemplate through verified WABA credentials (Platform Admin governed)."""
    if template.channel != "whatsapp":
        raise ValueError("Only WhatsApp templates can be submitted to Meta.")
    if not template.meta_template_name:
        raise ValueError("meta_template_name is required before submitting to Meta.")

    target_org = org_id if org_id is not None else template.organization_id
    waba_id, token = _resolve_waba_credentials(target_org)

    meta_id, meta_status = _meta_graph_submit_template(
        waba_id=waba_id,
        access_token=token,
        template_name=template.meta_template_name,
        category=template.meta_category or "utility",
        body_text=template.body,
    )
    template.meta_template_id = meta_id or template.meta_template_id
    template.meta_status = meta_status if meta_status in ("pending", "approved", "rejected") else "pending"
    template.updated_at = datetime.now(timezone.utc)
    db.session.flush()
    return template


def sync_whatsapp_template_status(
    template: MessageTemplate,
    org_id: Optional[uuid.UUID] = None,
) -> MessageTemplate:
    """Syncs WhatsApp template approval status from Meta Cloud API."""
    if template.channel != "whatsapp" or not template.meta_template_name:
        raise ValueError("Template must be a named WhatsApp template.")

    target_org = org_id if org_id is not None else template.organization_id
    waba_id, token = _resolve_waba_credentials(target_org)

    status, reason = _meta_graph_fetch_template_status(
        waba_id=waba_id,
        access_token=token,
        template_name=template.meta_template_name,
    )
    template.meta_status = status
    template.meta_rejection_reason = reason
    template.updated_at = datetime.now(timezone.utc)
    db.session.flush()
    return template


def submit_template_change_request(
    *,
    org_id: uuid.UUID,
    requested_by_user_id: Optional[int],
    event_key: str,
    channel: str,
    subject: Optional[str],
    body: str,
    action_button_label: Optional[str] = None,
    action_button_url_var: Optional[str] = None,
    meta_template_name: Optional[str] = None,
    meta_category: Optional[str] = None,
    include_policy_footer: bool = True,
    allow_custom: bool = False,
    variant_label: Optional[str] = None,
) -> MessageTemplateRequest:
    """Validates and queues a tenant's message template request for Platform Admin review & Meta submission."""
    canonical_key = normalize_event_key(event_key, allow_custom=allow_custom)
    ch = (channel or "").strip().lower()
    if ch not in CHANNELS:
        raise ValueError(f"Unsupported channel: {channel}")
    if not body or not body.strip():
        raise ValueError("Template body cannot be empty.")

    validate_template_syntax(subject or "")
    validate_template_syntax(body)

    clean_url_var = (action_button_url_var or "").strip() or None
    if clean_url_var and clean_url_var not in ALLOWED_TEMPLATE_VARIABLES:
        raise ValueError(f"Disallowed action URL variable: {clean_url_var}")

    clean_meta_cat = (meta_category or "").strip().lower() or None
    if clean_meta_cat and clean_meta_cat not in META_CATEGORIES:
        raise ValueError(f"Unsupported meta_category: {meta_category}")

    computed_variant = _next_variant_label(
        org_id, canonical_key, ch, "en", explicit_label=variant_label
    )
    req = MessageTemplateRequest(
        organization_id=org_id,
        requested_by_user_id=requested_by_user_id,
        event_key=canonical_key,
        channel=ch,
        locale="en",
        subject=(subject or "").strip() or None,
        body=body.strip(),
        action_button_label=(action_button_label or "").strip() or None,
        action_button_url_var=clean_url_var,
        meta_template_name=(meta_template_name or "").strip() or None,
        meta_category=clean_meta_cat if ch == "whatsapp" else None,
        include_policy_footer=bool(include_policy_footer),
        is_custom_event=canonical_key not in EVENT_CATALOG,
        variant_label=computed_variant,
        requested_by_role="tenant_admin",
        status="pending",
    )
    db.session.add(req)
    db.session.flush()
    return req


def propose_template_change_for_tenant(
    *,
    org_id: uuid.UUID,
    admin_id: Optional[uuid.UUID],
    event_key: str,
    channel: str,
    subject: Optional[str],
    body: str,
    action_button_label: Optional[str] = None,
    action_button_url_var: Optional[str] = None,
    meta_template_name: Optional[str] = None,
    meta_category: Optional[str] = None,
    include_policy_footer: bool = True,
    allow_custom: bool = True,
    variant_label: Optional[str] = None,
    reviewer_notes: Optional[str] = None,
) -> MessageTemplateRequest:
    """
    Platform Admin proposes a tenant-specific variant (e.g. m1.1 / m1.2) or revised wording.
    Remains in `awaiting_tenant_approval` and CANNOT activate for the tenant until Tenant Admin approves it.
    """
    canonical_key = normalize_event_key(event_key, allow_custom=allow_custom)
    ch = (channel or "").strip().lower()
    if ch not in CHANNELS:
        raise ValueError(f"Unsupported channel: {channel}")
    if not body or not body.strip():
        raise ValueError("Template body cannot be empty.")

    validate_template_syntax(subject or "")
    validate_template_syntax(body)

    clean_url_var = (action_button_url_var or "").strip() or None
    if clean_url_var and clean_url_var not in ALLOWED_TEMPLATE_VARIABLES:
        raise ValueError(f"Disallowed action URL variable: {clean_url_var}")

    clean_meta_cat = (meta_category or "").strip().lower() or None
    if clean_meta_cat and clean_meta_cat not in META_CATEGORIES:
        raise ValueError(f"Unsupported meta_category: {meta_category}")

    computed_variant = _next_variant_label(
        org_id, canonical_key, ch, "en", explicit_label=variant_label
    )
    req = MessageTemplateRequest(
        organization_id=org_id,
        requested_by_user_id=None,
        event_key=canonical_key,
        channel=ch,
        locale="en",
        subject=(subject or "").strip() or None,
        body=body.strip(),
        action_button_label=(action_button_label or "").strip() or None,
        action_button_url_var=clean_url_var,
        meta_template_name=(meta_template_name or "").strip() or None,
        meta_category=clean_meta_cat if ch == "whatsapp" else None,
        include_policy_footer=bool(include_policy_footer),
        is_custom_event=canonical_key not in EVENT_CATALOG,
        variant_label=computed_variant,
        requested_by_role="platform_admin",
        status="awaiting_tenant_approval",
        reviewer_notes=(reviewer_notes or "").strip() or "Proposed by Platform Admin; awaiting tenant approval.",
        reviewed_by_platform_admin_id=admin_id,
    )
    db.session.add(req)
    db.session.flush()
    return req


def approve_template_change_request(
    req: MessageTemplateRequest,
    *,
    admin_id: Optional[uuid.UUID] = None,
    submit_to_meta: bool = False,
    reviewer_notes: Optional[str] = None,
    require_tenant_approval: bool = False,
    override_body: Optional[str] = None,
    override_subject: Optional[str] = None,
    override_variant_label: Optional[str] = None,
) -> MessageTemplate:
    """
    Platform Admin reviews a tenant template request.
    If awaiting_tenant_approval (or Platform Admin modified/flagged for tenant sign-off),
    cannot activate directly — tenant approval is required first.
    """
    if req.status == "awaiting_tenant_approval":
        raise ValueError(
            "This template change is awaiting Tenant Admin approval and cannot be activated by Platform Admin alone."
        )

    final_body = (override_body if override_body is not None and override_body.strip() else req.body).strip()
    final_subject = (override_subject.strip() or None) if override_subject is not None else req.subject
    final_variant = (override_variant_label or "").strip()[:48] or req.variant_label
    body_changed = bool(override_body is not None and override_body.strip() and override_body.strip() != req.body.strip())

    if require_tenant_approval or body_changed:
        validate_template_syntax(final_subject or "")
        validate_template_syntax(final_body)
        req.subject = final_subject
        req.body = final_body
        if final_variant:
            req.variant_label = final_variant
        req.status = "awaiting_tenant_approval"
        req.reviewed_by_platform_admin_id = admin_id
        req.reviewer_notes = (
            (reviewer_notes or "").strip()
            or "Updated by Platform Admin; awaiting Tenant Admin approval before activation."
        )
        req.updated_at = datetime.now(timezone.utc)
        db.session.flush()
        return None  # type: ignore[return-value]

    tpl = save_template(
        org_id=req.organization_id,
        event_key=req.event_key,
        channel=req.channel,
        locale=req.locale,
        subject=final_subject,
        body=final_body,
        action_button_label=req.action_button_label,
        action_button_url_var=req.action_button_url_var,
        meta_template_name=req.meta_template_name,
        meta_category=req.meta_category,
        include_policy_footer=req.include_policy_footer,
        allow_custom=True,
        variant_label=final_variant,
    )
    if submit_to_meta and tpl.channel == "whatsapp" and tpl.meta_template_name:
        submit_whatsapp_template_to_meta(tpl, req.organization_id)

    req.status = "approved"
    req.approved_template_id = tpl.id
    req.reviewed_by_platform_admin_id = admin_id
    req.reviewer_notes = (reviewer_notes or "").strip() or None
    req.updated_at = datetime.now(timezone.utc)
    db.session.flush()
    return tpl


def tenant_approve_template_request(
    req: MessageTemplateRequest,
    org_id: uuid.UUID,
    *,
    tenant_user_id: int,
) -> MessageTemplate:
    """Tenant Admin approves and activates a platform-proposed (or modified) message variant."""
    if req.organization_id != org_id:
        raise ValueError("Template request does not belong to this organization.")
    if req.status != "awaiting_tenant_approval":
        raise ValueError(f"Only requests awaiting tenant approval can be approved here (status: {req.status}).")

    tpl = save_template(
        org_id=org_id,
        event_key=req.event_key,
        channel=req.channel,
        locale=req.locale,
        subject=req.subject,
        body=req.body,
        action_button_label=req.action_button_label,
        action_button_url_var=req.action_button_url_var,
        meta_template_name=req.meta_template_name,
        meta_category=req.meta_category,
        include_policy_footer=req.include_policy_footer,
        allow_custom=True,
        variant_label=req.variant_label,
    )
    req.status = "approved"
    req.approved_template_id = tpl.id
    req.tenant_approved_by_user_id = tenant_user_id
    req.tenant_approved_at = datetime.now(timezone.utc)
    req.updated_at = datetime.now(timezone.utc)
    db.session.flush()
    return tpl


def tenant_reject_template_request(
    req: MessageTemplateRequest,
    org_id: uuid.UUID,
    *,
    tenant_user_id: int,
    notes: Optional[str] = None,
) -> MessageTemplateRequest:
    if req.organization_id != org_id:
        raise ValueError("Template request does not belong to this organization.")
    if req.status != "awaiting_tenant_approval":
        raise ValueError("Only requests awaiting tenant approval can be declined here.")
    req.status = "rejected"
    req.tenant_approved_by_user_id = tenant_user_id
    req.reviewer_notes = (notes or "").strip() or "Declined by Tenant Admin."
    req.updated_at = datetime.now(timezone.utc)
    db.session.flush()
    return req


def revert_template_to_platform_default(
    org_id: uuid.UUID,
    event_key: str,
    channel: str,
    locale: str = "en",
) -> int:
    """Deactivates active tenant overrides for (event_key, channel) without deleting historical versions."""
    canonical_key = normalize_event_key(event_key, allow_custom=True)
    rows = MessageTemplate.query.filter_by(
        organization_id=org_id,
        event_key=canonical_key,
        channel=channel.strip().lower(),
        locale=locale.strip().lower(),
        is_active=True,
    ).all()
    for row in rows:
        row.is_active = False
    db.session.flush()
    return len(rows)


def list_tenant_template_branches() -> List[MessageTemplate]:
    """Lists all active tenant-specific template branches (m1.1, m1.2, etc.) across tenants."""
    return (
        MessageTemplate.query.filter(
            MessageTemplate.organization_id.isnot(None),
            MessageTemplate.is_active.is_(True),
        )
        .order_by(MessageTemplate.event_key.asc(), MessageTemplate.channel.asc(), MessageTemplate.created_at.asc())
        .all()
    )


def reject_template_change_request(
    req: MessageTemplateRequest,
    *,
    admin_id: Optional[uuid.UUID] = None,
    reviewer_notes: Optional[str] = None,
) -> MessageTemplateRequest:
    """Platform Admin rejects a tenant template change request."""
    req.status = "rejected"
    req.reviewed_by_platform_admin_id = admin_id
    req.reviewer_notes = (reviewer_notes or "").strip() or None
    req.updated_at = datetime.now(timezone.utc)
    db.session.flush()
    return req


def list_approved_whatsapp_templates(org_id: Optional[uuid.UUID]) -> List[MessageTemplate]:
    """Returns active Meta-approved WhatsApp templates visible to the tenant."""
    if org_id is None:
        return (
            MessageTemplate.query.filter(
                MessageTemplate.organization_id.is_(None),
                MessageTemplate.channel == "whatsapp",
                MessageTemplate.is_active.is_(True),
                MessageTemplate.meta_status == "approved",
            )
            .order_by(MessageTemplate.event_key.asc())
            .all()
        )
    return (
        MessageTemplate.query.filter(
            (MessageTemplate.organization_id == org_id) | MessageTemplate.organization_id.is_(None),
            MessageTemplate.channel == "whatsapp",
            MessageTemplate.is_active.is_(True),
            MessageTemplate.meta_status == "approved",
        )
        .order_by(MessageTemplate.organization_id.desc(), MessageTemplate.event_key.asc())
        .all()
    )


def ensure_approved_whatsapp_template(org_id: uuid.UUID, template_name: str) -> None:
    """
    Validates that a named WhatsApp campaign template is approved when matching
    MessageTemplate governance rows exist for the org/platform.
    """
    name = (template_name or "").strip()
    if not name:
        raise TemplateApprovalError("A Meta template name is required for WhatsApp campaigns.")

    matching = (
        MessageTemplate.query.filter(
            (MessageTemplate.organization_id == org_id) | MessageTemplate.organization_id.is_(None),
            MessageTemplate.channel == "whatsapp",
            MessageTemplate.meta_template_name == name,
            MessageTemplate.is_active.is_(True),
        )
        .order_by(MessageTemplate.organization_id.desc())
        .all()
    )
    if matching:
        if not any(m.meta_status == "approved" for m in matching):
            raise TemplateApprovalError(
                f"WhatsApp template '{name}' is not Meta-approved (status: {matching[0].meta_status})."
            )
        return

    # If this tenant has enrolled its own WhatsApp template governance library, enforce selection from approved templates
    tenant_governed = (
        MessageTemplate.query.filter_by(
            organization_id=org_id,
            channel="whatsapp",
            is_active=True,
        ).count()
        > 0
    )
    if tenant_governed:
        raise TemplateApprovalError(
            f"WhatsApp template '{name}' is not in the Meta-approved template library."
        )


def ensure_platform_default_templates() -> int:
    """Idempotently seeds starter templates for every canonical event and channel."""
    created = 0
    for event_key, starter in STARTER_LIBRARY.items():
        for channel in CHANNELS:
            existing = MessageTemplate.query.filter(
                MessageTemplate.organization_id.is_(None),
                MessageTemplate.event_key == event_key,
                MessageTemplate.channel == channel,
                MessageTemplate.locale == "en",
            ).first()
            if existing is None:
                save_template(
                    org_id=None,
                    event_key=event_key,
                    channel=channel,
                    subject=starter["subject"] if channel == "email" else None,
                    body=starter["body"],
                    action_button_label=starter["action_button_label"] if channel == "email" else None,
                    action_button_url_var=starter["action_button_url_var"] if channel == "email" else None,
                    meta_template_name=starter["meta_template_name"] if channel == "whatsapp" else None,
                    meta_category=EVENT_CATALOG[event_key]["meta_category"] if channel == "whatsapp" else None,
                    meta_status="approved" if (channel == "whatsapp" and starter["meta_template_name"]) else None,
                    include_policy_footer=True,
                )
                created += 1
    if created:
        db.session.commit()
    return created
