"""
Versioned Policy & PolicyAcceptance service (Milestone P17).
Handles resolution (tenant override -> platform default -> starter copy),
publishing new policy versions, policy footers, and recording PolicyAcceptance.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
import uuid

from app.extensions import db
from app.models.policy import POLICY_TYPES, Policy, PolicyAcceptance


STARTER_POLICIES: Dict[str, Dict[str, str]] = {
    "terms": {
        "title": "Terms & Conditions",
        "body": (
            "By creating an account or booking a trek expedition, you agree to abide by guide "
            "instructions, safety briefings, accurate health disclosures, and booking terms."
        ),
    },
    "privacy": {
        "title": "Privacy Policy",
        "body": (
            "We collect only the personal, emergency-contact, and billing details required to "
            "operate your trek bookings, issue GST invoices, and send consented updates."
        ),
    },
    "refund": {
        "title": "Refund Policy",
        "body": (
            "Approved refunds for eligible cancellations or operator-cancelled departures are "
            "processed back to the original payment method within 5-7 business days."
        ),
    },
    "cancellation": {
        "title": "Cancellation Policy",
        "body": (
            "Cancellation windows and tier percentages depend on days remaining prior to the "
            "scheduled trek departure. Waitlist offers expire within the configured window."
        ),
    },
    "safety_waiver": {
        "title": "Mountain Safety & Liability Waiver",
        "body": (
            "High-altitude trekking carries inherent weather and terrain risks. Participants must "
            "disclose relevant medical conditions and follow expedition lead decisions."
        ),
    },
}


class StarterPolicyFallback:
    """In-memory starter representation when no Policy row is stored yet."""

    def __init__(self, policy_type: str, organization_id: Optional[uuid.UUID] = None):
        meta = STARTER_POLICIES[policy_type]
        self.id = None
        self.organization_id = organization_id
        self.policy_type = policy_type
        self.title = meta["title"]
        self.body = meta["body"]
        self.version = 1
        self.is_active = True
        self.published_at = datetime.now(timezone.utc)
        self.is_platform_default = True


def _validate_policy_type(policy_type: str) -> str:
    pt = (policy_type or "").strip().lower()
    if pt not in POLICY_TYPES:
        raise ValueError(f"Unsupported policy_type: {policy_type}")
    return pt


def resolve_policy(org_id: Optional[uuid.UUID], policy_type: str) -> Any:
    """
    Resolves active policy:
    1. Tenant override (organization_id == org_id)
    2. Platform default (organization_id IS NULL)
    3. Built-in STARTER_POLICIES fallback
    """
    pt = _validate_policy_type(policy_type)

    if org_id is not None:
        tenant_row = (
            Policy.query.filter_by(organization_id=org_id, policy_type=pt, is_active=True)
            .order_by(Policy.version.desc())
            .first()
        )
        if tenant_row is not None:
            return tenant_row

    platform_row = (
        Policy.query.filter(
            Policy.organization_id.is_(None),
            Policy.policy_type == pt,
            Policy.is_active.is_(True),
        )
        .order_by(Policy.version.desc())
        .first()
    )
    if platform_row is not None:
        return platform_row

    return StarterPolicyFallback(pt)


def list_policy_history(
    org_id: Optional[uuid.UUID],
    policy_type: Optional[str] = None,
) -> List[Policy]:
    """Returns all immutable saved versions for a scope (newest first). Versions are never deleted."""
    if org_id is None:
        q = Policy.query.filter(Policy.organization_id.is_(None))
    else:
        q = Policy.query.filter_by(organization_id=org_id)
    if policy_type:
        q = q.filter_by(policy_type=_validate_policy_type(policy_type))
    return q.order_by(Policy.policy_type.asc(), Policy.version.desc()).all()


def list_resolved_policies(org_id: Optional[uuid.UUID]) -> List[Dict[str, Any]]:
    """Returns summary cards and non-destructive version history for all 5 canonical policy types."""
    all_history = list_policy_history(org_id)
    history_by_type: Dict[str, List[Policy]] = {pt: [] for pt in POLICY_TYPES}
    for row in all_history:
        history_by_type.setdefault(row.policy_type, []).append(row)

    results: List[Dict[str, Any]] = []
    for pt in POLICY_TYPES:
        resolved = resolve_policy(org_id, pt)
        source = "starter"
        if getattr(resolved, "id", None) is not None:
            source = "tenant_override" if getattr(resolved, "organization_id", None) else "platform_default"
        results.append(
            {
                "policy_type": pt,
                "policy": resolved,
                "source": source,
                "version": resolved.version,
                "history": history_by_type.get(pt, []),
            }
        )
    return results


def publish_policy(
    org_id: Optional[uuid.UUID],
    policy_type: str,
    title: str,
    body: str,
) -> Policy:
    """Publishes a new monotonically versioned Policy (tenant override or platform default)."""
    pt = _validate_policy_type(policy_type)
    clean_title = (title or "").strip() or STARTER_POLICIES[pt]["title"]
    clean_body = (body or "").strip()
    if not clean_body:
        raise ValueError("Policy body cannot be empty.")

    if org_id is None:
        existing_rows = (
            Policy.query.filter(Policy.organization_id.is_(None), Policy.policy_type == pt)
            .order_by(Policy.version.desc())
            .all()
        )
    else:
        existing_rows = (
            Policy.query.filter_by(organization_id=org_id, policy_type=pt)
            .order_by(Policy.version.desc())
            .all()
        )

    next_version = (existing_rows[0].version + 1) if existing_rows else 1
    for prev in existing_rows:
        if prev.is_active:
            prev.is_active = False

    now = datetime.now(timezone.utc)
    policy = Policy(
        organization_id=org_id,
        policy_type=pt,
        title=clean_title,
        body=clean_body,
        version=next_version,
        is_active=True,
        published_at=now,
    )
    db.session.add(policy)
    db.session.flush()
    return policy


def restore_policy_version(
    org_id: Optional[uuid.UUID],
    policy_id: uuid.UUID,
) -> Policy:
    """
    Restores an older saved policy version as a brand-new monotonic version v(N+1).
    Existing historical versions are preserved untouched and never deleted.
    """
    if org_id is None:
        target = Policy.query.filter(
            Policy.id == policy_id,
            Policy.organization_id.is_(None),
        ).first()
    else:
        target = Policy.query.filter_by(id=policy_id, organization_id=org_id).first()

    if target is None:
        raise ValueError("Policy version not found for this organization.")

    return publish_policy(org_id, target.policy_type, target.title, target.body)


def revert_to_platform_default(
    org_id: uuid.UUID,
    policy_type: str,
) -> int:
    """
    Deactivates active tenant-override versions so the tenant inherits the Platform Default
    without deleting any previously saved tenant policy versions.
    """
    if org_id is None:
        raise ValueError("Cannot revert global platform default policies.")
    pt = _validate_policy_type(policy_type)
    active_rows = Policy.query.filter_by(
        organization_id=org_id,
        policy_type=pt,
        is_active=True,
    ).all()
    for row in active_rows:
        row.is_active = False
    db.session.flush()
    return len(active_rows)


def record_acceptance(
    user: Any,
    policy_type: str,
    org_id: Optional[uuid.UUID] = None,
    source: str = "registration",
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> PolicyAcceptance:
    """Records a PolicyAcceptance ledger row against the currently active resolved policy."""
    pt = _validate_policy_type(policy_type)
    target_org_id = org_id or getattr(user, "organization_id", None)
    resolved = resolve_policy(target_org_id, pt)
    now = datetime.now(timezone.utc)

    acceptance = PolicyAcceptance(
        organization_id=target_org_id,
        user_id=user.id,
        policy_id=getattr(resolved, "id", None),
        policy_type=pt,
        policy_version=int(getattr(resolved, "version", 1) or 1),
        accepted_at=now,
        ip_address=(ip_address or "")[:64] or None,
        user_agent=(user_agent or "")[:255] or None,
        source=(source or "registration")[:64],
    )
    db.session.add(acceptance)
    if pt == "terms":
        user.terms_accepted_at = now
    db.session.flush()
    return acceptance


def ensure_platform_default_policies() -> int:
    """Idempotently seeds platform default policies (organization_id = NULL)."""
    created = 0
    for pt in POLICY_TYPES:
        existing = Policy.query.filter(
            Policy.organization_id.is_(None),
            Policy.policy_type == pt,
        ).first()
        if existing is None:
            meta = STARTER_POLICIES[pt]
            publish_policy(None, pt, meta["title"], meta["body"])
            created += 1
    if created:
        db.session.commit()
    return created


def get_policy_footer_links(org_id: Optional[uuid.UUID]) -> List[Dict[str, Any]]:
    """Returns structured policy footer metadata for templates and transactional/marketing emails."""
    footer_types = ("terms", "privacy", "refund", "cancellation")
    links: List[Dict[str, Any]] = []
    for pt in footer_types:
        pol = resolve_policy(org_id, pt)
        links.append(
            {
                "policy_type": pt,
                "title": pol.title,
                "version": pol.version,
                "path": f"/policies/{pt}",
            }
        )
    return links
