#!/usr/bin/env bash
###############################################################################
# P19.sh — v2.1 MILESTONE 19: Usage Metering, Billing Router, Messaging API & Route Integrity
# TMA Platform — Multi-Tenant Trekking Management SaaS
#
# Covers (Master Project Blueprint v2.1 §3, phase P19):
#   - ChannelPricing (platform-configurable), TenantBillingAccount, UsageEvent,
#     DailyUsageRollup, and TenantApiKey models
#   - billing_service (quota/prepaid/postpaid checks, threshold alerts, metering
#     by originating_system: app|campaign|api_client, monthly usage statements,
#     API key hashing/scopes/rate limiting)
#   - Billing router wired into notification_service.dispatch()
#   - Tenant-scoped Messaging REST API (/api/v1/messages/send & /api/v1/messages/<uuid:id>)
#   - Tenant & Platform Billing/API UIs (/admin/billing & /platform/billing)
#   - monitoring_service per-route latency/error telemetry + per-service health
#   - Full URL-map host-barrier test across every route
#
# Depends on: P18
###############################################################################

set -euo pipefail

BRANCH_NAME="phase/P19-metering-billing-api"

mkdir -p ./app/models ./app/services ./app/admin ./app/api ./app/platform ./app/templates/admin ./app/templates/platform ./tests/unit ./tests/integration ./tests/isolation ./migrations/versions

echo "STEP 1: Git branch setup ($BRANCH_NAME)..."
if git show-ref --verify --quiet "refs/heads/$BRANCH_NAME"; then
  git checkout "$BRANCH_NAME"
else
  git checkout -b "$BRANCH_NAME"
fi

echo "STEP 2: Seeding P19 placeholder files..."

cat << 'EOF' > app/models/billing.py
"""
FILE PURPOSE: Models for ChannelPricing, TenantBillingAccount, TenantApiKey, UsageEvent, DailyUsageRollup.
PROMPT FOR LLM IMPLEMENTATION:
1. Create ChannelPricing (platform-configurable rate table per channel & category).
2. Create TenantBillingAccount, TenantApiKey, UsageEvent, and DailyUsageRollup inheriting TenantScopedMixin.
OFFLINE DOCKER TEST CASES:
- All 4 tenant-scoped billing/API models are auto-discovered and isolated across tenants.
"""
EOF

cat << 'EOF' > app/services/billing_service.py
"""
FILE PURPOSE: Billing eligibility checks, usage metering, daily rollups, monthly statements, and API key auth/rate limits.
PROMPT FOR LLM IMPLEMENTATION:
1. Implement check_billing_eligibility(), record_usage_event(), get_monthly_statement(), set_channel_price().
2. Implement create_api_key(), revoke_api_key(), authenticate_api_key() with SHA-256 hash, scope checks, and per-key rate limiting.
OFFLINE DOCKER TEST CASES:
- Prepaid insufficient balance and exceeded monthly quota block non-critical sends; threshold alert fires on 80%.
- Usage is accurately attributed by originating_system (app, campaign, api_client).
"""
EOF

cat << 'EOF' > app/api/messages_api.py
"""
FILE PURPOSE: Tenant-scoped REST API for outbound messaging (/api/v1/messages/send and status lookup).
PROMPT FOR LLM IMPLEMENTATION:
1. Authenticate Bearer/X-API-Key token via billing_service.authenticate_api_key.
2. Bind organization strictly to key's org, enforce host barrier & consent/sender rules via dispatch().
OFFLINE DOCKER TEST CASES:
- API key with missing scope -> 403; over rate limit -> 429; cross-tenant host mismatch -> 404.
"""
EOF

cat << 'EOF' > app/admin/billing_routes.py
"""
FILE PURPOSE: Tenant Admin Billing Usage Statement & API Key Management routes (/admin/billing).
PROMPT FOR LLM IMPLEMENTATION:
1. Mount /admin/billing (GET usage statement + API keys), /admin/billing/api-keys (POST), /admin/billing/api-keys/<uuid:id>/revoke (POST).
OFFLINE DOCKER TEST CASES:
- Tenant B cannot revoke Tenant A's API key (404).
"""
EOF

cat << 'EOF' > app/templates/admin/billing.html
<!--
FILE PURPOSE: Tenant Admin Messaging Usage Statement, Quota Alerts, and API Keys UI.
PROMPT FOR LLM IMPLEMENTATION:
1. Extend shared/base.html with shared/sidebar_admin.html.
2. Show monthly breakdown by channel & originating_system, billing mode/balance, and API key create/revoke panel.
OFFLINE DOCKER TEST CASES:
- Renders cleanly on GET /admin/billing.
-->
EOF

cat << 'EOF' > app/templates/platform/billing.html
<!--
FILE PURPOSE: Platform Admin Cross-Tenant Billing Statements & Channel Pricing Editor.
PROMPT FOR LLM IMPLEMENTATION:
1. Extend platform/base_platform.html.
2. Display editable ChannelPricing table and per-tenant monthly usage statement / quota & credit management.
OFFLINE DOCKER TEST CASES:
- Renders cleanly on GET /platform/billing.
-->
EOF

cat << 'EOF' > tests/unit/test_billing_metering_and_api_keys.py
"""
FILE PURPOSE: Unit tests for P19 billing eligibility, usage metering/rollups, threshold alerts, and API key auth/rate limits.
PROMPT FOR LLM IMPLEMENTATION:
1. Test prepaid deduction, quota enforcement, threshold alert, and originating_system attribution.
2. Test API key creation, hashing, scope verification, and sliding-window rate limits.
OFFLINE DOCKER TEST CASES:
- pytest tests/unit/test_billing_metering_and_api_keys.py passes.
"""
EOF

cat << 'EOF' > tests/integration/test_p19_api_and_billing_routes.py
"""
FILE PURPOSE: Integration tests for /api/v1/messages/send, /admin/billing, /platform/billing, and /platform/monitoring route metrics.
PROMPT FOR LLM IMPLEMENTATION:
1. Test authenticated /api/v1/messages/send meters under originating_system='api_client' and enforces consent + sender identity.
2. Test scope abuse (403), rate limit (429), and cross-tenant isolation.
OFFLINE DOCKER TEST CASES:
- pytest tests/integration/test_p19_api_and_billing_routes.py passes.
"""
EOF

cat << 'EOF' > tests/isolation/test_route_map_host_barriers.py
"""
FILE PURPOSE: Exhaustive URL-map host-barrier test asserting /platform/* 404 on tenant hosts and tenant routes 404 on platform host.
PROMPT FOR LLM IMPLEMENTATION:
1. Inspect app.url_map.iter_rules() and test GET endpoints across platform vs tenant host headers.
OFFLINE DOCKER TEST CASES:
- pytest tests/isolation/test_route_map_host_barriers.py passes.
"""
EOF

echo "P19 seed complete on branch $BRANCH_NAME."
