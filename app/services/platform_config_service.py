"""
DB-Driven Platform Settings & Subscription Plan Config Service.
Ensures pricing, quotas, GST rates, commission rates, due days, and upload limits
are read from and dynamically editable in PostgreSQL instead of hardcoded constants.
"""

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import os
from typing import Any, Dict, List, Optional
import uuid

from app.extensions import db
from app.models.billing import PlatformSetting, SubscriptionPlanConfig, TenantPlatformSetting


DEFAULT_PLATFORM_SETTINGS: List[Dict[str, str]] = [
    {
        "key": "platform_gst_rate_pct",
        "value": "18.00",
        "value_type": "decimal",
        "description": "Default GST % applied to Platform-to-Tenant billing invoices.",
    },
    {
        "key": "booking_gst_rate_percent",
        "value": "",
        "value_type": "decimal",
        "description": "Optional DB override for trekker booking GST % (falls back to GST_RATE_PERCENT env if empty).",
    },
    {
        "key": "razorpay_commission_percent",
        "value": "",
        "value_type": "decimal",
        "description": "Optional DB override for Razorpay Route platform commission % (falls back to env if empty).",
    },
    {
        "key": "monitoring_commission_rate_pct",
        "value": "5.00",
        "value_type": "decimal",
        "description": "Estimated commission % shown in platform telemetry metrics when env is unset.",
    },
    {
        "key": "default_monthly_quota_units",
        "value": "10000",
        "value_type": "int",
        "description": "Default monthly messaging quota for newly provisioned billing accounts.",
    },
    {
        "key": "default_payment_due_day",
        "value": "5",
        "value_type": "int",
        "description": "Default day of month (1-28) for tenant billing invoice deadlines.",
    },
    {
        "key": "default_alert_threshold_pct",
        "value": "80",
        "value_type": "int",
        "description": "Default monthly quota alert threshold percentage.",
    },
    {
        "key": "max_brand_asset_mb",
        "value": "2",
        "value_type": "int",
        "description": "Maximum allowed brand asset upload size in MB.",
    },
    {
        "key": "max_campaign_poster_mb",
        "value": "25",
        "value_type": "int",
        "description": "Maximum allowed campaign poster upload size in MB.",
    },
    {
        "key": "max_custom_template_pdf_mb",
        "value": "10",
        "value_type": "int",
        "description": "Maximum allowed custom agency itinerary sample PDF upload size in MB.",
    },
]

BASELINE_PLAN_CONFIGS: List[Dict[str, Any]] = [
    {
        "tier_key": "starter",
        "name": "Starter Plan",
        "badge_color": "secondary",
        "description": "Core essentials for small trekking groups and boutique operators.",
        "monthly_rent": Decimal("999.00"),
        "default_monthly_quota_units": 2500,
        "default_features": ["refund_policy"],
    },
    {
        "tier_key": "growth",
        "name": "Growth Plan",
        "badge_color": "info",
        "description": "Expanded operations with coupons, manual bookings, and advanced itineraries.",
        "monthly_rent": Decimal("2499.00"),
        "default_monthly_quota_units": 10000,
        "default_features": ["coupons", "advanced_itineraries", "manual_bookings", "refund_policy"],
    },
    {
        "tier_key": "enterprise",
        "name": "Enterprise Plan",
        "badge_color": "success",
        "description": "Full-suite access with custom themes, campaigns, backups, and custom domains.",
        "monthly_rent": Decimal("4999.00"),
        "default_monthly_quota_units": 50000,
        "default_features": [
            "campaigns",
            "coupons",
            "custom_themes",
            "advanced_itineraries",
            "manual_bookings",
            "custom_domain",
            "backups",
            "refund_policy",
        ],
    },
    {
        "tier_key": "custom",
        "name": "Custom Plan",
        "badge_color": "warning",
        "description": "Bespoke tier configured with customized individual feature entitlements.",
        "monthly_rent": Decimal("3499.00"),
        "default_monthly_quota_units": 10000,
        "default_features": [],
    },
]


def ensure_default_platform_settings() -> int:
    """Idempotently populates missing baseline rows in platform_settings."""
    existing_keys = {row.key for row in PlatformSetting.query.all()}
    created = 0
    for item in DEFAULT_PLATFORM_SETTINGS:
        if item["key"] not in existing_keys:
            db.session.add(
                PlatformSetting(
                    key=item["key"],
                    value=item["value"],
                    value_type=item["value_type"],
                    description=item["description"],
                )
            )
            created += 1
    if created:
        db.session.flush()
    return created


def ensure_default_plan_configs() -> int:
    """Idempotently populates missing baseline rows in subscription_plan_configs."""
    existing_keys = {row.tier_key for row in SubscriptionPlanConfig.query.all()}
    created = 0
    for item in BASELINE_PLAN_CONFIGS:
        if item["tier_key"] not in existing_keys:
            db.session.add(
                SubscriptionPlanConfig(
                    tier_key=item["tier_key"],
                    name=item["name"],
                    badge_color=item["badge_color"],
                    description=item["description"],
                    monthly_rent=item["monthly_rent"],
                    default_monthly_quota_units=item["default_monthly_quota_units"],
                    default_features=list(item["default_features"]),
                    is_active=True,
                )
            )
            created += 1
    if created:
        db.session.flush()
    return created


def list_platform_settings() -> List[PlatformSetting]:
    ensure_default_platform_settings()
    return PlatformSetting.query.order_by(PlatformSetting.key.asc()).all()


def get_tenant_override_str(org_id: Optional[uuid.UUID], key: str) -> Optional[str]:
    """Returns non-empty per-tenant override string if configured for org_id."""
    if org_id is None:
        return None
    from flask import g, has_app_context
    from app.tenancy.scoping import tenant_context

    def _lookup() -> Optional[str]:
        row = TenantPlatformSetting.query.filter_by(organization_id=org_id, key=key).first()
        if row is not None:
            clean = str(row.value or "").strip()
            if clean != "":
                return clean
        return None

    try:
        if has_app_context() and g.get("organization_id") is None and not g.get("_tenant_bypass", False):
            with tenant_context(org_id):
                return _lookup()
        return _lookup()
    except Exception:
        return None


def get_setting_str(key: str, default: str = "", *, org_id: Optional[uuid.UUID] = None) -> str:
    override = get_tenant_override_str(org_id, key)
    if override is not None:
        return override
    try:
        row = PlatformSetting.query.filter_by(key=key).first()
        if row is not None:
            return str(row.value or "")
    except Exception:
        pass
    for item in DEFAULT_PLATFORM_SETTINGS:
        if item["key"] == key:
            return item["value"]
    return default


def get_setting_decimal(
    key: str,
    default: Decimal = Decimal("0.00"),
    *,
    org_id: Optional[uuid.UUID] = None,
) -> Decimal:
    raw = get_setting_str(key, "", org_id=org_id).strip()
    if not raw:
        return default
    try:
        return Decimal(raw)
    except (InvalidOperation, ValueError):
        return default


def get_setting_int(key: str, default: int = 0, *, org_id: Optional[uuid.UUID] = None) -> int:
    raw = get_setting_str(key, "", org_id=org_id).strip()
    if not raw:
        return default
    try:
        return int(Decimal(raw))
    except (InvalidOperation, ValueError):
        return default


def list_effective_settings_for_org(org_id: uuid.UUID) -> List[Dict[str, Any]]:
    """Returns all DB-driven platform parameters paired with their global default and per-tenant override."""
    global_rows = list_platform_settings()
    try:
        override_rows = TenantPlatformSetting.query.filter_by(organization_id=org_id).all()
        override_map = {r.key: str(r.value or "").strip() for r in override_rows}
    except Exception:
        override_map = {}

    result: List[Dict[str, Any]] = []
    for item in global_rows:
        override_val = override_map.get(item.key, "")
        global_val = str(item.value or "").strip()
        effective_val = override_val if override_val != "" else global_val
        result.append(
            {
                "key": item.key,
                "value_type": item.value_type,
                "description": item.description,
                "global_value": global_val,
                "override_value": override_val,
                "effective_value": effective_val,
                "is_overridden": override_val != "",
            }
        )
    return result


def set_tenant_setting_override(org_id: uuid.UUID, key: str, value: Optional[str]) -> Optional[TenantPlatformSetting]:
    """Sets or clears (when blank) a per-tenant override for a platform setting key."""
    ensure_default_platform_settings()
    base = PlatformSetting.query.filter_by(key=key).first()
    if base is None:
        raise ValueError(f"Unknown platform setting key '{key}'.")

    clean_val = str(value if value is not None else "").strip()
    existing = TenantPlatformSetting.query.filter_by(organization_id=org_id, key=key).first()

    if clean_val == "":
        if existing is not None:
            db.session.delete(existing)
            db.session.flush()
        return None

    if base.value_type == "decimal":
        val_dec = Decimal(clean_val)
        if val_dec < Decimal("0"):
            raise ValueError(f"Tenant override '{key}' cannot be negative.")
        if key in (
            "razorpay_commission_percent",
            "monitoring_commission_rate_pct",
            "booking_gst_rate_percent",
            "platform_gst_rate_pct",
        ) and val_dec > Decimal("100"):
            raise ValueError(f"Tenant override '{key}' cannot exceed 100%.")
    elif base.value_type == "int":
        val_int = int(clean_val)
        if val_int < 0:
            raise ValueError(f"Tenant override '{key}' cannot be negative.")
        if key == "default_payment_due_day" and not (1 <= val_int <= 28):
            raise ValueError("default_payment_due_day override must be between 1 and 28.")

    if existing is None:
        existing = TenantPlatformSetting(
            organization_id=org_id,
            key=key[:80],
            value=clean_val[:255],
        )
        db.session.add(existing)
    else:
        existing.value = clean_val[:255]
        existing.updated_at = datetime.now(timezone.utc)
    db.session.flush()
    return existing


def set_platform_setting(
    key: str,
    value: str,
    *,
    value_type: str = "string",
    description: Optional[str] = None,
) -> PlatformSetting:
    ensure_default_platform_settings()
    row = PlatformSetting.query.filter_by(key=key).first()
    clean_val = str(value if value is not None else "").strip()
    stored_val = clean_val if value_type == "text" else clean_val[:255]
    if row is None:
        row = PlatformSetting(
            key=key[:80],
            value=stored_val,
            value_type=value_type[:24],
            description=description,
        )
        db.session.add(row)
    else:
        if row.value_type == "decimal" and clean_val != "":
            val_dec = Decimal(clean_val)
            if val_dec < Decimal("0"):
                raise ValueError(f"Setting '{key}' cannot be negative.")
            if key in (
                "razorpay_commission_percent",
                "monitoring_commission_rate_pct",
                "booking_gst_rate_percent",
                "platform_gst_rate_pct",
            ) and val_dec > Decimal("100"):
                raise ValueError(f"Setting '{key}' cannot exceed 100%.")
        elif row.value_type == "int" and clean_val != "":
            val_int = int(clean_val)
            if val_int < 0:
                raise ValueError(f"Setting '{key}' cannot be negative.")
        if value_type == "text" or row.value_type == "text":
            row.value_type = "text"
            row.value = clean_val
        else:
            row.value = clean_val[:255]
        if description is not None:
            row.description = description
        row.updated_at = datetime.now(timezone.utc)
    db.session.flush()
    return row


def list_plan_configs() -> List[SubscriptionPlanConfig]:
    ensure_default_plan_configs()
    order_map = {"starter": 1, "growth": 2, "enterprise": 3, "custom": 4}
    rows = SubscriptionPlanConfig.query.filter_by(is_active=True).all()
    return sorted(rows, key=lambda r: (order_map.get(r.tier_key, 99), r.tier_key))


def get_plan_config_map() -> Dict[str, Dict[str, Any]]:
    try:
        rows = list_plan_configs()
        return {
            row.tier_key: {
                "key": row.tier_key,
                "name": row.name,
                "badge_color": row.badge_color,
                "description": row.description,
                "monthly_rent": Decimal(str(row.monthly_rent or 0)).quantize(Decimal("0.01")),
                "default_monthly_quota_units": int(row.default_monthly_quota_units or 0),
                "features": list(row.default_features or []),
            }
            for row in rows
        }
    except Exception:
        return {
            item["tier_key"]: {
                "key": item["tier_key"],
                "name": item["name"],
                "badge_color": item["badge_color"],
                "description": item["description"],
                "monthly_rent": item["monthly_rent"],
                "default_monthly_quota_units": item["default_monthly_quota_units"],
                "features": list(item["default_features"]),
            }
            for item in BASELINE_PLAN_CONFIGS
        }


def get_tier_monthly_rent(tier_key: str) -> Decimal:
    clean = (tier_key or "enterprise").strip().lower()
    plans = get_plan_config_map()
    if clean in plans:
        return Decimal(str(plans[clean]["monthly_rent"])).quantize(Decimal("0.01"))
    return Decimal("4999.00")


def get_tier_default_quota(tier_key: str) -> int:
    clean = (tier_key or "enterprise").strip().lower()
    plans = get_plan_config_map()
    if clean in plans:
        return int(plans[clean]["default_monthly_quota_units"])
    return get_setting_int("default_monthly_quota_units", 10000)


def update_plan_config(
    tier_key: str,
    *,
    monthly_rent: Optional[Decimal] = None,
    default_monthly_quota_units: Optional[int] = None,
    name: Optional[str] = None,
    description: Optional[str] = None,
    default_features: Optional[List[str]] = None,
) -> SubscriptionPlanConfig:
    ensure_default_plan_configs()
    row = SubscriptionPlanConfig.query.filter_by(tier_key=tier_key.strip().lower()).first()
    if row is None:
        raise ValueError(f"Unknown subscription tier '{tier_key}'.")
    if monthly_rent is not None:
        rent_dec = Decimal(str(monthly_rent)).quantize(Decimal("0.01"))
        if rent_dec < Decimal("0"):
            raise ValueError("Plan monthly rent cannot be negative.")
        row.monthly_rent = rent_dec
    if default_monthly_quota_units is not None:
        row.default_monthly_quota_units = max(0, int(default_monthly_quota_units))
    if name is not None and name.strip():
        row.name = name.strip()[:80]
    if description is not None:
        row.description = description.strip()[:255]
    if default_features is not None:
        row.default_features = list(default_features)
    row.updated_at = datetime.now(timezone.utc)
    db.session.flush()
    return row


def get_env_or_db_decimal_str(
    env_key: str,
    db_key: str,
    default: str = "",
    *,
    org_id: Optional[uuid.UUID] = None,
) -> str:
    tenant_override = get_tenant_override_str(org_id, db_key)
    if tenant_override is not None:
        return tenant_override
    env_val = os.environ.get(env_key, "").strip()
    if env_val:
        return env_val
    db_val = get_setting_str(db_key, "").strip()
    return db_val or default


def get_effective_commission_rates(org_id: Optional[uuid.UUID] = None) -> Dict[str, Any]:
    """Returns effective Route-split and telemetry commission % for a tenant (or global default)."""
    route_override = get_tenant_override_str(org_id, "razorpay_commission_percent")
    mon_override = get_tenant_override_str(org_id, "monitoring_commission_rate_pct")
    route_effective = get_env_or_db_decimal_str(
        "RAZORPAY_PLATFORM_COMMISSION_PERCENT",
        "razorpay_commission_percent",
        "",
        org_id=org_id,
    )
    mon_effective = get_env_or_db_decimal_str(
        "RAZORPAY_PLATFORM_COMMISSION_PERCENT",
        "monitoring_commission_rate_pct",
        "5.00",
        org_id=org_id,
    )
    if route_override is not None and mon_override is None:
        mon_effective = route_override
    return {
        "route_override_value": route_override or "",
        "monitoring_override_value": mon_override or "",
        "route_effective_pct": route_effective,
        "monitoring_effective_pct": mon_effective,
        "route_is_overridden": route_override is not None,
        "monitoring_is_overridden": mon_override is not None,
    }


def apply_subscription_tier_to_tenants(
    tier_key: str,
    *,
    org_ids: Optional[List[uuid.UUID]] = None,
    apply_to_all: bool = False,
    matching_only: bool = False,
    monthly_rent: Optional[Decimal] = None,
    monthly_quota_units: Optional[int] = None,
    sync_billing: bool = True,
) -> List[Any]:
    """
    Updates subscription tier (and optionally billing rent/quota) for one, a selected few,
    matching-tier, or all organizations cleanly.
    """
    from app.models.organization import Organization
    from app.services import billing_service, tenant_features_service

    clean_tier = (tier_key or "").strip().lower()
    plans = get_plan_config_map()
    if clean_tier not in plans:
        raise ValueError(f"Unknown subscription tier '{tier_key}'.")

    if apply_to_all:
        targets = Organization.query.order_by(Organization.name.asc()).all()
    elif matching_only:
        targets = (
            Organization.query.filter_by(subscription_tier=clean_tier)
            .order_by(Organization.name.asc())
            .all()
        )
    else:
        ids = list(dict.fromkeys(org_ids or []))
        if not ids:
            raise ValueError("Select at least one tenant, or choose All Tenants.")
        targets = (
            Organization.query.filter(Organization.id.in_(ids))
            .order_by(Organization.name.asc())
            .all()
        )

    plan_spec = plans[clean_tier]
    target_rent = (
        Decimal(str(monthly_rent)).quantize(Decimal("0.01"))
        if monthly_rent is not None
        else Decimal(str(plan_spec["monthly_rent"])).quantize(Decimal("0.01"))
    )
    if target_rent < Decimal("0"):
        raise ValueError("Monthly rent cannot be negative.")

    target_quota = (
        max(0, int(monthly_quota_units))
        if monthly_quota_units is not None
        else int(plan_spec["default_monthly_quota_units"])
    )

    updated: List[Organization] = []
    for org in targets:
        if not matching_only:
            org.subscription_tier = clean_tier
            org.features = tenant_features_service.get_tier_features(clean_tier)
            db.session.add(org)
        if sync_billing:
            acct = billing_service.get_or_create_billing_account(org.id)
            acct.monthly_rent = target_rent
            acct.monthly_quota_units = target_quota
            db.session.add(acct)
        updated.append(org)

    db.session.flush()
    return updated
