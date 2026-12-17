#!/usr/bin/env bash
###############################################################################
# P18.sh — v2.1 MILESTONE 18: Message Ledger, Retries, Saved Test Recipients & E2E Verification
# TMA Platform — Multi-Tenant Trekking Management SaaS
#
# Covers (Master Project Blueprint v2.1 §3, phase P18):
#   - MessageLog & SavedTestRecipient tenant-scoped models
#   - message_log_service (ledger logging on every dispatch, backoff/idempotency
#     retries, max attempts -> dead_letter, consent re-check w/ critical carve-out, audit)
#   - "Messages Sent" UI with daily/channel/category counts and tabs:
#     All, OTP, Reset link, Invoice, Campaign, Offers (Tenant Admin & Platform Admin)
#   - Single & bulk retry endpoints
#   - Test-number bug fix (stop defaulting admin's personal mobile on campaign GET;
#     explicit empty-by-default per-user SavedTestRecipient picker + autocomplete=off)
#   - Full 9-step mocked WhatsApp/Email campaign E2E test
#
# Depends on: P17
###############################################################################

set -euo pipefail

BRANCH_NAME="phase/P18-message-log-retries"

mkdir -p ./app/models ./app/services ./app/admin ./app/platform ./app/templates/admin ./app/templates/platform ./tests/unit ./tests/integration ./migrations/versions

echo "STEP 1: Git branch setup ($BRANCH_NAME)..."
if git show-ref --verify --quiet "refs/heads/$BRANCH_NAME"; then
  git checkout "$BRANCH_NAME"
else
  git checkout -b "$BRANCH_NAME"
fi

echo "STEP 2: Seeding P18 placeholder files..."

cat << 'EOF' > app/models/message_log.py
"""
FILE PURPOSE: Tenant-scoped MessageLog ledger and SavedTestRecipient models.
PROMPT FOR LLM IMPLEMENTATION:
1. Create MessageLog(TenantScopedMixin, db.Model) (__tablename__ = "message_logs") tracking category
   ('otp'|'reset_link'|'invoice'|'campaign'|'offer'|'booking'|'waitlist'|'other'), channel, status,
   provider_message_id, error_message, attempt_count, max_attempts, next_retry_at, idempotency_key, critical, payload_snapshot.
2. Create SavedTestRecipient(TenantScopedMixin, db.Model) (__tablename__ = "saved_test_recipients") starting empty per user.
OFFLINE DOCKER TEST CASES:
- Both models are auto-discovered and isolated by tenant_scoping.
"""
EOF

cat << 'EOF' > app/services/message_log_service.py
"""
FILE PURPOSE: Message ledger recording, daily/channel/category summaries, and audited idempotent retries.
PROMPT FOR LLM IMPLEMENTATION:
1. Implement map_event_category(), record_dispatch_attempt(), get_daily_summary(), retry_message(), bulk_retry_failed().
2. Retries enforce idempotency_key, exponential backoff, max_attempts -> dead_letter, re-check consent
   (respecting critical carve-out), and record an AuditLog entry.
OFFLINE DOCKER TEST CASES:
- Retrying failed message respects max_attempts -> dead_letter and re-checks consent.
"""
EOF

cat << 'EOF' > app/admin/messages_routes.py
"""
FILE PURPOSE: Tenant Admin routes for Messages Sent dashboard, single/bulk retry, and saved test recipients.
PROMPT FOR LLM IMPLEMENTATION:
1. Mount /admin/messages, /admin/messages/<uuid:id>/retry, /admin/messages/bulk-retry.
2. Mount /admin/campaigns/test-recipients and /admin/campaigns/test-recipients/<uuid:id>/delete.
OFFLINE DOCKER TEST CASES:
- Cross-tenant retry returns 404.
"""
EOF

cat << 'EOF' > app/templates/admin/messages_sent.html
<!--
FILE PURPOSE: Tenant Admin "Messages Sent" ledger, daily breakdown, and failed message retry UI.
PROMPT FOR LLM IMPLEMENTATION:
1. Extend shared/base.html with shared/sidebar_admin.html.
2. Category tabs: All, OTP, Reset link, Invoice, Campaign, Offers.
3. Failed messages include single Retry button and bulk-retry checkboxes.
OFFLINE DOCKER TEST CASES:
- Renders cleanly on GET /admin/messages.
-->
EOF

cat << 'EOF' > app/templates/platform/messages_sent.html
<!--
FILE PURPOSE: Platform Admin cross-tenant "Messages Sent" dashboard.
PROMPT FOR LLM IMPLEMENTATION:
1. Extend platform/base_platform.html with category tabs and per-tenant organization column.
OFFLINE DOCKER TEST CASES:
- Renders cleanly on GET /platform/messages.
-->
EOF

cat << 'EOF' > tests/unit/test_message_log_and_retries.py
"""
FILE PURPOSE: Unit tests for MessageLog categorization, retry backoff/dead-letter, consent re-check, and SavedTestRecipient.
PROMPT FOR LLM IMPLEMENTATION:
1. Verify dead-letter transition after max_attempts, consent revocation blocking non-critical retry, critical carve-out.
OFFLINE DOCKER TEST CASES:
- pytest tests/unit/test_message_log_and_retries.py passes.
"""
EOF

cat << 'EOF' > tests/integration/test_p18_campaign_e2e.py
"""
FILE PURPOSE: Full 9-step mocked campaign E2E test + Messages Sent UI + test-number prefill regression test.
PROMPT FOR LLM IMPLEMENTATION:
1. Walk create -> segment -> approved template -> test-send -> launch -> status tracking -> delivery receipt webhook -> STOP/unsubscribe -> report/ledger.
2. Verify test_mobile is empty on reload and SavedTestRecipient starts empty.
OFFLINE DOCKER TEST CASES:
- pytest tests/integration/test_p18_campaign_e2e.py passes.
"""
EOF

echo "P18 seed complete on branch $BRANCH_NAME."
