#!/usr/bin/env bash
###############################################################################
# P15.sh — v2.1 MILESTONE 15: Hygiene, Forced Password Reset & Readable Capabilities
# TMA Platform — Multi-Tenant Trekking Management SaaS
#
# Covers (Master Project Blueprint v2.1 §3, phase P15):
#   - Forced password change on first login for seeded default-credential
#     accounts (seed-platform-admin, seed-admin, create_organization)
#   - Remove AI scaffolding (PROMPT FOR LLM docstrings, commented [DEBUG] prints,
#     <!-- DEBUG: --> template comments, _seed_prompt keys) + CI grep gate
#   - Human-readable capability catalog (label, group, description), grouped
#     role builder checkboxes, "What can this role do?" summary page, and
#     Staff Profile "My Permissions" summary
#
# Depends on: v2.1 Delivered Baseline (P0-P14 + post-P14 enhancements)
###############################################################################

set -euo pipefail

BRANCH_NAME="phase/P15-hygiene-readable-rbac"
LOG_FILE="./docs/p15_milestone.log"

mkdir -p ./docs ./app/models ./app/platform ./app/admin ./app/staff ./app/services ./app/templates/platform ./app/templates/admin ./app/templates/staff ./tests/unit ./tests/integration ./.github/workflows
touch "$LOG_FILE"

log() {
  local ts; ts="$(date '+%Y-%m-%d %H:%M:%S')"
  echo "[$ts] $*"; echo "[$ts] $*" >> "$LOG_FILE"
}

echo "STEP 1: Git branch setup ($BRANCH_NAME)..."
if git show-ref --verify --quiet "refs/heads/$BRANCH_NAME"; then
  git checkout "$BRANCH_NAME"
else
  git checkout -b "$BRANCH_NAME"
fi

echo "STEP 2: Seeding P15 placeholder files..."

cat << 'EOF' > app/templates/platform/forced_password_change.html
<!--
FILE PURPOSE: Platform Admin forced password change screen on first login with default credentials.
PROMPT FOR LLM IMPLEMENTATION:
1. Extend platform/base_platform.html (or minimal Platform Console card layout without full nav access).
2. Render PlatformForcedPasswordChangeForm (current_password optional/omitted or new_password + confirm_password with CSRF token).
3. Include password visibility toggles matching auth/login.html and clear security notice explaining default seeded password rotation.
OFFLINE DOCKER TEST CASES:
- Seeded PlatformAdmin with must_reset_password=True is redirected to /platform/forced-password-change upon login.
- Submitting matching 8+ char new_password clears must_reset_password=False and redirects to /platform/dashboard.
-->
EOF

cat << 'EOF' > app/templates/admin/role_summary.html
<!--
FILE PURPOSE: "What can this role do?" plain-English summary page for Tenant Admin.
PROMPT FOR LLM IMPLEMENTATION:
1. Extend shared/base.html with shared/sidebar_admin.html.
2. Display role name, starter/custom badge, assigned staff list, and grouped plain-English sentences for each granted capability (label + description, grouped by Treks, Bookings, Money, Support, Messaging).
3. Include a clear "Admin-Only Protected Boundaries" section stating actions this role can never perform.
4. Provide quick Edit Role and Back to Roles actions.
OFFLINE DOCKER TEST CASES:
- GET /admin/roles/<uuid:id>/summary returns 200 for Tenant Admin and lists granted capability labels and plain descriptions.
- Staff without protected role-management permission receive 403.
-->
EOF

cat << 'EOF' > tests/unit/test_p15_hygiene_and_rbac.py
"""
FILE PURPOSE: Unit tests for P15 readable capability metadata, forced reset flags, and repo hygiene.
PROMPT FOR LLM IMPLEMENTATION:
1. Assert every capability in rbac_service.CAPABILITY_CATALOG has non-empty label, group, and description in CAPABILITY_METADATA and seed_catalog() persists them to Capability rows.
2. Assert get_grouped_capabilities() groups non-protected capabilities under Treks, Bookings, Money, Support, Messaging.
3. Assert PlatformAdmin.must_reset_password defaults to False on direct model creation and CLI seed commands set must_reset_password=True.
4. Assert no files under app/, tests/, or migrations/ contain leftover AI scaffolding markers (PROMPT FOR LLM IMPLEMENTATION, _seed_prompt, or commented [DEBUG] prints).
OFFLINE DOCKER TEST CASES:
- pytest tests/unit/test_p15_hygiene_and_rbac.py passes completely offline.
"""
EOF

cat << 'EOF' > tests/integration/test_p15_forced_reset_and_roles.py
"""
FILE PURPOSE: Integration tests for P15 forced password change (Platform Admin + seeded Admin) and readable role summary / staff profile permissions.
PROMPT FOR LLM IMPLEMENTATION:
1. Test PlatformAdmin with must_reset_password=True logging in via POST /platform/login redirects to /platform/forced-password-change, blocks /platform/dashboard until reset, and clears flag after POST /platform/forced-password-change.
2. Test GET /admin/roles/new and /admin/roles/<id>/edit render grouped capability labels with raw keys in tooltip attributes rather than primary headings.
3. Test GET /admin/roles/<id>/summary returns plain-English summary of granted capabilities.
4. Test GET /staff/profile renders the logged-in staff member's assigned role and "My Permissions" plain-English list.
OFFLINE DOCKER TEST CASES:
- pytest tests/integration/test_p15_forced_reset_and_roles.py passes completely offline.
"""
EOF

log "===== P15.sh seeded placeholder files on branch $BRANCH_NAME ====="
echo "====================================================="
echo "Milestone P15 Seeded Successfully!"
echo "NEXT STEPS:"
echo "1. Implement P15 models, migrations, services, routes, templates, hygiene cleanup, and CI gate."
echo "2. Strip all seed prompts & debug comments (enforced by P15 CI gate)."
echo "3. Run pytest and commit on $BRANCH_NAME."
echo "====================================================="
