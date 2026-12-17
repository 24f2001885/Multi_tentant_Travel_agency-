#!/usr/bin/env bash
###############################################################################
# P20.sh — v2.1 MILESTONE 20: Repeatable Departures & Itinerary Template Library
# TMA Platform — Multi-Tenant Trekking Management SaaS
#
# Covers (Master Project Blueprint v2.1 §3, phase P20):
#   - TrekDeparture model (start_date, end_date, total_slots, available_slots,
#     price_override, status) split from Trek (reusable plan + itinerary + reviews)
#   - Booking & WaitlistEntry departure_id migration + FOR UPDATE slot locking
#   - ItineraryTemplate library (curated free & paid premium templates by category)
#   - Copy-on-apply semantics (applying template clones TrekItineraryDay rows)
#   - TemplatePurchase (Razorpay order flow) & CustomTemplateRequest (brief -> quote -> build -> deliver)
#   - Capability gating: 'itinerary.use_templates'
#
# Depends on: P19 (plus data migration onto TrekDeparture)
###############################################################################

set -euo pipefail

BRANCH_NAME="phase/P20-departures-templates"

mkdir -p ./app/models ./app/services ./app/admin ./app/platform ./app/templates/admin ./app/templates/platform ./tests/unit ./tests/integration ./migrations/versions

echo "STEP 1: Git branch setup ($BRANCH_NAME)..."
if git show-ref --verify --quiet "refs/heads/$BRANCH_NAME"; then
  git checkout "$BRANCH_NAME"
else
  git checkout -b "$BRANCH_NAME"
fi

echo "STEP 2: Seeding P20 placeholder files..."

cat << 'EOF' > app/models/trek_departure.py
"""
FILE PURPOSE: TrekDeparture model splitting repeatable scheduled batches from the Trek plan.
PROMPT FOR LLM IMPLEMENTATION:
1. Create TrekDeparture(TenantScopedMixin, db.Model) (__tablename__ = "trek_departures").
2. Fields: id (UUID PK), trek_id (Integer FK -> treks.id), batch_label, start_date, end_date,
   total_slots, available_slots, price_override (Numeric nullable), status ('scheduled'|'open'|'closed'|'completed'|'cancelled'), created_at.
OFFLINE DOCKER TEST CASES:
- TrekDeparture is auto-discovered by tenant_scoping and enforces independent slot locking per departure.
"""
EOF

cat << 'EOF' > app/models/itinerary_template.py
"""
FILE PURPOSE: Curated ItineraryTemplate library, TemplatePurchase, and CustomTemplateRequest models.
PROMPT FOR LLM IMPLEMENTATION:
1. Create ItineraryTemplate (organization_id nullable -> NULL = platform curated/marketplace template).
2. Create TemplatePurchase(TenantScopedMixin, db.Model) tracking Razorpay purchase orders per tenant.
3. Create CustomTemplateRequest(TenantScopedMixin, db.Model) tracking bespoke custom template requests & quotes.
OFFLINE DOCKER TEST CASES:
- TemplatePurchase & CustomTemplateRequest are tenant-scoped and isolated across organizations.
"""
EOF

cat << 'EOF' > app/services/departure_service.py
"""
FILE PURPOSE: TrekDeparture lifecycle, default-departure compatibility backfill, and review rollup helpers.
PROMPT FOR LLM IMPLEMENTATION:
1. Provide ensure_default_departure(), create_departure(), sync_trek_aggregate_slots(), and get_trek_review_summary().
OFFLINE DOCKER TEST CASES:
- Multi-departure trek aggregates reviews onto Trek while keeping departure slot counts independent.
"""
EOF

cat << 'EOF' > app/services/itinerary_template_service.py
"""
FILE PURPOSE: Curated template library, copy-on-apply cloning, Razorpay premium purchase, and custom request flow.
PROMPT FOR LLM IMPLEMENTATION:
1. Copy-on-apply creates TrekItineraryDay rows from days_payload without linking so later template edits don't alter live treks.
2. Implement initiate_template_purchase(), confirm_template_purchase(), submit_custom_request(), quote_custom_request(), deliver_custom_request().
OFFLINE DOCKER TEST CASES:
- Applying a template clones days independently; editing source template afterwards does not alter live trek days.
"""
EOF

cat << 'EOF' > app/admin/departures_templates_routes.py
"""
FILE PURPOSE: Tenant Admin routes for managing trek departures, template marketplace, and custom template requests.
PROMPT FOR LLM IMPLEMENTATION:
1. Mount /admin/treks/<hash:trek_id>/departures (GET/POST).
2. Mount /admin/itinerary-templates (GET), /purchase (POST), /apply (POST), /custom-request (POST).
OFFLINE DOCKER TEST CASES:
- Gated by @requires_capability('itinerary.use_templates') and tenant isolation.
"""
EOF

cat << 'EOF' > app/templates/admin/trek_departures.html
<!--
FILE PURPOSE: Tenant Admin Trek Departures Manager UI.
PROMPT FOR LLM IMPLEMENTATION:
1. Extend shared/base.html with shared/sidebar_admin.html.
2. List departure batches for a trek and form to add a new departure (dates, slots, price override, status).
-->
EOF

cat << 'EOF' > app/templates/admin/itinerary_templates.html
<!--
FILE PURPOSE: Tenant Admin Itinerary Template Library, Marketplace & Custom Request UI.
PROMPT FOR LLM IMPLEMENTATION:
1. Extend shared/base.html with shared/sidebar_admin.html.
2. Show free curated templates, premium purchasable templates, purchased badges, Apply-to-Trek selector, and Custom Request form.
-->
EOF

cat << 'EOF' > app/templates/platform/itinerary_templates.html
<!--
FILE PURPOSE: Platform Admin Curated/Premium Templates & Custom Request Fulfillment Console.
PROMPT FOR LLM IMPLEMENTATION:
1. Extend platform/base_platform.html to add platform templates and quote/deliver tenant custom template requests.
-->
EOF

cat << 'EOF' > tests/unit/test_departures_and_templates.py
"""
FILE PURPOSE: Unit tests for P20 TrekDeparture slot isolation, review rollups, copy-on-apply templates, and purchases.
PROMPT FOR LLM IMPLEMENTATION:
1. Test booking Batch A leaves Batch B slots untouched while reviews roll up onto parent Trek.
2. Test copy-on-apply template independence and Razorpay purchase unlock.
OFFLINE DOCKER TEST CASES:
- pytest tests/unit/test_departures_and_templates.py passes.
"""
EOF

cat << 'EOF' > tests/integration/test_p20_departures_templates_routes.py
"""
FILE PURPOSE: Integration tests for P20 departure routes, template marketplace, capability gating, and custom template flow.
PROMPT FOR LLM IMPLEMENTATION:
1. Verify capability gating on 'itinerary.use_templates', Razorpay purchase mock, custom brief -> quote -> delivery, and cross-tenant 404.
OFFLINE DOCKER TEST CASES:
- pytest tests/integration/test_p20_departures_templates_routes.py passes.
"""
EOF

echo "P20 seed complete on branch $BRANCH_NAME."
