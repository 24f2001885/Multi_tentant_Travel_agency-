"""
Platform <-> Agency Commercial Contracts, Billing Alignment & Direct Discussion Service (Milestone P27).
Note: Must remain free of `tenant_bypass` imports; callers enter under explicit platform bypass
or active tenant_context(org_id).
"""

from datetime import date, datetime, timezone
from decimal import Decimal
import io
import os
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse
import uuid
import zipfile

from defusedxml import DefusedXmlException
import defusedxml.ElementTree as DefusedET
from flask import render_template
from jinja2.sandbox import SandboxedEnvironment

from app.extensions import db
from app.models.agency_platform import (
    BILLING_CYCLES,
    THREAD_CATEGORIES,
    THREAD_PRIORITIES,
    THREAD_STATUSES,
    AgencyContract,
    AgencyDiscussionMessage,
    AgencyDiscussionThread,
)
from app.models.billing import BILLING_MODES, PlatformTenantInvoice
from app.models.organization import Organization
from app.services import billing_service, platform_config_service


BILLING_CYCLE_LABELS: Dict[str, str] = {
    "monthly": "Monthly",
    "quarterly": "Quarterly",
    "annual": "Annual",
    "custom": "Custom Term",
}

THREAD_CATEGORY_LABELS: Dict[str, str] = {
    "billing_dispute": "Billing & Invoice Query",
    "contract_amendment": "Contract & Commercial Terms",
    "technical_issue": "Technical / Platform Issue",
    "compliance_kyc": "Compliance, KYC & Domains",
    "feature_request": "Feature / Add-on Request",
    "general": "General Partnership Discussion",
}

THREAD_CATEGORY_SLA_META: Dict[str, Dict[str, str]] = {
    "technical_issue": {
        "lane": "immediate",
        "sla_badge": "IMMEDIATE • Server / Tech",
        "sla_note": "Critical technical/server issue — handle immediately",
        "badge_class": "danger",
    },
    "billing_dispute": {
        "lane": "business",
        "sla_badge": "FINANCE • Billing",
        "sla_note": "Billing & payout query — same-day resolution",
        "badge_class": "warning",
    },
    "contract_amendment": {
        "lane": "business",
        "sla_badge": "CONTRACT • Business",
        "sla_note": "Commercial/contract discussion — standard reply (30–60 min OK)",
        "badge_class": "info",
    },
    "compliance_kyc": {
        "lane": "business",
        "sla_badge": "COMPLIANCE • KYC",
        "sla_note": "Compliance & domain verification — same-day review",
        "badge_class": "secondary",
    },
    "feature_request": {
        "lane": "planned",
        "sla_badge": "ROADMAP • Feature",
        "sla_note": "Feature / add-on request — planned triage",
        "badge_class": "secondary",
    },
    "general": {
        "lane": "business",
        "sla_badge": "BUSINESS • General",
        "sla_note": "General partnership discussion — standard reply (30–60 min OK)",
        "badge_class": "primary",
    },
}

THREAD_STATUS_LABELS: Dict[str, str] = {
    "open": "Open",
    "awaiting_agency": "Awaiting Agency Reply",
    "awaiting_platform": "Awaiting Platform Reply",
    "resolved": "Resolved",
    "closed": "Closed",
}

CONTRACT_TEMPLATE_VARIABLES = (
    "agency_name",
    "agency_legal_name",
    "agency_address",
    "agency_gstin",
    "owner_email",
    "contact_phone",
    "primary_domain",
    "contract_number",
    "title",
    "subscription_tier",
    "billing_mode",
    "billing_cycle",
    "monthly_rent",
    "feature_addon_fee",
    "setup_fee",
    "monthly_quota_units",
    "platform_commission_pct",
    "payment_due_day",
    "sla_uptime_pct",
    "notice_period_days",
    "start_date",
    "end_date",
    "authorized_signatory_name",
    "agency_signatory_title",
    "signing_link_url",
)

DEFAULT_MASTER_CONTRACT_CLAUSES = """1. PARTIES & AGENCY DETAILS
This Agreement ({{ contract_number }}) is executed between TMA Multi-Tenant SaaS Platform ("Platform Operator") and {{ agency_legal_name }} (brand: {{ agency_name }}), located at {{ agency_address }}, GSTIN {{ agency_gstin }}, reachable at {{ owner_email }} / {{ contact_phone }} (Domain: {{ primary_domain }}).

2. SAAS LICENSE & DATA ISOLATION
Platform Operator grants {{ agency_name }} a dedicated tenant workspace under the {{ subscription_tier }} tier ({{ billing_mode }} / {{ billing_cycle }}), with strict PostgreSQL & host-level tenant data isolation across treks, bookings, staff RBAC, templates, and customer records.

3. COMMERCIAL FEES, QUOTA & COMMISSION
{{ agency_name }} agrees to a base platform fee of INR {{ monthly_rent }}/month, feature add-on fee of INR {{ feature_addon_fee }}/month, onboarding fee of INR {{ setup_fee }}, an included monthly messaging allowance of {{ monthly_quota_units }} units, and a {{ platform_commission_pct }}% platform commission per settled booking. Invoices are due on day {{ payment_due_day }} of each billing cycle.

4. SLA, TERM & TERMINATION
Effective {{ start_date }} until {{ end_date }}, Platform Operator targets {{ sla_uptime_pct }}% service availability. Either party may terminate with {{ notice_period_days }} days written notice.

5. EXECUTION & SIGNED PDF RECORD
Authorized Representative: {{ authorized_signatory_name }} ({{ agency_signatory_title }}). Electronic acceptance and/or countersigned PDF execution via the designated signing link constitutes binding agreement."""

_CONTRACT_SANDBOX = SandboxedEnvironment(autoescape=False)
_CONTRACT_SANDBOX.globals.clear()


def _normalize_signing_url(raw_url: Optional[str]) -> Optional[str]:
    clean = (raw_url or "").strip()
    if not clean:
        return None
    parsed = urlparse(clean)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        raise ValueError("Signing link URL must start with https:// or http:// and include a valid host.")
    return clean[:500]


def get_master_contract_clauses_template() -> str:
    val = platform_config_service.get_setting_str("master_contract_clauses_template", "").strip()
    return val or DEFAULT_MASTER_CONTRACT_CLAUSES


def save_master_contract_clauses_template(template_text: str) -> str:
    clean = (template_text or "").strip()
    if not clean:
        raise ValueError("Master contract clauses template cannot be empty.")
    _CONTRACT_SANDBOX.parse(clean)
    platform_config_service.set_platform_setting(
        "master_contract_clauses_template",
        clean,
        value_type="text",
        description="Default pre-written agency contract clauses template with dynamic agency variables.",
    )
    return clean


def reset_master_contract_clauses_template() -> str:
    """Restores the Master Base Clauses Template back to the built-in standard agreement clauses."""
    return save_master_contract_clauses_template(DEFAULT_MASTER_CONTRACT_CLAUSES)

STAFF_ALLOWED_CATEGORIES = ("technical_issue", "general", "feature_request", "compliance_kyc")
STAFF_CATEGORY_LABELS: Dict[str, str] = {
    "technical_issue": "Operational / Technical Issue",
    "general": "General Question / Quick Help",
    "feature_request": "Workflow / Feature Question",
    "compliance_kyc": "Domain / Compliance / KYC Help",
}


def _next_contract_number() -> str:
    year = datetime.now(timezone.utc).year
    count = AgencyContract.query.count() + 1
    while True:
        token = uuid.uuid4().hex[:4].upper()
        candidate = f"CTR-{year}-{count:04d}-{token}"
        if AgencyContract.query.filter_by(contract_number=candidate).first() is None:
            return candidate
        count += 1


def _next_thread_number() -> str:
    year = datetime.now(timezone.utc).year
    count = AgencyDiscussionThread.query.count() + 1
    while True:
        token = uuid.uuid4().hex[:4].upper()
        candidate = f"THR-{year}-{count:04d}-{token}"
        if AgencyDiscussionThread.query.filter_by(thread_number=candidate).first() is None:
            return candidate
        count += 1


def list_contracts(org_id: uuid.UUID) -> List[AgencyContract]:
    return (
        AgencyContract.query.filter_by(organization_id=org_id)
        .order_by(AgencyContract.created_at.desc())
        .all()
    )


def list_platform_contracts(
    *,
    org_id: Optional[uuid.UUID] = None,
    status: Optional[str] = None,
) -> List[AgencyContract]:
    q = AgencyContract.query
    if org_id is not None:
        q = q.filter_by(organization_id=org_id)
    if status and status.strip().lower() in (
        "draft",
        "pending_acceptance",
        "active",
        "superseded",
        "terminated",
        "expired",
    ):
        q = q.filter_by(status=status.strip().lower())
    return q.order_by(AgencyContract.created_at.desc()).all()


def list_platform_threads(
    *,
    org_id: Optional[uuid.UUID] = None,
    status: Optional[str] = None,
) -> List[AgencyDiscussionThread]:
    q = AgencyDiscussionThread.query
    if org_id is not None:
        q = q.filter_by(organization_id=org_id)
    if status and status in THREAD_STATUSES:
        q = q.filter_by(status=status)
    return q.order_by(AgencyDiscussionThread.last_message_at.desc()).all()


def get_active_contract(org_id: uuid.UUID) -> Optional[AgencyContract]:
    return (
        AgencyContract.query.filter_by(organization_id=org_id, status="active")
        .order_by(AgencyContract.created_at.desc())
        .first()
    )


def get_pending_contracts(org_id: uuid.UUID) -> List[AgencyContract]:
    return (
        AgencyContract.query.filter_by(organization_id=org_id, status="pending_acceptance")
        .order_by(AgencyContract.created_at.desc())
        .all()
    )


def sync_contract_to_billing(contract: AgencyContract):
    """Aligns TenantBillingAccount, Organization tier, and commission overrides with the signed contract."""
    from app.services import platform_config_service

    org = db.session.get(Organization, contract.organization_id)
    if org is not None:
        org.subscription_tier = contract.subscription_tier
    acct = billing_service.update_tenant_billing_settings(
        contract.organization_id,
        billing_mode=contract.billing_mode,
        monthly_rent=contract.monthly_rent,
        feature_usage_charge=contract.feature_addon_fee,
        monthly_quota_units=contract.monthly_quota_units,
        payment_due_day=contract.payment_due_day,
    )
    if contract.platform_commission_pct is not None:
        pct_str = f"{Decimal(str(contract.platform_commission_pct)).quantize(Decimal('0.01'))}"
        platform_config_service.set_tenant_setting_override(
            contract.organization_id, "razorpay_commission_percent", pct_str
        )
        platform_config_service.set_tenant_setting_override(
            contract.organization_id, "monitoring_commission_rate_pct", pct_str
        )
    db.session.flush()
    return acct


def _supersede_prior_active_contracts(org_id: uuid.UUID, exclude_id: Optional[uuid.UUID] = None) -> int:
    q = AgencyContract.query.filter_by(organization_id=org_id, status="active")
    if exclude_id is not None:
        q = q.filter(AgencyContract.id != exclude_id)
    rows = q.all()
    for row in rows:
        row.status = "superseded"
    db.session.flush()
    return len(rows)


def create_contract(
    org_id: uuid.UUID,
    *,
    title: str,
    subscription_tier: str = "enterprise",
    billing_mode: str = "plan",
    billing_cycle: str = "monthly",
    monthly_rent: Optional[Decimal] = None,
    feature_addon_fee: Decimal = Decimal("0.00"),
    setup_fee: Decimal = Decimal("0.00"),
    monthly_quota_units: Optional[int] = None,
    platform_commission_pct: Decimal = Decimal("2.50"),
    payment_due_day: int = 5,
    autopay_required: bool = False,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    auto_renew: bool = True,
    notice_period_days: int = 30,
    sla_uptime_pct: Decimal = Decimal("99.90"),
    commercial_terms: Optional[str] = None,
    base_contract_id: Optional[uuid.UUID] = None,
    agency_legal_name: Optional[str] = None,
    agency_address: Optional[str] = None,
    agency_signatory_title: Optional[str] = None,
    signing_link_url: Optional[str] = None,
    initial_status: str = "draft",
    admin_id: Optional[uuid.UUID] = None,
) -> AgencyContract:
    clean_title = (title or "").strip()
    if not clean_title:
        raise ValueError("Contract title is required.")
    tier = (subscription_tier or "enterprise").strip().lower()
    mode = (billing_mode or "plan").strip().lower()
    if mode not in BILLING_MODES:
        raise ValueError(f"Invalid billing mode: {billing_mode}")
    cycle = (billing_cycle or "monthly").strip().lower()
    if cycle not in BILLING_CYCLES:
        raise ValueError(f"Invalid billing cycle: {billing_cycle}")

    status = (initial_status or "draft").strip().lower()
    if status not in ("draft", "pending_acceptance", "active"):
        raise ValueError(f"Unsupported initial contract status: {initial_status}")

    rent = (
        Decimal(str(monthly_rent)).quantize(Decimal("0.01"))
        if monthly_rent is not None
        else platform_config_service.get_tier_monthly_rent(tier)
    )
    addon = Decimal(str(feature_addon_fee or "0.00")).quantize(Decimal("0.01"))
    setup = Decimal(str(setup_fee or "0.00")).quantize(Decimal("0.01"))
    commission = Decimal(str(platform_commission_pct or "0.00")).quantize(Decimal("0.01"))
    sla = Decimal(str(sla_uptime_pct or "99.90")).quantize(Decimal("0.01"))

    if rent < Decimal("0") or addon < Decimal("0") or setup < Decimal("0"):
        raise ValueError("Contract fees and rent cannot be negative.")
    if commission < Decimal("0") or commission > Decimal("100"):
        raise ValueError("Platform commission % must be between 0 and 100.")
    if sla < Decimal("0") or sla > Decimal("100"):
        raise ValueError("SLA uptime % must be between 0 and 100.")

    quota = (
        max(0, int(monthly_quota_units))
        if monthly_quota_units is not None
        else platform_config_service.get_tier_default_quota(tier)
    )
    due_day = min(28, max(1, int(payment_due_day or 5)))
    notice_days = max(0, int(notice_period_days or 0))
    eff_start = start_date or date.today()
    if end_date is not None and end_date < eff_start:
        raise ValueError("Contract end date cannot be earlier than start date.")

    normalized_sign_url = _normalize_signing_url(signing_link_url)
    base_clauses: Optional[str] = None
    if base_contract_id is not None:
        base_contract = db.session.get(AgencyContract, base_contract_id)
        if base_contract is None:
            raise ValueError("Selected base contract was not found.")
        base_clauses = (base_contract.commercial_terms or "").strip() or None
    clauses_source = (
        (commercial_terms or "").strip()
        or base_clauses
        or get_master_contract_clauses_template()
    )
    _CONTRACT_SANDBOX.parse(clauses_source)

    now = datetime.now(timezone.utc)
    contract = AgencyContract(
        organization_id=org_id,
        contract_number=_next_contract_number(),
        title=clean_title[:160],
        status=status,
        subscription_tier=tier,
        billing_mode=mode,
        billing_cycle=cycle,
        currency="INR",
        monthly_rent=rent,
        feature_addon_fee=addon,
        setup_fee=setup,
        monthly_quota_units=quota,
        platform_commission_pct=commission,
        payment_due_day=due_day,
        autopay_required=bool(autopay_required),
        start_date=eff_start,
        end_date=end_date,
        auto_renew=bool(auto_renew),
        notice_period_days=notice_days,
        sla_uptime_pct=sla,
        commercial_terms=clauses_source,
        agency_legal_name=(agency_legal_name or "").strip()[:180] or None,
        agency_address=(agency_address or "").strip()[:300] or None,
        agency_signatory_title=(agency_signatory_title or "").strip()[:120] or None,
        signing_link_url=normalized_sign_url,
        created_by_platform_admin_id=admin_id,
        sent_for_acceptance_at=now if status == "pending_acceptance" else None,
        accepted_at=now if status == "active" else None,
    )
    db.session.add(contract)
    db.session.flush()

    if status == "active":
        _supersede_prior_active_contracts(org_id, exclude_id=contract.id)
        sync_contract_to_billing(contract)

    return contract


def send_contract_for_acceptance(contract_id: uuid.UUID, org_id: uuid.UUID) -> AgencyContract:
    contract = AgencyContract.query.filter_by(id=contract_id, organization_id=org_id).first()
    if contract is None:
        raise ValueError("Contract not found for this agency.")
    if contract.status != "draft":
        raise ValueError(f"Only draft contracts can be sent for acceptance (current: {contract.status}).")
    contract.status = "pending_acceptance"
    contract.sent_for_acceptance_at = datetime.now(timezone.utc)
    contract.pdf_path = None
    db.session.flush()
    return contract


def activate_contract(
    contract_id: uuid.UUID,
    org_id: uuid.UUID,
    *,
    accepted_by_user_id: Optional[int] = None,
    accepted_by_name: Optional[str] = None,
    sync_billing: bool = True,
) -> AgencyContract:
    contract = AgencyContract.query.filter_by(id=contract_id, organization_id=org_id).first()
    if contract is None:
        raise ValueError("Contract not found for this agency.")
    if contract.status in ("terminated", "superseded", "expired"):
        raise ValueError(f"Cannot activate a contract in '{contract.status}' status.")

    _supersede_prior_active_contracts(org_id, exclude_id=contract.id)
    now = datetime.now(timezone.utc)
    contract.status = "active"
    contract.accepted_at = contract.accepted_at or now
    if accepted_by_user_id is not None:
        contract.accepted_by_user_id = accepted_by_user_id
    if accepted_by_name and accepted_by_name.strip():
        contract.accepted_by_name = accepted_by_name.strip()[:120]
    contract.pdf_path = None
    db.session.flush()

    if sync_billing:
        sync_contract_to_billing(contract)

    return contract


def terminate_contract(
    contract_id: uuid.UUID,
    org_id: uuid.UUID,
    *,
    reason: Optional[str] = None,
) -> AgencyContract:
    contract = AgencyContract.query.filter_by(id=contract_id, organization_id=org_id).first()
    if contract is None:
        raise ValueError("Contract not found for this agency.")
    if contract.status in ("terminated", "superseded"):
        raise ValueError(f"Contract is already '{contract.status}'.")
    contract.status = "terminated"
    contract.terminated_at = datetime.now(timezone.utc)
    contract.termination_reason = (reason or "").strip() or "Terminated by Platform Operator."
    contract.pdf_path = None
    db.session.flush()
    return contract


def update_contract_signing_details(
    contract_id: uuid.UUID,
    org_id: uuid.UUID,
    *,
    signing_link_url: Optional[str] = None,
    agency_legal_name: Optional[str] = None,
    agency_address: Optional[str] = None,
    agency_signatory_title: Optional[str] = None,
) -> AgencyContract:
    contract = AgencyContract.query.filter_by(id=contract_id, organization_id=org_id).first()
    if contract is None:
        raise ValueError("Contract not found for this agency.")
    if signing_link_url is not None:
        contract.signing_link_url = _normalize_signing_url(signing_link_url)
    if agency_legal_name is not None:
        contract.agency_legal_name = agency_legal_name.strip()[:180] or None
    if agency_address is not None:
        contract.agency_address = agency_address.strip()[:300] or None
    if agency_signatory_title is not None:
        contract.agency_signatory_title = agency_signatory_title.strip()[:120] or None
    contract.pdf_path = None
    db.session.flush()
    return contract


def update_draft_contract(
    contract_id: uuid.UUID,
    org_id: uuid.UUID,
    *,
    title: Optional[str] = None,
    subscription_tier: Optional[str] = None,
    billing_mode: Optional[str] = None,
    billing_cycle: Optional[str] = None,
    monthly_rent: Optional[Decimal] = None,
    feature_addon_fee: Optional[Decimal] = None,
    setup_fee: Optional[Decimal] = None,
    monthly_quota_units: Optional[int] = None,
    platform_commission_pct: Optional[Decimal] = None,
    payment_due_day: Optional[int] = None,
    autopay_required: Optional[bool] = None,
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    auto_renew: Optional[bool] = None,
    notice_period_days: Optional[int] = None,
    sla_uptime_pct: Optional[Decimal] = None,
    commercial_terms: Optional[str] = None,
    agency_legal_name: Optional[str] = None,
    agency_address: Optional[str] = None,
    agency_signatory_title: Optional[str] = None,
    signing_link_url: Optional[str] = None,
) -> AgencyContract:
    """Edits Word clauses and agency commercial fields while a contract is still draft/pending."""
    contract = AgencyContract.query.filter_by(id=contract_id, organization_id=org_id).first()
    if contract is None:
        raise ValueError("Contract not found for this agency.")
    if contract.status not in ("draft", "pending_acceptance"):
        raise ValueError(
            f"Only draft or pending contracts can be edited before finalization (current: {contract.status})."
        )

    if title is not None:
        clean_title = title.strip()
        if not clean_title:
            raise ValueError("Contract title cannot be empty.")
        contract.title = clean_title[:160]
    if subscription_tier is not None:
        contract.subscription_tier = (subscription_tier or "enterprise").strip().lower()
    if billing_mode is not None:
        mode = billing_mode.strip().lower()
        if mode not in BILLING_MODES:
            raise ValueError(f"Invalid billing mode: {billing_mode}")
        contract.billing_mode = mode
    if billing_cycle is not None:
        cycle = billing_cycle.strip().lower()
        if cycle not in BILLING_CYCLES:
            raise ValueError(f"Invalid billing cycle: {billing_cycle}")
        contract.billing_cycle = cycle

    if monthly_rent is not None:
        rent = Decimal(str(monthly_rent)).quantize(Decimal("0.01"))
        if rent < Decimal("0"):
            raise ValueError("Monthly rent cannot be negative.")
        contract.monthly_rent = rent
    if feature_addon_fee is not None:
        addon = Decimal(str(feature_addon_fee)).quantize(Decimal("0.01"))
        if addon < Decimal("0"):
            raise ValueError("Feature addon fee cannot be negative.")
        contract.feature_addon_fee = addon
    if setup_fee is not None:
        setup = Decimal(str(setup_fee)).quantize(Decimal("0.01"))
        if setup < Decimal("0"):
            raise ValueError("Setup fee cannot be negative.")
        contract.setup_fee = setup
    if monthly_quota_units is not None:
        contract.monthly_quota_units = max(0, int(monthly_quota_units))
    if platform_commission_pct is not None:
        commission = Decimal(str(platform_commission_pct)).quantize(Decimal("0.01"))
        if commission < Decimal("0") or commission > Decimal("100"):
            raise ValueError("Platform commission % must be between 0 and 100.")
        contract.platform_commission_pct = commission
    if sla_uptime_pct is not None:
        sla = Decimal(str(sla_uptime_pct)).quantize(Decimal("0.01"))
        if sla < Decimal("0") or sla > Decimal("100"):
            raise ValueError("SLA uptime % must be between 0 and 100.")
        contract.sla_uptime_pct = sla
    if payment_due_day is not None:
        contract.payment_due_day = min(28, max(1, int(payment_due_day)))
    if autopay_required is not None:
        contract.autopay_required = bool(autopay_required)
    if start_date is not None:
        contract.start_date = start_date
    if end_date is not None:
        if contract.start_date and end_date < contract.start_date:
            raise ValueError("Contract end date cannot be earlier than start date.")
        contract.end_date = end_date
    if auto_renew is not None:
        contract.auto_renew = bool(auto_renew)
    if notice_period_days is not None:
        contract.notice_period_days = max(0, int(notice_period_days))

    if commercial_terms is not None:
        clean_clauses = commercial_terms.strip()
        if not clean_clauses:
            raise ValueError("Contract clauses cannot be empty.")
        _CONTRACT_SANDBOX.parse(clean_clauses)
        contract.commercial_terms = clean_clauses

    if agency_legal_name is not None:
        contract.agency_legal_name = agency_legal_name.strip()[:180] or None
    if agency_address is not None:
        contract.agency_address = agency_address.strip()[:300] or None
    if agency_signatory_title is not None:
        contract.agency_signatory_title = agency_signatory_title.strip()[:120] or None
    if signing_link_url is not None:
        contract.signing_link_url = _normalize_signing_url(signing_link_url)

    contract.pdf_path = None
    db.session.flush()
    return contract


def save_signed_contract_pdf(
    contract: AgencyContract,
    pdf_file: Any,
    *,
    uploaded_by: str,
) -> AgencyContract:
    """Validates and archives a signed PDF uploaded by Platform Admin or Agency Admin."""
    if pdf_file is None or not getattr(pdf_file, "filename", ""):
        raise ValueError("Please choose a signed PDF file (.pdf) to upload.")
    filename = (pdf_file.filename or "").strip().lower()
    if not filename.endswith(".pdf"):
        raise ValueError("Signed contract upload must be a .pdf file.")

    max_mb = max(
        1,
        platform_config_service.get_setting_int(
            "max_custom_template_pdf_mb", 10, org_id=contract.organization_id
        ),
    )
    max_bytes = max_mb * 1024 * 1024
    stream = pdf_file.stream
    stream.seek(0)
    data = stream.read(max_bytes + 1)
    if not data or len(data) > max_bytes:
        raise ValueError(f"Signed PDF must be non-empty and under {max_mb} MB.")
    if not data.startswith(b"%PDF-"):
        raise ValueError("Uploaded file is not a valid PDF document (%PDF header missing).")

    pdf_dir = os.path.join(os.getcwd(), "instance", "agency_contracts", str(contract.organization_id))
    os.makedirs(pdf_dir, exist_ok=True)
    pdf_abs = os.path.join(pdf_dir, f"{contract.contract_number}_signed.pdf")
    with open(pdf_abs, "wb") as fh:
        fh.write(data)
    contract.signed_pdf_path = os.path.relpath(pdf_abs, os.getcwd())
    contract.signed_pdf_uploaded_at = datetime.now(timezone.utc)
    contract.signed_pdf_uploaded_by = (uploaded_by or "Authorized Signatory").strip()[:120]
    db.session.flush()
    return contract


def build_contract_variable_context(contract: AgencyContract, org: Organization) -> Dict[str, str]:
    """Resolves every per-agency field variable used in pre-written contract clauses."""
    owner_email = billing_service.get_tenant_owner_email(org) or (org.contact_email or "—")
    primary_domain = "—"
    if getattr(org, "domains", None):
        prim = next((d for d in org.domains if getattr(d, "is_primary", False)), org.domains[0])
        primary_domain = getattr(prim, "domain_name", None) or "—"
    return {
        "agency_name": org.name or "Agency",
        "agency_legal_name": getattr(contract, "agency_legal_name", None) or org.name or "Agency",
        "agency_address": getattr(contract, "agency_address", None) or "On-file Registered Office",
        "agency_gstin": org.gst_number or "Unregistered / Exempt",
        "owner_email": owner_email,
        "contact_phone": org.contact_phone or "—",
        "primary_domain": primary_domain,
        "contract_number": contract.contract_number,
        "title": contract.title,
        "subscription_tier": (contract.subscription_tier or "enterprise").title(),
        "billing_mode": (contract.billing_mode or "plan").upper(),
        "billing_cycle": BILLING_CYCLE_LABELS.get(contract.billing_cycle, contract.billing_cycle.title()),
        "monthly_rent": f"{contract.monthly_rent:.2f}",
        "feature_addon_fee": f"{contract.feature_addon_fee:.2f}",
        "setup_fee": f"{contract.setup_fee:.2f}",
        "monthly_quota_units": str(contract.monthly_quota_units),
        "platform_commission_pct": f"{contract.platform_commission_pct:.2f}",
        "payment_due_day": str(contract.payment_due_day),
        "sla_uptime_pct": f"{contract.sla_uptime_pct:.2f}",
        "notice_period_days": str(contract.notice_period_days),
        "start_date": contract.start_date.strftime("%d %b %Y") if contract.start_date else "—",
        "end_date": contract.end_date.strftime("%d %b %Y") if contract.end_date else "Evergreen / Auto-Renew",
        "authorized_signatory_name": contract.accepted_by_name or "Pending Agency Signatory",
        "agency_signatory_title": getattr(contract, "agency_signatory_title", None) or "Authorized Signatory",
        "signing_link_url": getattr(contract, "signing_link_url", None) or "In-Portal Digital Sign-Off",
    }


def render_contract_clauses(contract: AgencyContract, org: Organization) -> str:
    """Safely renders pre-written clauses with that specific agency's field variables."""
    template_src = (contract.commercial_terms or "").strip() or get_master_contract_clauses_template()
    ctx = build_contract_variable_context(contract, org)
    try:
        return _CONTRACT_SANDBOX.from_string(template_src).render(**ctx)
    except Exception:
        return template_src


def load_contract_pdf_bytes(
    contract: AgencyContract,
    org: Organization,
    *,
    kind: str = "generated",
) -> bytes:
    """Returns either generated agreement PDF or uploaded signed PDF bytes."""
    if kind == "signed":
        if not contract.signed_pdf_path:
            raise FileNotFoundError("No signed PDF has been uploaded for this contract yet.")
        abs_p = (
            contract.signed_pdf_path
            if os.path.isabs(contract.signed_pdf_path)
            else os.path.join(os.getcwd(), contract.signed_pdf_path)
        )
        if not os.path.exists(abs_p):
            raise FileNotFoundError("Signed contract PDF file could not be found.")
        with open(abs_p, "rb") as fh:
            return fh.read()

    if contract.pdf_path:
        abs_p = (
            contract.pdf_path
            if os.path.isabs(contract.pdf_path)
            else os.path.join(os.getcwd(), contract.pdf_path)
        )
        if os.path.exists(abs_p):
            with open(abs_p, "rb") as fh:
                return fh.read()
    return render_contract_pdf(contract, org)


def render_contract_pdf(contract: AgencyContract, org: Organization) -> bytes:
    """Renders and caches PDF bytes for an AgencyContract (WeasyPrint with clean %PDF-1.4 fallback)."""
    owner_email = billing_service.get_tenant_owner_email(org)
    rendered_clauses = render_contract_clauses(contract, org)
    ctx_vars = build_contract_variable_context(contract, org)
    html_content = render_template(
        "email/agency_contract_pdf.html",
        contract=contract,
        org=org,
        owner_email=owner_email,
        rendered_clauses=rendered_clauses,
        contract_vars=ctx_vars,
        billing_cycle_label=BILLING_CYCLE_LABELS.get(contract.billing_cycle, contract.billing_cycle.title()),
        generated_at=datetime.now(timezone.utc).strftime("%d %b %Y %H:%M UTC"),
    )
    try:
        from weasyprint import HTML

        pdf_bytes = HTML(string=html_content).write_pdf()
    except Exception:
        pdf_bytes = b"%PDF-1.4\n" + html_content.encode("utf-8")

    pdf_dir = os.path.join(os.getcwd(), "instance", "agency_contracts", str(org.id))
    os.makedirs(pdf_dir, exist_ok=True)
    pdf_abs = os.path.join(pdf_dir, f"{contract.contract_number}.pdf")
    with open(pdf_abs, "wb") as fh:
        fh.write(pdf_bytes)
    contract.pdf_path = os.path.relpath(pdf_abs, os.getcwd())
    db.session.flush()
    return pdf_bytes


_W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _parse_docx_bytes(docx_file: Any) -> Tuple[bytes, str]:
    """Validates an uploaded .docx file and returns (raw_bytes, extracted_clauses_text)."""
    if docx_file is None or not getattr(docx_file, "filename", ""):
        raise ValueError("Please choose a Word (.docx) file.")
    filename = (docx_file.filename or "").strip().lower()
    if not filename.endswith(".docx"):
        raise ValueError("Uploaded Word document must be a .docx file.")

    max_bytes = 5 * 1024 * 1024
    stream = docx_file.stream
    stream.seek(0)
    raw = stream.read(max_bytes + 1)
    if not raw or len(raw) > max_bytes:
        raise ValueError("Word (.docx) upload must be non-empty and under 5 MB.")

    try:
        with zipfile.ZipFile(io.BytesIO(raw), "r") as zf:
            if "word/document.xml" not in zf.namelist():
                raise ValueError("Invalid .docx package (missing word/document.xml).")
            xml_bytes = zf.read("word/document.xml")
    except zipfile.BadZipFile as exc:
        raise ValueError("Uploaded file is not a valid Word (.docx) archive.") from exc

    try:
        root = DefusedET.fromstring(xml_bytes)
    except (DefusedET.ParseError, DefusedXmlException) as exc:
        raise ValueError("Uploaded Word document XML could not be parsed safely.") from exc

    paragraphs: List[str] = []
    for p_el in root.iter(f"{_W_NS}p"):
        parts: List[str] = []
        for elem in p_el.iter():
            if elem.tag == f"{_W_NS}t" and elem.text:
                parts.append(elem.text)
            elif elem.tag == f"{_W_NS}tab":
                parts.append("\t")
            elif elem.tag == f"{_W_NS}br":
                parts.append("\n")
        line = "".join(parts).strip()
        if line:
            paragraphs.append(line)

    extracted = "\n\n".join(paragraphs).strip()
    if not extracted:
        raise ValueError("No readable clause text found inside the uploaded .docx file.")
    _CONTRACT_SANDBOX.parse(extracted)
    return raw, extracted


def extract_docx_clauses_text(docx_file: Any) -> str:
    """Safely extracts plain paragraph clauses from an uploaded Word .docx file."""
    _, extracted = _parse_docx_bytes(docx_file)
    return extracted


def save_uploaded_contract_docx(
    contract: AgencyContract,
    docx_file: Any,
    *,
    update_clauses: bool = True,
) -> AgencyContract:
    """Validates and archives an uploaded Word (.docx) contract, syncing draft clauses when requested."""
    raw, extracted = _parse_docx_bytes(docx_file)
    doc_dir = os.path.join(os.getcwd(), "instance", "agency_contracts", str(contract.organization_id))
    os.makedirs(doc_dir, exist_ok=True)
    doc_abs = os.path.join(doc_dir, f"{contract.contract_number}_uploaded.docx")
    with open(doc_abs, "wb") as fh:
        fh.write(raw)
    contract.uploaded_docx_path = os.path.relpath(doc_abs, os.getcwd())
    if update_clauses and contract.status in ("draft", "pending_acceptance"):
        contract.commercial_terms = extracted
        contract.pdf_path = None
    db.session.flush()
    return contract


def load_contract_docx_bytes(
    contract: AgencyContract,
    org: Organization,
    *,
    kind: str = "generated",
) -> bytes:
    """Returns either uploaded Word (.docx) bytes or generated agency-merged .docx bytes."""
    if kind == "uploaded":
        if not contract.uploaded_docx_path:
            raise FileNotFoundError("No uploaded Word (.docx) contract file is archived for this contract.")
        abs_p = (
            contract.uploaded_docx_path
            if os.path.isabs(contract.uploaded_docx_path)
            else os.path.join(os.getcwd(), contract.uploaded_docx_path)
        )
        if not os.path.exists(abs_p):
            raise FileNotFoundError("Uploaded Word (.docx) contract file could not be found.")
        with open(abs_p, "rb") as fh:
            return fh.read()
    return render_contract_docx(contract, org)


def preview_contract_clauses_text(
    clauses_template: Optional[str],
    org: Organization,
    *,
    title: str = "Enterprise Platform Partnership Agreement",
    subscription_tier: Optional[str] = None,
    billing_mode: str = "plan",
    billing_cycle: str = "monthly",
    monthly_rent: Optional[Decimal] = None,
    feature_addon_fee: Decimal = Decimal("0.00"),
    setup_fee: Decimal = Decimal("0.00"),
    monthly_quota_units: Optional[int] = None,
    platform_commission_pct: Decimal = Decimal("2.50"),
    payment_due_day: int = 5,
    notice_period_days: int = 30,
    sla_uptime_pct: Decimal = Decimal("99.90"),
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    agency_legal_name: Optional[str] = None,
    agency_address: Optional[str] = None,
    agency_signatory_title: Optional[str] = None,
    signing_link_url: Optional[str] = None,
    contract_number: str = "DRAFT-PREVIEW",
) -> str:
    """Renders clause variables for live pre-create / draft preview without writing to DB."""
    tier = (subscription_tier or org.subscription_tier or "enterprise").strip().lower()
    rent = (
        Decimal(str(monthly_rent)).quantize(Decimal("0.01"))
        if monthly_rent is not None
        else platform_config_service.get_tier_monthly_rent(tier)
    )
    quota = (
        max(0, int(monthly_quota_units))
        if monthly_quota_units is not None
        else platform_config_service.get_tier_default_quota(tier)
    )
    temp_contract = AgencyContract(
        organization_id=org.id,
        contract_number=contract_number,
        title=(title or "Enterprise Platform Partnership Agreement").strip(),
        status="draft",
        subscription_tier=tier,
        billing_mode=(billing_mode or "plan").strip().lower(),
        billing_cycle=(billing_cycle or "monthly").strip().lower(),
        currency="INR",
        monthly_rent=rent,
        feature_addon_fee=Decimal(str(feature_addon_fee or "0.00")).quantize(Decimal("0.01")),
        setup_fee=Decimal(str(setup_fee or "0.00")).quantize(Decimal("0.01")),
        monthly_quota_units=quota,
        platform_commission_pct=Decimal(str(platform_commission_pct or "2.50")).quantize(Decimal("0.01")),
        payment_due_day=min(28, max(1, int(payment_due_day or 5))),
        start_date=start_date or date.today(),
        end_date=end_date,
        notice_period_days=max(0, int(notice_period_days or 30)),
        sla_uptime_pct=Decimal(str(sla_uptime_pct or "99.90")).quantize(Decimal("0.01")),
        commercial_terms=(clauses_template or "").strip() or get_master_contract_clauses_template(),
        agency_legal_name=(agency_legal_name or "").strip() or None,
        agency_address=(agency_address or "").strip() or None,
        agency_signatory_title=(agency_signatory_title or "").strip() or None,
        signing_link_url=(signing_link_url or "").strip() or None,
    )
    return render_contract_clauses(temp_contract, org)


def _xml_escape(text: str) -> str:
    """Escapes special XML characters safely for WordprocessingML nodes."""
    return (
        (text or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _docx_paragraph_xml(text: str, *, bold: bool = False, size_half_pt: int = 22) -> str:
    """Builds a clean WordprocessingML paragraph element."""
    rpr = f"<w:rPr><w:sz w:val=\"{size_half_pt}\"/>"
    if bold:
        rpr += "<w:b/>"
    rpr += "</w:rPr>"
    escaped = _xml_escape(text)
    return (
        f"<w:p><w:r>{rpr}<w:t xml:space=\"preserve\">{escaped}</w:t></w:r></w:p>"
    )


def render_contract_docx(contract: AgencyContract, org: Organization) -> bytes:
    """Exports an editable Microsoft Word (.docx) agreement with merged agency fields & clauses."""
    ctx_vars = build_contract_variable_context(contract, org)
    rendered_clauses = render_contract_clauses(contract, org)

    paragraphs: List[str] = [
        _docx_paragraph_xml("TMA PLATFORM - COMMERCIAL AGENCY AGREEMENT", bold=True, size_half_pt=30),
        _docx_paragraph_xml(
            f"Contract Ref: {contract.contract_number} | Status: {contract.status.upper()} | Title: {contract.title}",
            bold=True,
            size_half_pt=22,
        ),
        _docx_paragraph_xml(""),
        _docx_paragraph_xml("1. CONTRACTING AGENCY & SIGNATORY FIELDS", bold=True, size_half_pt=24),
        _docx_paragraph_xml(f"Legal Entity Name: {ctx_vars['agency_legal_name']} ({ctx_vars['agency_name']})"),
        _docx_paragraph_xml(f"Registered Office Address: {ctx_vars['agency_address']}"),
        _docx_paragraph_xml(f"GSTIN / Tax ID: {ctx_vars['agency_gstin']}"),
        _docx_paragraph_xml(f"Primary Owner Email: {ctx_vars['owner_email']} | Phone: {ctx_vars['contact_phone']}"),
        _docx_paragraph_xml(f"Portal Host / Primary Domain: {ctx_vars['primary_domain']}"),
        _docx_paragraph_xml(f"Designated Signatory Role: {ctx_vars['agency_signatory_title']}"),
        _docx_paragraph_xml(f"E-Sign PDF Link / Portal Sign-Off: {ctx_vars['signing_link_url']}"),
        _docx_paragraph_xml(""),
        _docx_paragraph_xml("2. COMMERCIAL & BILLING SCHEDULE", bold=True, size_half_pt=24),
        _docx_paragraph_xml(
            f"Tier: {ctx_vars['subscription_tier']} | Mode: {ctx_vars['billing_mode']} | Cycle: {ctx_vars['billing_cycle']}"
        ),
        _docx_paragraph_xml(
            f"Monthly Rent: INR {ctx_vars['monthly_rent']} | Feature Add-on: INR {ctx_vars['feature_addon_fee']} | Setup Fee: INR {ctx_vars['setup_fee']}"
        ),
        _docx_paragraph_xml(
            f"Messaging Quota: {ctx_vars['monthly_quota_units']} units/mo | Booking Commission: {ctx_vars['platform_commission_pct']}%"
        ),
        _docx_paragraph_xml(
            f"Payment Due Day: {ctx_vars['payment_due_day']} | Uptime SLA: {ctx_vars['sla_uptime_pct']}% | Notice Period: {ctx_vars['notice_period_days']} days"
        ),
        _docx_paragraph_xml(f"Term: {ctx_vars['start_date']} to {ctx_vars['end_date']}"),
        _docx_paragraph_xml(""),
        _docx_paragraph_xml("3. AGREEMENT CLAUSES (TAILORED WORD EDITION)", bold=True, size_half_pt=24),
    ]

    for block in rendered_clauses.splitlines():
        paragraphs.append(_docx_paragraph_xml(block))

    paragraphs.extend(
        [
            _docx_paragraph_xml(""),
            _docx_paragraph_xml("4. EXECUTION & SIGNATURES", bold=True, size_half_pt=24),
            _docx_paragraph_xml("Platform Operator: TMA Platform Operations"),
            _docx_paragraph_xml(
                f"Agency Signatory: {ctx_vars['authorized_signatory_name']} ({ctx_vars['agency_signatory_title']})"
            ),
        ]
    )

    return _build_docx_bytes(paragraphs)


def _build_docx_bytes(paragraphs: List[str]) -> bytes:
    """Packages WordprocessingML paragraph nodes into a valid .docx zip archive."""
    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{''.join(paragraphs)}<w:sectPr/></w:body>"
        "</w:document>"
    )
    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        "</Relationships>"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml.encode("utf-8"))
        zf.writestr("_rels/.rels", rels_xml.encode("utf-8"))
        zf.writestr("word/document.xml", document_xml.encode("utf-8"))
    return buf.getvalue()


def render_master_template_docx() -> bytes:
    """Exports the current Master Base Contract Clauses template as an editable .docx Word file."""
    template_src = get_master_contract_clauses_template()
    paragraphs = [
        _docx_paragraph_xml(line) for line in template_src.splitlines()
    ]
    return _build_docx_bytes(paragraphs)


def list_threads(
    org_id: uuid.UUID,
    *,
    status: Optional[str] = None,
    category: Optional[str] = None,
) -> List[AgencyDiscussionThread]:
    q = AgencyDiscussionThread.query.filter_by(organization_id=org_id)
    if status and status in THREAD_STATUSES:
        q = q.filter_by(status=status)
    if category and category in THREAD_CATEGORIES:
        q = q.filter_by(category=category)
    return q.order_by(AgencyDiscussionThread.last_message_at.desc()).all()


def get_thread_for_org(thread_id: uuid.UUID, org_id: uuid.UUID) -> Optional[AgencyDiscussionThread]:
    return AgencyDiscussionThread.query.filter_by(id=thread_id, organization_id=org_id).first()


def is_thread_staff_accessible(thread: AgencyDiscussionThread) -> bool:
    """Staff can access issues they opened or non-commercial operational help threads."""
    if thread.opened_by_role == "staff":
        return True
    return (
        thread.contract_id is None
        and thread.invoice_id is None
        and thread.category in STAFF_ALLOWED_CATEGORIES
    )


def list_staff_threads(
    org_id: uuid.UUID,
    *,
    status: Optional[str] = None,
) -> List[AgencyDiscussionThread]:
    """Returns operational & staff-raised threads for org_id without exposing contract/billing threads."""
    return [t for t in list_threads(org_id, status=status) if is_thread_staff_accessible(t)]


def create_thread(
    org_id: uuid.UUID,
    *,
    subject: str,
    initial_message: str,
    opened_by_role: str,
    opened_by_name: str,
    opened_by_email: Optional[str] = None,
    category: str = "general",
    priority: str = "normal",
    contract_id: Optional[uuid.UUID] = None,
    invoice_id: Optional[uuid.UUID] = None,
    sender_platform_admin_id: Optional[uuid.UUID] = None,
    sender_user_id: Optional[int] = None,
) -> AgencyDiscussionThread:
    clean_subject = (subject or "").strip()
    clean_body = (initial_message or "").strip()
    if not clean_subject:
        raise ValueError("Discussion subject is required.")
    if not clean_body:
        raise ValueError("Initial message body cannot be empty.")

    cat = (category or "general").strip().lower()
    if cat not in THREAD_CATEGORIES:
        raise ValueError(f"Unsupported discussion category: {category}")
    prio = (priority or "normal").strip().lower()
    if prio not in THREAD_PRIORITIES:
        raise ValueError(f"Unsupported priority: {priority}")
    role = (opened_by_role or "tenant_admin").strip().lower()
    if role not in ("platform_admin", "tenant_admin", "staff"):
        raise ValueError(f"Unsupported sender role: {opened_by_role}")
    if role == "staff" and cat not in STAFF_ALLOWED_CATEGORIES:
        raise ValueError("Staff threads must use an operational or general support category.")

    verified_contract_id = None
    if contract_id is not None:
        c = AgencyContract.query.filter_by(id=contract_id, organization_id=org_id).first()
        if c is None:
            raise ValueError("Referenced contract does not belong to this agency.")
        verified_contract_id = c.id

    verified_invoice_id = None
    if invoice_id is not None:
        inv = PlatformTenantInvoice.query.filter_by(id=invoice_id, organization_id=org_id).first()
        if inv is None:
            raise ValueError("Referenced invoice does not belong to this agency.")
        verified_invoice_id = inv.id

    now = datetime.now(timezone.utc)
    initial_status = "awaiting_agency" if role == "platform_admin" else "awaiting_platform"
    thread = AgencyDiscussionThread(
        organization_id=org_id,
        thread_number=_next_thread_number(),
        subject=clean_subject[:180],
        category=cat,
        priority=prio,
        status=initial_status,
        contract_id=verified_contract_id,
        invoice_id=verified_invoice_id,
        opened_by_role=role,
        opened_by_name=(opened_by_name or "Representative").strip()[:120],
        opened_by_email=(opened_by_email or "").strip()[:255] or None,
        last_message_at=now,
    )
    db.session.add(thread)
    db.session.flush()

    msg = AgencyDiscussionMessage(
        organization_id=org_id,
        thread_id=thread.id,
        sender_role=role,
        sender_platform_admin_id=sender_platform_admin_id,
        sender_user_id=sender_user_id,
        sender_name=thread.opened_by_name,
        sender_email=thread.opened_by_email,
        body=clean_body,
        is_internal_note=False,
        created_at=now,
    )
    db.session.add(msg)
    db.session.flush()
    return thread


def post_message(
    thread_id: uuid.UUID,
    org_id: uuid.UUID,
    *,
    sender_role: str,
    sender_name: str,
    sender_email: Optional[str] = None,
    body: str,
    sender_platform_admin_id: Optional[uuid.UUID] = None,
    sender_user_id: Optional[int] = None,
    is_internal_note: bool = False,
) -> AgencyDiscussionMessage:
    thread = get_thread_for_org(thread_id, org_id)
    if thread is None:
        raise ValueError("Discussion thread not found for this agency.")

    clean_body = (body or "").strip()
    if not clean_body:
        raise ValueError("Reply message cannot be empty.")

    role = (sender_role or "").strip().lower()
    if role not in ("platform_admin", "tenant_admin", "staff", "system"):
        raise ValueError(f"Unsupported sender role: {sender_role}")

    internal = bool(is_internal_note) and role == "platform_admin"
    now = datetime.now(timezone.utc)
    msg = AgencyDiscussionMessage(
        organization_id=org_id,
        thread_id=thread.id,
        sender_role=role,
        sender_platform_admin_id=sender_platform_admin_id,
        sender_user_id=sender_user_id,
        sender_name=(sender_name or "Representative").strip()[:120],
        sender_email=(sender_email or "").strip()[:255] or None,
        body=clean_body,
        is_internal_note=internal,
        created_at=now,
    )
    db.session.add(msg)

    if not internal:
        thread.last_message_at = now
        if role == "platform_admin":
            thread.status = "awaiting_agency"
        elif role in ("tenant_admin", "staff"):
            thread.status = "awaiting_platform"
        if thread.status in ("resolved", "closed"):
            thread.resolved_at = None

    db.session.flush()
    db.session.expire(thread, ["messages"])
    return msg


def update_thread_status(
    thread_id: uuid.UUID,
    org_id: uuid.UUID,
    new_status: str,
) -> AgencyDiscussionThread:
    thread = get_thread_for_org(thread_id, org_id)
    if thread is None:
        raise ValueError("Discussion thread not found for this agency.")
    st = (new_status or "").strip().lower()
    if st not in THREAD_STATUSES:
        raise ValueError(f"Invalid discussion thread status: {new_status}")
    thread.status = st
    thread.resolved_at = datetime.now(timezone.utc) if st in ("resolved", "closed") else None
    db.session.flush()
    return thread


def get_org_contract_and_connect_context(org_id: uuid.UUID) -> Dict[str, Any]:
    """Aggregates contracts, threads, and display metadata for Platform & Agency Hub views."""
    org = db.session.get(Organization, org_id)
    contracts = list_contracts(org_id)
    active_contract = next((c for c in contracts if c.status == "active"), None)
    pending_contracts = [c for c in contracts if c.status == "pending_acceptance"]
    threads = list_threads(org_id)
    open_thread_count = sum(1 for t in threads if t.status in ("open", "awaiting_agency", "awaiting_platform"))
    rendered_clauses_map = {
        str(c.id): render_contract_clauses(c, org) for c in contracts
    } if org else {}
    return {
        "contracts": contracts,
        "active_contract": active_contract,
        "pending_contracts": pending_contracts,
        "threads": threads,
        "open_thread_count": open_thread_count,
        "billing_cycle_labels": BILLING_CYCLE_LABELS,
        "thread_category_labels": THREAD_CATEGORY_LABELS,
        "thread_sla_meta": THREAD_CATEGORY_SLA_META,
        "thread_status_labels": THREAD_STATUS_LABELS,
        "rendered_clauses_map": rendered_clauses_map,
        "master_clauses_template": get_master_contract_clauses_template(),
        "contract_template_vars": CONTRACT_TEMPLATE_VARIABLES,
    }
