#!/usr/bin/env bash
###############################################################################
# P17.sh — v2.1 MILESTONE 17: Message Templates, Event Triggers & Versioned Policies
# TMA Platform — Multi-Tenant Trekking Management SaaS
#
# Covers (Master Project Blueprint v2.1 §3, phase P17):
#   - MessageTemplate model (platform defaults org_id=NULL + tenant overrides,
#     Meta WhatsApp template name/category/status lifecycle)
#   - Canonical EVENT_CATALOG + starter library for every event & channel
#     (including action-button HTML emails)
#   - Sandboxed Jinja2 rendering with strict variable whitelist (SSTI defense)
#   - Campaign Meta-approved WhatsApp template enforcement
#   - Versioned Policy + PolicyAcceptance ledger (terms, privacy, refund,
#     cancellation, safety_waiver) + policy footers on templates
#
# Depends on: P16
###############################################################################

set -euo pipefail

BRANCH_NAME="phase/P17-templates-policies"

mkdir -p ./app/models ./app/services ./app/admin ./app/platform ./app/templates/admin ./app/templates/platform ./app/templates/public ./tests/unit ./tests/integration ./migrations/versions

echo "STEP 1: Git branch setup ($BRANCH_NAME)..."
if git show-ref --verify --quiet "refs/heads/$BRANCH_NAME"; then
  git checkout "$BRANCH_NAME"
else
  git checkout -b "$BRANCH_NAME"
fi

echo "STEP 2: Seeding P17 placeholder files..."

cat << 'EOF' > app/models/message_template.py
"""
FILE PURPOSE: MessageTemplate model for tenant-overridable event templates and Meta WhatsApp template approvals.
PROMPT FOR LLM IMPLEMENTATION:
1. Create MessageTemplate model (__tablename__ = "message_templates").
2. Columns: id (UUID PK), organization_id (UUID FK nullable -> NULL means platform default),
   event_key, channel ('email'|'sms'|'whatsapp'), locale (default 'en'), subject (String 255 nullable),
   body (Text), action_button_label (String 80 nullable), action_button_url_var (String 80 nullable),
   variable_schema (JSON list), version (Integer), is_active (Boolean),
   meta_template_name, meta_category, meta_status, meta_template_id, meta_rejection_reason,
   include_policy_footer (Boolean), created_at, updated_at.
OFFLINE DOCKER TEST CASES:
- Tenant override resolves before platform default; tenant A cannot read/edit tenant B's overrides.
"""
EOF

cat << 'EOF' > app/models/policy.py
"""
FILE PURPOSE: Versioned Policy model (platform default + tenant override) and PolicyAcceptance ledger.
PROMPT FOR LLM IMPLEMENTATION:
1. Create Policy model (__tablename__ = "policies") for policy_type ('terms'|'privacy'|'refund'|'cancellation'|'safety_waiver').
2. Create PolicyAcceptance(TenantScopedMixin, db.Model) (__tablename__ = "policy_acceptances").
OFFLINE DOCKER TEST CASES:
- PolicyAcceptance is auto-discovered by tenant scoping isolation tests.
"""
EOF

cat << 'EOF' > app/services/template_service.py
"""
FILE PURPOSE: Canonical event catalog, starter library, sandboxed rendering, policy footers, and Meta template sync.
PROMPT FOR LLM IMPLEMENTATION:
1. Define EVENT_CATALOG for otp, reset_link, booking_confirmed, booking_cancelled, waitlist_offer, invoice,
   refund_processed, payment_failed, staff_approved, ticket_reply, departure_reminder, review_request, campaign_marketing.
2. Render body/subject exclusively via jinja2.sandbox.SandboxedEnvironment with strict whitelisted variables.
3. Implement submit_whatsapp_template_to_meta() and sync_whatsapp_template_status() with Graph API mock seam.
OFFLINE DOCKER TEST CASES:
- SSTI payload in template body is neutralized/blocked by SandboxedEnvironment.
- Only Meta-approved WhatsApp templates can be selected for WhatsApp campaigns.
"""
EOF

cat << 'EOF' > app/services/policy_service.py
"""
FILE PURPOSE: Versioned policy resolution, publishing, footer generation, and PolicyAcceptance recording.
PROMPT FOR LLM IMPLEMENTATION:
1. Provide starter defaults for all 5 policy types, tenant override lookup, version bump on save, and record_acceptance().
2. Sync user.terms_accepted_at when accepting 'terms'.
OFFLINE DOCKER TEST CASES:
- Registration and account completion write PolicyAcceptance rows matching the active policy version.
"""
EOF

cat << 'EOF' > app/admin/template_policy_routes.py
"""
FILE PURPOSE: Tenant Admin routes for managing message templates, preview/test-send, Meta sync, and policies.
PROMPT FOR LLM IMPLEMENTATION:
1. Mount /admin/templates, /admin/templates/<uuid:id>/preview, /test-send, /meta-submit, /meta-sync.
2. Mount /admin/policies (GET/POST).
OFFLINE DOCKER TEST CASES:
- Cross-tenant template/policy access returns 404.
"""
EOF

cat << 'EOF' > app/templates/admin/templates_list.html
<!--
FILE PURPOSE: Tenant Admin Message Templates & Meta Approval Dashboard.
PROMPT FOR LLM IMPLEMENTATION:
1. Extend shared/base.html with shared/sidebar_admin.html.
2. Show event catalog table, tenant override vs platform default badge, Meta status badge, preview/test-send buttons.
OFFLINE DOCKER TEST CASES:
- Renders cleanly on GET /admin/templates.
-->
EOF

cat << 'EOF' > app/templates/admin/policies.html
<!--
FILE PURPOSE: Tenant Admin Versioned Policies Editor UI.
PROMPT FOR LLM IMPLEMENTATION:
1. Extend shared/base.html with shared/sidebar_admin.html.
2. Allow editing/publishing versioned policies for terms, privacy, refund, cancellation, safety_waiver.
OFFLINE DOCKER TEST CASES:
- Renders cleanly on GET /admin/policies.
-->
EOF

cat << 'EOF' > app/templates/platform/templates.html
<!--
FILE PURPOSE: Platform Admin Default Message Templates Management UI.
PROMPT FOR LLM IMPLEMENTATION:
1. Extend platform/base_platform.html to create/update platform default templates (organization_id=NULL).
OFFLINE DOCKER TEST CASES:
- Renders cleanly on GET /platform/templates.
-->
EOF

cat << 'EOF' > app/templates/platform/policies.html
<!--
FILE PURPOSE: Platform Admin Default Policies Management UI.
PROMPT FOR LLM IMPLEMENTATION:
1. Extend platform/base_platform.html to edit platform default policies (organization_id=NULL).
OFFLINE DOCKER TEST CASES:
- Renders cleanly on GET /platform/policies.
-->
EOF

cat << 'EOF' > app/templates/public/policy_detail.html
<!--
FILE PURPOSE: Public resolved policy display page (terms, privacy, refund, cancellation, safety_waiver).
PROMPT FOR LLM IMPLEMENTATION:
1. Extend shared/base.html, show policy title, version, published timestamp, and sanitized content.
OFFLINE DOCKER TEST CASES:
- Renders cleanly on GET /policies/<policy_type>.
-->
EOF

cat << 'EOF' > tests/unit/test_templates_and_policies.py
"""
FILE PURPOSE: Unit tests for P17 template resolution, SSTI sandboxing, Meta status, and policy versioning.
PROMPT FOR LLM IMPLEMENTATION:
1. Verify tenant override vs platform default precedence.
2. Verify SSTI injection attempt is blocked/neutralized.
3. Verify Policy version bump and PolicyAcceptance ledger recording.
OFFLINE DOCKER TEST CASES:
- pytest tests/unit/test_templates_and_policies.py passes.
"""
EOF

cat << 'EOF' > tests/integration/test_template_policy_routes.py
"""
FILE PURPOSE: Integration tests for P17 Admin/Platform template & policy routes, WhatsApp approval gating, and cross-tenant 404.
PROMPT FOR LLM IMPLEMENTATION:
1. Test creating/previewing/test-sending templates and submitting/syncing Meta WhatsApp templates.
2. Test cross-tenant 404 isolation for templates and policies.
OFFLINE DOCKER TEST CASES:
- pytest tests/integration/test_template_policy_routes.py passes.
"""
EOF

echo "P17 seed complete on branch $BRANCH_NAME."
