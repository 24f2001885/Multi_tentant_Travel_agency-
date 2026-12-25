"""
DB-Driven Platform Settings & Subscription Plan Config Service.
Ensures pricing, quotas, GST rates, commission rates, due days, and upload limits
are read from and dynamically editable in PostgreSQL instead of hardcoded constants.
"""

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import os
from typing import Any, Dict, List, Optional

from app.extensions import db
from app.models.billing import PlatformSetting, SubscriptionPlanConfig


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


def get_setting_str(key: str, default: str = "") -> str:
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


def get_setting_decimal(key: str, default: Decimal = Decimal("0.00")) -> Decimal:
    raw = get_setting_str(key, "").strip()
    if not raw:
        return default
    try:
        return Decimal(raw)
    except (InvalidOperation, ValueError):
        return default


def get_setting_int(key: str, default: int = 0) -> int:
    raw = get_setting_str(key, "").strip()
    if not raw:
        return default
    try:
        return int(Decimal(raw))
    except (InvalidOperation, ValueError):
        return default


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
    if row is None:
        row = PlatformSetting(
            key=key[:80],
            value=clean_val[:255],
            value_type=value_type[:24],
            description=description,
        )
        db.session.add(row)
    else:
        if row.value_type == "decimal" and clean_val != "":
            val_dec = Decimal(clean_val)
            if val_dec < Decimal("0"):
                raise ValueError(f"Setting '{key}' cannot be negative.")
        elif row.value_type == "int" and clean_val != "":
            val_int = int(clean_val)
            if val_int < 0:
                raise ValueError(f"Setting '{key}' cannot be negative.")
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


def get_env_or_db_decimal_str(env_key: str, db_key: str, default: str = "") -> str:
    env_val = os.environ.get(env_key, "").strip()
    if env_val:
        return env_val
    db_val = get_setting_str(db_key, "").strip()
    return db_val or default
