#!/usr/bin/env bash
###############################################################################
# P16.sh — v2.1 MILESTONE 16: Tenant Sender Identities & Credential Isolation
# TMA Platform — Multi-Tenant Trekking Management SaaS
#
# Covers (Master Project Blueprint v2.1 §3, phase P16):
#   - TenantSenderIdentity model (email_from, sms_number, whatsapp_phone_id,
#     whatsapp_waba_id; pending/verified/revoked; category defaults; encrypted creds)
#   - Platform Admin verification/edit/revoke/reassign + PlatformAccessLog
#   - Tenant Admin identity request & category-default UI (/admin/sender-identities)
#   - Strict dispatch() enforcement: block sending without verified tenant identity
#   - Cross-tenant isolation tests for TenantSenderIdentity
#
# Depends on: P15
###############################################################################

set -euo pipefail

BRANCH_NAME="phase/P16-sender-identities"

mkdir -p ./app/models ./app/services ./app/admin ./app/platform ./app/templates/admin ./app/templates/platform ./tests/unit ./tests/integration ./migrations/versions

echo "STEP 1: Git branch setup ($BRANCH_NAME)..."
if git show-ref --verify --quiet "refs/heads/$BRANCH_NAME"; then
  git checkout "$BRANCH_NAME"
else
  git checkout -b "$BRANCH_NAME"
fi

echo "STEP 2: Seeding P16 placeholder files..."

cat << 'EOF' > app/models/tenant_sender_identity.py
"""
FILE PURPOSE: TenantSenderIdentity model storing per-tenant verified sender IDs and encrypted provider credentials.
PROMPT FOR LLM IMPLEMENTATION:
1. Inherit TenantScopedMixin and db.Model; __tablename__ = "tenant_sender_identities".
2. Columns: id (UUID PK), organization_id (via TenantScopedMixin), channel ('email'|'sms'|'whatsapp'),
   kind ('email_from'|'sms_number'|'whatsapp_phone_id'|'whatsapp_waba_id'), value (String 255),
   status ('pending'|'verified'|'revoked'), default_category ('transactional'|'campaign'|'all' nullable),
   is_default (Boolean), credentials_encrypted (Text nullable), verification_token_hash (String 128 nullable),
   verification_metadata (JSON nullable), verified_at (DateTime tz), approved_by_platform_admin_id (UUID FK nullable),
   created_at (DateTime tz).
3. Add CheckConstraints for channel, kind, status, default_category.
OFFLINE DOCKER TEST CASES:
- TenantSenderIdentity is auto-discovered as tenant-scoped and enforces organization isolation.
"""
EOF

cat << 'EOF' > app/services/sender_identity_service.py
"""
FILE PURPOSE: Encryption, ownership checks, Platform Admin governance, and strict sender resolution for TenantSenderIdentity.
PROMPT FOR LLM IMPLEMENTATION:
1. Implement Fernet encryption/decryption for per-tenant Meta/Twilio/SMTP credentials keyed via CREDENTIAL_ENCRYPTION_KEY (or deterministic dev/test derivation from SECRET_KEY).
2. Implement request_identity(), verify_identity(), revoke_identity(), edit_identity(), reassign_identity(), set_default_identity().
3. Implement ownership check helpers: send_sms_otp_challenge / verify_sms_otp_challenge, check_email_dns (SPF/DKIM via dnspython with offline mock seam), verify_whatsapp_waba (Meta Graph API seam).
4. Record every Platform Admin action on sender identities to PlatformAccessLog in the same transaction.
5. Implement resolve_verified_sender(org_id, channel, category) returning (identity, decrypted_creds) or None (strictly no global fallback).
OFFLINE DOCKER TEST CASES:
- Credentials round-trip through encrypt/decrypt and are never returned in plain text on model repr.
- resolve_verified_sender returns None for pending or revoked identities and never leaks tenant B's identity to tenant A.
"""
EOF

cat << 'EOF' > app/admin/sender_identity_routes.py
"""
FILE PURPOSE: Tenant Admin routes to request sender identities, run OTP/DNS verification helpers, and select category defaults.
PROMPT FOR LLM IMPLEMENTATION:
1. Mount /admin/sender-identities (GET/POST request), /admin/sender-identities/<uuid:id>/default (POST), and /admin/sender-identities/<uuid:id>/verify-otp (POST).
2. Gate with @login_required, @role_required("admin"), @protected_capability_required.
3. Scope strictly to g.organization_id so cross-tenant IDs return 404.
OFFLINE DOCKER TEST CASES:
- Tenant Admin can request an identity (starts pending) and set default category on a verified identity.
- Tenant A cannot view or modify Tenant B's sender identity (404).
"""
EOF

cat << 'EOF' > app/templates/admin/sender_identities.html
<!--
FILE PURPOSE: Tenant Admin Sender Identities & Category Defaults management UI.
PROMPT FOR LLM IMPLEMENTATION:
1. Extend shared/base.html with shared/sidebar_admin.html.
2. List tenant sender identities with status badges (pending/verified/revoked), kind, value, and default category selector.
3. Include form to request a new sender identity (channel, kind, value, optional per-tenant credentials).
OFFLINE DOCKER TEST CASES:
- Renders cleanly on GET /admin/sender-identities for Tenant Admin.
-->
EOF

cat << 'EOF' > app/templates/platform/sender_identities.html
<!--
FILE PURPOSE: Platform Admin Sender Identities Control Plane UI.
PROMPT FOR LLM IMPLEMENTATION:
1. Extend platform/base_platform.html.
2. Display all tenant sender identities across organizations with Verify, Edit, Revoke, and Reassign controls.
3. Display ownership verification check notes (OTP / SPF-DKIM / Meta WABA).
OFFLINE DOCKER TEST CASES:
- Renders cleanly on GET /platform/sender-identities for Platform Admin.
-->
EOF

cat << 'EOF' > tests/unit/test_sender_identities.py
"""
FILE PURPOSE: Unit tests for TenantSenderIdentity encryption, strict dispatch blocking, and ownership checks.
PROMPT FOR LLM IMPLEMENTATION:
1. Test Fernet credential encryption/decryption round-trip.
2. Test dispatch() blocks sending when org has no verified sender identity (returns 'blocked' and does not invoke provider adapters).
3. Test dispatch() uses decrypted per-tenant credentials when verified sender identity exists.
4. Test SPF/DKIM DNS check seam, SMS OTP challenge, and Meta WABA check seam.
OFFLINE DOCKER TEST CASES:
- pytest tests/unit/test_sender_identities.py passes completely offline.
"""
EOF

cat << 'EOF' > tests/integration/test_sender_identities_routes.py
"""
FILE PURPOSE: Integration tests for tenant sender identity requests, platform admin verification/revoke/reassign + PlatformAccessLog, and cross-tenant isolation.
PROMPT FOR LLM IMPLEMENTATION:
1. Test Tenant A requests sender identity -> pending -> Platform Admin verifies -> PlatformAccessLog recorded -> Tenant A sets default -> dispatch allowed.
2. Test Platform Admin revokes or reassigns identity -> PlatformAccessLog recorded -> Tenant A dispatch blocked.
3. Test Tenant B cannot view, modify, or set default on Tenant A's sender identity (404).
OFFLINE DOCKER TEST CASES:
- pytest tests/integration/test_sender_identities_routes.py passes completely offline.
"""
EOF

echo "====================================================="
echo "Milestone P16 Seeded Successfully!"
echo "====================================================="
