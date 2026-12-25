"""Sender identity management, Fernet credential encryption, ownership checks, and strict resolution (P16)."""

import base64
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
import secrets
from typing import Any, Dict, List, Optional, Tuple
import uuid

from cryptography.fernet import Fernet, InvalidToken
from flask import current_app
import requests

from app.extensions import db
from app.models.platform_access_log import PlatformAccessLog
from app.models.platform_admin import PlatformAdmin
from app.models.tenant_sender_identity import TenantSenderIdentity
from app.tenancy.scoping import tenant_context

logger = logging.getLogger(__name__)

VALID_CHANNELS = {"email", "sms", "whatsapp"}
VALID_KINDS_BY_CHANNEL = {
    "email": {"email_from"},
    "sms": {"sms_number"},
    "whatsapp": {"whatsapp_phone_id", "whatsapp_waba_id"},
}
VALID_DEFAULT_CATEGORIES = {"transactional", "campaign", "all"}


class SenderIdentityError(Exception):
    """Base error for sender identity validation or resolution."""


def _get_fernet() -> Fernet:
    """Returns a Fernet cipher from CREDENTIAL_ENCRYPTION_KEY or a deterministic SECRET_KEY derivation."""
    raw_key = os.environ.get("CREDENTIAL_ENCRYPTION_KEY", "").strip()
    if raw_key:
        try:
            return Fernet(raw_key.encode("utf-8"))
        except Exception:
            digest = hashlib.sha256(raw_key.encode("utf-8")).digest()
            return Fernet(base64.urlsafe_b64encode(digest))

    secret = ""
    try:
        secret = current_app.config.get("SECRET_KEY", "") or ""
    except RuntimeError:
        secret = os.environ.get("SECRET_KEY", "") or ""
    if not secret:
        secret = "tma-dev-fallback-secret-key"
    digest = hashlib.sha256(f"tma-sender-creds:{secret}".encode("utf-8")).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_credentials(creds: Optional[Dict[str, Any]]) -> Optional[str]:
    """Encrypts a dictionary of provider credentials with Fernet."""
    if not creds:
        return None
    cleaned = {k: v for k, v in creds.items() if v not in (None, "")}
    if not cleaned:
        return None
    payload = json.dumps(cleaned, sort_keys=True).encode("utf-8")
    return _get_fernet().encrypt(payload).decode("utf-8")


def decrypt_credentials(token: Optional[str]) -> Dict[str, Any]:
    """Decrypts stored provider credentials; returns {} if absent or invalid."""
    if not token:
        return {}
    try:
        raw = _get_fernet().decrypt(token.encode("utf-8"))
        data = json.loads(raw.decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except (InvalidToken, ValueError, TypeError) as exc:
        logger.warning("Failed to decrypt sender identity credentials: %s", exc)
        return {}


def _hash_otp(otp: str, identity_id: uuid.UUID) -> str:
    return hashlib.sha256(f"{identity_id}:{otp}".encode("utf-8")).hexdigest()


def check_email_dns(domain: str) -> Dict[str, Any]:
    """Inspects SPF and DKIM TXT records for a sender domain via dnspython."""
    clean_domain = (domain or "").strip().lower()
    if "@" in clean_domain:
        clean_domain = clean_domain.split("@", 1)[1]
    result = {"domain": clean_domain, "spf_present": False, "dkim_present": False, "records": []}
    if not clean_domain:
        return result

    try:
        import dns.resolver
        answers = dns.resolver.resolve(clean_domain, "TXT", lifetime=3.0)
        for rdata in answers:
            txt = "".join(s.decode("utf-8", errors="ignore") for s in rdata.strings)
            result["records"].append(txt)
            if "v=spf1" in txt.lower():
                result["spf_present"] = True

        try:
            dkim_answers = dns.resolver.resolve(f"default._domainkey.{clean_domain}", "TXT", lifetime=3.0)
            for _ in dkim_answers:
                result["dkim_present"] = True
        except Exception:
            pass
    except Exception as exc:
        result["error"] = str(exc)
    return result


def verify_whatsapp_waba(waba_id: str, phone_id: str, access_token: str) -> Dict[str, Any]:
    """Verifies a WhatsApp Business Account / phone ID via Meta Graph API."""
    if not access_token or not (waba_id or phone_id):
        return {"verified": False, "reason": "Missing access_token or WABA/Phone ID"}
    target_id = phone_id or waba_id
    try:
        resp = requests.get(
            f"https://graph.facebook.com/v19.0/{target_id}",
            headers={"Authorization": f"Bearer {access_token}"},
            timeout=5,
        )
        if resp.status_code == 200:
            return {"verified": True, "payload": resp.json()}
        return {"verified": False, "status_code": resp.status_code, "reason": resp.text[:200]}
    except Exception as exc:
        return {"verified": False, "reason": str(exc)}


def request_identity(
    organization_id: uuid.UUID,
    channel: str,
    kind: str,
    value: str,
    credentials: Optional[Dict[str, Any]] = None,
) -> TenantSenderIdentity:
    """Creates a pending TenantSenderIdentity request for an organization."""
    ch = (channel or "").strip().lower()
    kd = (kind or "").strip().lower()
    val = (value or "").strip()

    if ch not in VALID_CHANNELS:
        raise SenderIdentityError(f"Unsupported channel '{channel}'.")
    if kd not in VALID_KINDS_BY_CHANNEL[ch]:
        raise SenderIdentityError(f"Kind '{kind}' is invalid for channel '{ch}'.")
    if not val:
        raise SenderIdentityError("Sender identity value is required.")

    existing = TenantSenderIdentity.query.filter(
        TenantSenderIdentity.channel == ch,
        TenantSenderIdentity.kind == kd,
        TenantSenderIdentity.value == val,
        TenantSenderIdentity.status != "revoked",
        TenantSenderIdentity.organization_id != organization_id,
    ).first()
    if existing:
        raise SenderIdentityError("This sender identity is already claimed by another organization.")

    meta: Dict[str, Any] = {}
    if ch == "email":
        meta["dns_check"] = check_email_dns(val)

    identity = TenantSenderIdentity(
        id=uuid.uuid4(),
        organization_id=organization_id,
        channel=ch,
        kind=kd,
        value=val,
        status="pending",
        credentials_encrypted=encrypt_credentials(credentials),
        verification_metadata=meta or None,
    )
    db.session.add(identity)
    db.session.flush()
    return identity


def send_sms_otp_challenge(identity: TenantSenderIdentity) -> str:
    """Generates and stores an OTP hash for SMS ownership verification (returns raw OTP for test/delivery)."""
    otp = f"{secrets.randbelow(900000) + 100000}"
    identity.verification_token_hash = _hash_otp(otp, identity.id)
    meta = dict(identity.verification_metadata or {})
    meta["otp_issued_at"] = datetime.now(timezone.utc).isoformat()
    identity.verification_metadata = meta
    db.session.flush()
    return otp


def verify_sms_otp_challenge(identity: TenantSenderIdentity, otp_code: str) -> bool:
    """Validates an SMS OTP ownership challenge and records the result in verification_metadata."""
    if not identity.verification_token_hash or not otp_code:
        return False
    expected = _hash_otp(otp_code.strip(), identity.id)
    if not secrets.compare_digest(identity.verification_token_hash, expected):
        return False
    meta = dict(identity.verification_metadata or {})
    meta["otp_verified_at"] = datetime.now(timezone.utc).isoformat()
    identity.verification_metadata = meta
    identity.verification_token_hash = None
    db.session.flush()
    return True


def platform_create_identity(
    organization_id: uuid.UUID,
    platform_admin: PlatformAdmin,
    channel: str,
    kind: str,
    value: str,
    credentials: Optional[Dict[str, Any]] = None,
    verify_immediately: bool = True,
    default_category: Optional[str] = None,
    notes: Optional[str] = None,
) -> TenantSenderIdentity:
    """Allows Platform Admin to directly create (and optionally verify) a TenantSenderIdentity."""
    ch = (channel or "").strip().lower()
    kd = (kind or "").strip().lower()
    val = (value or "").strip()

    if ch not in VALID_CHANNELS:
        raise SenderIdentityError(f"Unsupported channel '{channel}'.")
    if kd not in VALID_KINDS_BY_CHANNEL[ch]:
        raise SenderIdentityError(f"Kind '{kind}' is invalid for channel '{ch}'.")
    if not val:
        raise SenderIdentityError("Sender identity value is required.")

    other_org = TenantSenderIdentity.query.filter(
        TenantSenderIdentity.channel == ch,
        TenantSenderIdentity.kind == kd,
        TenantSenderIdentity.value == val,
        TenantSenderIdentity.status != "revoked",
        TenantSenderIdentity.organization_id != organization_id,
    ).first()
    if other_org:
        raise SenderIdentityError("This sender identity is already claimed by another organization.")

    same_org_dup = TenantSenderIdentity.query.filter(
        TenantSenderIdentity.organization_id == organization_id,
        TenantSenderIdentity.channel == ch,
        TenantSenderIdentity.kind == kd,
        TenantSenderIdentity.value == val,
        TenantSenderIdentity.status != "revoked",
    ).first()
    if same_org_dup:
        raise SenderIdentityError("This sender identity already exists for this organization.")

    meta: Dict[str, Any] = {"created_by_platform_admin": platform_admin.email}
    if ch == "email":
        meta["dns_check"] = check_email_dns(val)
    if notes:
        meta["platform_notes"] = notes.strip()

    now = datetime.now(timezone.utc)
    identity = TenantSenderIdentity(
        id=uuid.uuid4(),
        organization_id=organization_id,
        channel=ch,
        kind=kd,
        value=val,
        status="verified" if verify_immediately else "pending",
        verified_at=now if verify_immediately else None,
        approved_by_platform_admin_id=platform_admin.id if verify_immediately else None,
        credentials_encrypted=encrypt_credentials(credentials),
        verification_metadata=meta,
    )
    db.session.add(identity)
    db.session.flush()

    PlatformAccessLog.record(
        platform_admin_id=platform_admin.id,
        organization_id=organization_id,
        action=f"sender_identity.create:{ch}:{val}",
    )

    if verify_immediately and default_category:
        set_default_identity(identity, category=default_category)

    db.session.flush()
    return identity


def platform_verify_identity(
    identity: TenantSenderIdentity,
    platform_admin: PlatformAdmin,
    notes: Optional[str] = None,
) -> TenantSenderIdentity:
    """Approves and marks a sender identity as verified, recording PlatformAccessLog."""
    identity.status = "verified"
    identity.verified_at = datetime.now(timezone.utc)
    identity.approved_by_platform_admin_id = platform_admin.id
    meta = dict(identity.verification_metadata or {})
    if notes:
        meta["platform_notes"] = notes.strip()
    meta["approved_by"] = platform_admin.email
    identity.verification_metadata = meta

    PlatformAccessLog.record(
        platform_admin_id=platform_admin.id,
        organization_id=identity.organization_id,
        action=f"sender_identity.verify:{identity.channel}:{identity.value}",
    )
    db.session.flush()
    return identity


def platform_revoke_identity(
    identity: TenantSenderIdentity,
    platform_admin: PlatformAdmin,
    reason: Optional[str] = None,
) -> TenantSenderIdentity:
    """Revokes a sender identity and removes its default flags, logging to PlatformAccessLog."""
    identity.status = "revoked"
    identity.is_default = False
    identity.default_category = None
    meta = dict(identity.verification_metadata or {})
    if reason:
        meta["revoked_reason"] = reason.strip()
    identity.verification_metadata = meta

    PlatformAccessLog.record(
        platform_admin_id=platform_admin.id,
        organization_id=identity.organization_id,
        action=f"sender_identity.revoke:{identity.channel}:{identity.value}",
    )
    db.session.flush()
    return identity


def platform_edit_identity(
    identity: TenantSenderIdentity,
    platform_admin: PlatformAdmin,
    value: Optional[str] = None,
    kind: Optional[str] = None,
    credentials: Optional[Dict[str, Any]] = None,
) -> TenantSenderIdentity:
    """Edits a sender identity's value, kind, or encrypted credentials with PlatformAccessLog audit."""
    if kind:
        clean_kind = kind.strip().lower()
        if clean_kind not in VALID_KINDS_BY_CHANNEL.get(identity.channel, set()):
            raise SenderIdentityError(f"Invalid kind '{kind}' for channel '{identity.channel}'.")
        identity.kind = clean_kind
    if value is not None:
        clean_val = value.strip()
        if not clean_val:
            raise SenderIdentityError("Value cannot be empty.")
        identity.value = clean_val
    if credentials is not None:
        existing_creds = decrypt_credentials(identity.credentials_encrypted)
        merged = {**existing_creds, **{k: v for k, v in credentials.items() if v not in (None, "")}}
        identity.credentials_encrypted = encrypt_credentials(merged)

    PlatformAccessLog.record(
        platform_admin_id=platform_admin.id,
        organization_id=identity.organization_id,
        action=f"sender_identity.edit:{identity.channel}:{identity.value}",
    )
    db.session.flush()
    return identity


def platform_reassign_identity(
    identity: TenantSenderIdentity,
    platform_admin: PlatformAdmin,
    target_organization_id: uuid.UUID,
) -> TenantSenderIdentity:
    """Reassigns a sender identity to a different organization and logs both orgs in PlatformAccessLog."""
    previous_org_id = identity.organization_id
    identity.organization_id = target_organization_id
    identity.is_default = False
    identity.default_category = None

    PlatformAccessLog.record(
        platform_admin_id=platform_admin.id,
        organization_id=previous_org_id,
        action=f"sender_identity.reassign_out:{identity.value}->org:{target_organization_id}",
    )
    PlatformAccessLog.record(
        platform_admin_id=platform_admin.id,
        organization_id=target_organization_id,
        action=f"sender_identity.reassign_in:{identity.value}<-org:{previous_org_id}",
    )
    db.session.flush()
    return identity


def set_default_identity(identity: TenantSenderIdentity, category: str = "all") -> TenantSenderIdentity:
    """Marks a verified tenant identity as default for a category ('transactional'|'campaign'|'all')."""
    if identity.status != "verified":
        raise SenderIdentityError("Only verified sender identities can be set as default.")
    cat = (category or "all").strip().lower()
    if cat not in VALID_DEFAULT_CATEGORIES:
        raise SenderIdentityError(f"Invalid default category '{category}'.")

    siblings = TenantSenderIdentity.query.filter_by(
        organization_id=identity.organization_id,
        channel=identity.channel,
    ).all()
    for sib in siblings:
        if sib.id == identity.id:
            continue
        if cat == "all" or sib.default_category == cat or sib.default_category == "all":
            sib.is_default = False
            if sib.default_category == cat:
                sib.default_category = None

    identity.is_default = True
    identity.default_category = cat
    db.session.flush()
    return identity


def resolve_verified_sender(
    organization_id: Optional[uuid.UUID],
    channel: str,
    category: str = "transactional",
) -> Optional[Tuple[TenantSenderIdentity, Dict[str, Any]]]:
    """
    Resolves a verified TenantSenderIdentity for (organization_id, channel).
    Returns (identity, decrypted_credentials) or None if no verified identity exists.
    Never falls back to another tenant or global platform defaults.
    """
    if not organization_id:
        return None
    ch = (channel or "").strip().lower()
    cat = (category or "transactional").strip().lower()
    mapped_cat = "campaign" if cat == "marketing" else cat

    with tenant_context(organization_id):
        verified: List[TenantSenderIdentity] = (
            TenantSenderIdentity.query.filter_by(
                organization_id=organization_id,
                channel=ch,
                status="verified",
            )
            .order_by(TenantSenderIdentity.is_default.desc(), TenantSenderIdentity.created_at.asc())
            .all()
        )
        if not verified:
            return None

        # Priority: exact category match -> 'all' default -> is_default -> oldest verified
        for ident in verified:
            if ident.default_category == mapped_cat:
                return ident, decrypt_credentials(ident.credentials_encrypted)
        for ident in verified:
            if ident.default_category == "all" and ident.is_default:
                return ident, decrypt_credentials(ident.credentials_encrypted)
        for ident in verified:
            if ident.is_default:
                return ident, decrypt_credentials(ident.credentials_encrypted)
        chosen = verified[0]
        return chosen, decrypt_credentials(chosen.credentials_encrypted)
