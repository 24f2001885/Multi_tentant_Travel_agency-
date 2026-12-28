"""
Role/capability logic + the protected-capability list (TDR v2 §4.2, §6; PDR v2 §5.3, §11).
Framework-agnostic.
"""

from datetime import datetime, timezone
import json
from typing import Any, Dict, List, Optional, Set
import uuid

import sqlalchemy as sa
from sqlalchemy import func

from app.extensions import db
from app.models.capability import Capability
from app.models.organization import Organization
from app.models.role import Role, role_capabilities
from app.models.staff_profile import StaffProfile
from app.models.audit_log import AuditLog
from app.tenancy.scoping import tenant_bypass


# 1. Module constant PROTECTED_CAPABILITY_KEYS (code-level, NOT read from the DB)
PROTECTED_CAPABILITY_KEYS: Set[str] = {
    "settings.org.edit",
    "payments.payout.configure",
    "manual_booking.toggle",
    "manual_booking.sign_off",
    "roles.manage",
    "org.delete",
}

# 2. Module constant CAPABILITY_CATALOG (single source for the menu)
CAPABILITY_CATALOG: List[tuple[str, str, bool]] = [
    # Non-protected staff capabilities
    ("treks.manage_assigned", "Manage assigned treks, batches, and slot availability", False),
    ("itinerary.use_templates", "Apply curated and purchased itinerary templates to treks", False),
    ("participants.view", "View trekker rosters, participant medical notes, and emergency contacts", False),
    ("payments.view_assigned", "View payment and transaction statuses on assigned treks", False),
    ("tickets.view", "View incoming customer query and problem tickets", False),
    ("tickets.respond", "Respond to support tickets and change ticket status", False),
    ("reports.view", "View trek completion reports, analytics, and participant summaries", False),
    ("bookings.manual_create", "Create offline/manual bookings for customers", False),
    ("bookings.force_cancel", "Force-cancel bookings on assigned treks with operational reason", False),
    ("treks.create", "Originate new treks pending admin approval", False),
    ("treks.edit_content", "Edit itinerary and media content on created or assigned treks", False),
    ("departures.mark_attendance", "Mark trekker attendance on departure day during admin-permitted windows", False),
    ("campaigns.compose", "Compose and send targeted communication campaigns", False),
    # Protected tenant-admin capabilities (for catalog listing/documentation only; enforcement NEVER reads DB)
    ("settings.org.edit", "Edit organization profile, branding, colors, and legal terms", True),
    ("payments.payout.configure", "Configure payout bank accounts and Razorpay Route linkage", True),
    ("manual_booking.toggle", "Enable or disable manual and offline booking intake", True),
    ("manual_booking.sign_off", "Review, sign off, and confirm manual bookings", True),
    ("roles.manage", "Create, edit, and delete staff roles and capability mappings", True),
    ("org.delete", "Initiate tenant deletion and full organization data purge", True),
]

CAPABILITY_GROUP_ORDER: List[str] = [
    "Treks",
    "Bookings",
    "Money",
    "Support",
    "Messaging",
    "Settings",
    "Staff",
]

CAPABILITY_METADATA: Dict[str, Dict[str, str]] = {
    "treks.manage_assigned": {
        "label": "Manage assigned treks",
        "group": "Treks",
        "description": "Manage assigned treks, batches, and slot availability.",
    },
    "itinerary.use_templates": {
        "label": "Use itinerary templates",
        "group": "Treks",
        "description": "Apply curated and purchased itinerary templates or request custom templates.",
    },
    "treks.create": {
        "label": "Create new treks",
        "group": "Treks",
        "description": "Originate new treks that land in pending status for Admin approval.",
    },
    "treks.edit_content": {
        "label": "Edit trek itineraries & media",
        "group": "Treks",
        "description": "Edit itinerary days, display layouts, and photo galleries on created or assigned treks.",
    },
    "departures.mark_attendance": {
        "label": "Mark departure attendance",
        "group": "Treks",
        "description": "Check in attendees as Present or Absent during Agency Admin permitted departure-day windows.",
    },
    "participants.view": {
        "label": "View participant rosters",
        "group": "Bookings",
        "description": "View trekker rosters, participant details, and emergency contacts.",
    },
    "bookings.manual_create": {
        "label": "Create manual/offline bookings",
        "group": "Bookings",
        "description": "Create offline or manual bookings for customers awaiting Tenant Admin sign-off.",
    },
    "bookings.force_cancel": {
        "label": "Force-cancel bookings",
        "group": "Bookings",
        "description": "Force-cancel bookings on assigned treks with an apology notice and full refund.",
    },
    "payments.view_assigned": {
        "label": "View assigned trek payments",
        "group": "Money",
        "description": "View payment and transaction statuses for assigned treks.",
    },
    "reports.view": {
        "label": "View reports & analytics",
        "group": "Money",
        "description": "View trek completion reports, financial summaries, and charts.",
    },
    "tickets.view": {
        "label": "View support tickets",
        "group": "Support",
        "description": "View incoming customer problem tickets on assigned treks.",
    },
    "tickets.respond": {
        "label": "Reply to support tickets",
        "group": "Support",
        "description": "Post replies into multi-turn support ticket threads.",
    },
    "campaigns.compose": {
        "label": "Compose & send campaigns",
        "group": "Messaging",
        "description": "Draft, test-send, and launch consent-filtered communication campaigns.",
    },
    "settings.org.edit": {
        "label": "Edit organization settings",
        "group": "Settings",
        "description": "Edit organization branding, domain settings, and legal text (Tenant Admin only).",
    },
    "payments.payout.configure": {
        "label": "Configure payout & Razorpay Route",
        "group": "Money",
        "description": "Configure payout accounts and split-settlement linkage (Tenant Admin only).",
    },
    "manual_booking.toggle": {
        "label": "Toggle manual booking intake",
        "group": "Bookings",
        "description": "Enable or disable manual/offline booking for the organization (Tenant Admin only).",
    },
    "manual_booking.sign_off": {
        "label": "Sign off manual bookings",
        "group": "Bookings",
        "description": "Approve and confirm pending manual/offline bookings (Tenant Admin only).",
    },
    "roles.manage": {
        "label": "Manage staff roles & permissions",
        "group": "Staff",
        "description": "Create, edit, delete, and assign staff roles (Tenant Admin only).",
    },
    "org.delete": {
        "label": "Delete organization",
        "group": "Settings",
        "description": "Deactivate or permanently purge the organization (Tenant Admin only).",
    },
}


def describe_capability(key: str, fallback_desc: str = "") -> Dict[str, str]:
    """Returns human-readable metadata (key, label, group, description) for a capability key."""
    meta = CAPABILITY_METADATA.get(key)
    if meta:
        return {
            "key": key,
            "label": meta["label"],
            "group": meta["group"],
            "description": meta["description"],
        }
    pretty = key.replace(".", " ").replace("_", " ").title()
    return {
        "key": key,
        "label": pretty,
        "group": "General",
        "description": fallback_desc or f"Access to {pretty}.",
    }


def get_grouped_capabilities(include_protected: bool = False) -> List[tuple[str, List[Dict[str, Any]]]]:
    """Returns capabilities grouped by functional area for UI rendering."""
    groups: Dict[str, List[Dict[str, Any]]] = {}
    for key, desc, is_prot in CAPABILITY_CATALOG:
        if not include_protected and is_prot:
            continue
        info = describe_capability(key, desc)
        info["is_protected"] = is_prot
        groups.setdefault(info["group"], []).append(info)

    ordered: List[tuple[str, List[Dict[str, Any]]]] = []
    for g_name in CAPABILITY_GROUP_ORDER:
        if g_name in groups:
            ordered.append((g_name, groups.pop(g_name)))
    for g_name in sorted(groups.keys()):
        ordered.append((g_name, groups[g_name]))
    return ordered


def get_role_summary(role: Role) -> Dict[str, Any]:
    """Builds a plain-English summary of what a Role can and cannot do."""
    granted_keys = {c.key for c in (role.capabilities or [])}
    grouped: List[tuple[str, List[Dict[str, str]]]] = []
    for group_name, items in get_grouped_capabilities(include_protected=False):
        matched = [item for item in items if item["key"] in granted_keys]
        if matched:
            grouped.append((group_name, matched))

    restricted = [
        describe_capability(k)
        for k in sorted(PROTECTED_CAPABILITY_KEYS)
    ]
    return {
        "grouped_permissions": grouped,
        "total_granted": len(granted_keys),
        "protected_boundaries": restricted,
    }


def get_user_permissions_summary(user: Any) -> Dict[str, Any]:
    """Returns plain-English grouped capabilities for a Staff user's profile."""
    if not user:
        return {"role_name": None, "grouped_permissions": [], "total_granted": 0}

    role = None
    if getattr(user, "staff_profile", None):
        role = user.staff_profile.role

    if role is not None:
        summary = get_role_summary(role)
        summary["role_name"] = role.name
        return summary

    # Fallback if temporary test capabilities or session snapshot are set
    keys = set(getattr(user, "_temp_capabilities", None) or [])
    grouped: List[tuple[str, List[Dict[str, str]]]] = []
    for group_name, items in get_grouped_capabilities(include_protected=False):
        matched = [item for item in items if item["key"] in keys]
        if matched:
            grouped.append((group_name, matched))
    return {
        "role_name": None,
        "grouped_permissions": grouped,
        "total_granted": len(keys),
    }


class ProtectedCapabilityError(Exception):
    """Raised when attempting to assign or manipulate a protected capability on a role."""
    pass


class UnknownCapabilityError(Exception):
    """Raised when attempting to assign a capability not found in the global catalog."""
    pass


class RoleInUseError(Exception):
    """Raised when attempting to delete a role that is assigned to active staff."""
    pass


def seed_catalog() -> int:
    """
    Idempotent upsert of the global capability catalog.
    Never deletes existing rows.
    """
    count = 0
    with tenant_bypass():
        for key, description, is_protected in CAPABILITY_CATALOG:
            meta = describe_capability(key, description)
            cap = Capability.query.filter_by(key=key).first()
            if not cap:
                cap = Capability(
                    key=key,
                    label=meta["label"],
                    group=meta["group"],
                    description=meta["description"],
                    is_protected=is_protected,
                )
                db.session.add(cap)
                count += 1
            else:
                cap.label = meta["label"]
                cap.group = meta["group"]
                cap.description = meta["description"]
                cap.is_protected = is_protected
        db.session.commit()
    return count


def seed_starter_roles(org: Organization) -> List[Role]:
    """
    Creates starter template roles for the given organization:
    - Finance: payments.view_assigned, reports.view
    - Support: tickets.view, tickets.respond, participants.view
    - Trek Coordinator: all six non-protected capabilities
    Idempotent per (org.id, name).
    """
    starter_definitions = [
        (
            "Finance",
            ["payments.view_assigned", "reports.view"],
        ),
        (
            "Support",
            ["tickets.view", "tickets.respond", "participants.view"],
        ),
        (
            "Trek Coordinator",
            [
                "treks.manage_assigned",
                "treks.edit_content",
                "participants.view",
                "payments.view_assigned",
                "tickets.view",
                "tickets.respond",
                "reports.view",
            ],
        ),
    ]

    roles_created = []
    with tenant_bypass():
        for role_name, cap_keys in starter_definitions:
            existing = Role.query.filter_by(organization_id=org.id, name=role_name).first()
            if not existing:
                caps = Capability.query.filter(Capability.key.in_(cap_keys)).all()
                role = Role(
                    organization_id=org.id,
                    name=role_name,
                    is_starter_template=True,
                )
                role.capabilities = caps
                db.session.add(role)
                roles_created.append(role)
        db.session.commit()
    return roles_created


def create_role(
    actor: Any,
    org: Organization,
    name: str,
    capability_keys: List[str],
) -> Role:
    """
    Creates a new custom role within the organization.
    Rejects any protected capability keys against PROTECTED_CAPABILITY_KEYS.
    Writes AuditLog entries for creation and each capability grant.
    Does NOT commit — caller manages transaction.
    """
    role_name = (name or "").strip()
    if not role_name:
        raise ValueError("Role name cannot be empty.")

    # Check for duplicate name in org
    existing = Role.query.filter_by(organization_id=org.id, name=role_name).first()
    if existing:
        raise ValueError(f"A role named '{role_name}' already exists in this organization.")

    # Verify protected keys against CODE constant
    for k in capability_keys:
        if k in PROTECTED_CAPABILITY_KEYS:
            raise ProtectedCapabilityError(
                f"Capability '{k}' is protected and cannot be assigned to roles."
            )

    # Resolve capability models
    caps = []
    if capability_keys:
        caps = Capability.query.filter(Capability.key.in_(capability_keys)).all()
        found_keys = {c.key for c in caps}
        missing = set(capability_keys) - found_keys
        if missing:
            raise UnknownCapabilityError(f"Unknown capabilities: {', '.join(sorted(missing))}")

    role = Role(
        organization_id=org.id,
        name=role_name,
        is_starter_template=False,
    )
    role.capabilities = caps
    db.session.add(role)

    # Audit logging
    log_create = AuditLog.record(
        actor_id=actor.id,
        action="role.create",
        target_type="role",
        target_id=0,
        details=json.dumps({"name": role_name, "capabilities": capability_keys}),
    )
    log_create.organization_id = org.id
    db.session.add(log_create)

    for k in capability_keys:
        log_grant = AuditLog.record(
            actor_id=actor.id,
            action="role.capability_grant",
            target_type="role",
            target_id=0,
            details=json.dumps({"role_name": role_name, "capability": k}),
        )
        log_grant.organization_id = org.id
        db.session.add(log_grant)

    return role


def update_role(
    actor: Any,
    org: Organization,
    role: Role,
    name: str,
    capability_keys: List[str],
) -> Role:
    """
    Updates role name and capability list.
    Rejects protected keys.
    Audits role.update as well as role.capability_grant and role.capability_revoke diffs.
    Does NOT commit.
    """
    if role.organization_id != org.id:
        raise ValueError("Role does not belong to this organization.")

    role_name = (name or "").strip()
    if not role_name:
        raise ValueError("Role name cannot be empty.")

    if role_name != role.name:
        existing = Role.query.filter_by(organization_id=org.id, name=role_name).first()
        if existing and existing.id != role.id:
            raise ValueError(f"A role named '{role_name}' already exists in this organization.")

    # Validate against protected constant
    for k in capability_keys:
        if k in PROTECTED_CAPABILITY_KEYS:
            raise ProtectedCapabilityError(
                f"Capability '{k}' is protected and cannot be assigned to roles."
            )

    caps = []
    if capability_keys:
        caps = Capability.query.filter(Capability.key.in_(capability_keys)).all()
        found_keys = {c.key for c in caps}
        missing = set(capability_keys) - found_keys
        if missing:
            raise UnknownCapabilityError(f"Unknown capabilities: {', '.join(sorted(missing))}")

    old_keys = {c.key for c in role.capabilities}
    new_keys = set(capability_keys)

    added = new_keys - old_keys
    removed = old_keys - new_keys

    role.name = role_name
    role.capabilities = caps

    log_update = AuditLog.record(
        actor_id=actor.id,
        action="role.update",
        target_type="role",
        target_id=0,
        details=json.dumps({
            "name": role_name,
            "added": sorted(added),
            "removed": sorted(removed),
        }),
    )
    log_update.organization_id = org.id
    db.session.add(log_update)

    for k in sorted(added):
        grant_log = AuditLog.record(
            actor_id=actor.id,
            action="role.capability_grant",
            target_type="role",
            target_id=0,
            details=json.dumps({"role_name": role_name, "capability": k}),
        )
        grant_log.organization_id = org.id
        db.session.add(grant_log)

    for k in sorted(removed):
        revoke_log = AuditLog.record(
            actor_id=actor.id,
            action="role.capability_revoke",
            target_type="role",
            target_id=0,
            details=json.dumps({"role_name": role_name, "capability": k}),
        )
        revoke_log.organization_id = org.id
        db.session.add(revoke_log)

    return role


def delete_role(actor: Any, org: Organization, role: Role) -> None:
    """
    Deletes a custom role. Rejected while any StaffProfile holds the role.
    Does NOT commit.
    """
    if role.organization_id != org.id:
        raise ValueError("Role does not belong to this organization.")

    # Check if assigned to any staff profile
    in_use = StaffProfile.query.filter_by(role_id=role.id).first()
    if in_use:
        raise RoleInUseError("Cannot delete role while staff members are assigned to it.")

    log_del = AuditLog.record(
        actor_id=actor.id,
        action="role.delete",
        target_type="role",
        target_id=0,
        details=json.dumps({"role_id": str(role.id), "name": role.name}),
    )
    log_del.organization_id = org.id
    db.session.add(log_del)

    db.session.delete(role)


def assign_role(actor: Any, staff_profile: StaffProfile, role: Role) -> StaffProfile:
    """
    Assigns a role to a staff member.
    The role and staff member must belong to the exact same organization.
    Audits role.assign. Does NOT commit.
    """
    if staff_profile.organization_id != role.organization_id:
        raise ValueError("Cannot assign a role from another organization.")

    staff_profile.role_id = role.id

    log_assign = AuditLog.record(
        actor_id=actor.id,
        action="role.assign",
        target_type="staff_profile",
        target_id=staff_profile.id,
        details=json.dumps({"role_id": str(role.id), "role_name": role.name}),
    )
    log_assign.organization_id = staff_profile.organization_id
    db.session.add(log_assign)

    return staff_profile


def get_capability_keys(user: Any) -> List[str]:
    """
    Returns list of capability keys for the user at login time for session snapshot.
    For staff users, returns keys of their assigned role (empty list if no role).
    Empty list for any other role.
    """
    if not user or not getattr(user, "is_authenticated", False):
        return []

    if getattr(user, "role", None) != "staff":
        return []

    staff_prof = getattr(user, "staff_profile", None)
    if not staff_prof or not staff_prof.role:
        return []

    return [c.key for c in staff_prof.role.capabilities]


def backfill_staff_roles() -> int:
    """
    For every organization, approved staff with role_id NULL get the 'Trek Coordinator' role.
    Writes AuditLog entries with details 'legacy backfill'.
    Idempotent.
    """
    backfill_count = 0
    with tenant_bypass():
        orgs = Organization.query.all()
        for org in orgs:
            # Find or seed Trek Coordinator role
            trek_coord = Role.query.filter_by(
                organization_id=org.id,
                name="Trek Coordinator",
            ).first()

            if not trek_coord:
                seed_starter_roles(org)
                trek_coord = Role.query.filter_by(
                    organization_id=org.id,
                    name="Trek Coordinator",
                ).first()

            if not trek_coord:
                continue

            staff_list = StaffProfile.query.filter_by(
                organization_id=org.id,
                approval_status="approved",
                role_id=None,
            ).all()

            for staff in staff_list:
                staff.role_id = trek_coord.id
                backfill_count += 1

                # Actor is tenant admin if available, or staff's user_id
                actor_id = org.tenant_admin_user_id or staff.user_id
                log_entry = AuditLog.record(
                    actor_id=actor_id,
                    action="role.assign",
                    target_type="staff_profile",
                    target_id=staff.id,
                    details="legacy backfill",
                )
                log_entry.organization_id = org.id
                db.session.add(log_entry)

        db.session.commit()
    return backfill_count
