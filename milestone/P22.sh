#!/usr/bin/env bash
###############################################################################
# P22.sh — v2.1 MILESTONE 22: Moving Photo Strip & Content-Page Ad Slots
# TMA Platform — Multi-Tenant Trekking Management SaaS
#
# Covers (Master Project Blueprint v2.1 §3, phase P22):
#   - AdSlot model (placements: header, sidebar, in_feed, footer; sources:
#     house_promo, sponsored_trek, ad_network; feature flag 'ads' & consent)
#   - Strict ad placement policy guard: ads allowed ONLY on browse and
#     trek_detail content pages (NEVER on login, checkout, payment, or error)
#   - Moving photo strip on front page sourced from approved/open TrekMedia:
#     fixed height (CLS=0), hover zoom + caption, pauses on hover,
#     prefers-reduced-motion pause, accessible Pause/Resume toggle, lazy/srcset
#   - Admin Ad Slots manager UI (/admin/ads)
#
# Depends on: P21
###############################################################################

set -euo pipefail

BRANCH_NAME="phase/P22-frontpage-ads"

mkdir -p ./app/models ./app/services ./app/admin ./app/templates/admin ./app/templates/shared ./tests/unit ./tests/integration ./migrations/versions

echo "STEP 1: Git branch setup ($BRANCH_NAME)..."
if git show-ref --verify --quiet "refs/heads/$BRANCH_NAME"; then
  git checkout "$BRANCH_NAME"
else
  git checkout -b "$BRANCH_NAME"
fi

echo "STEP 2: Seeding P22 placeholder files..."

cat << 'EOF' > app/models/ad_slot.py
"""
FILE PURPOSE: Tenant-scoped AdSlot model supporting house_promo, sponsored_trek, and ad_network placements.
PROMPT FOR LLM IMPLEMENTATION:
1. Create AdSlot(TenantScopedMixin, db.Model) (__tablename__ = "ad_slots").
2. Fields: id, organization_id, placement ('header'|'sidebar'|'in_feed'|'footer'),
   source_type ('house_promo'|'sponsored_trek'|'ad_network'), title, body, cta_label,
   target_url, image_url, sponsored_trek_id (nullable FK -> treks.id), ad_network_unit_id,
   page_scope ('browse'|'trek_detail'|'all_content'), priority, is_active, created_at.
OFFLINE DOCKER TEST CASES:
- AdSlot is auto-discovered and isolated by tenant_scoping.
"""
EOF

cat << 'EOF' > app/services/ad_service.py
"""
FILE PURPOSE: Ad slot resolution, AdSense/policy page-scope enforcement, consent gating, and moving strip feed.
PROMPT FOR LLM IMPLEMENTATION:
1. Implement get_frontpage_photo_strip(org_id) sourcing TrekMedia from approved/open treks.
2. Implement can_render_ads(page_key, org, consent_cookie) strictly blocking login, register, checkout, payment, error, and loading pages.
3. Implement get_slots_for_page(org, page_key, consent_cookie) prioritizing house_promo, sponsored_trek, and consented ad_network slots.
OFFLINE DOCKER TEST CASES:
- Ads never render on login, payment, checkout, or error pages; network ads require consent + 'ads' feature flag.
"""
EOF

cat << 'EOF' > app/admin/ads_routes.py
"""
FILE PURPOSE: Tenant Admin routes to create, toggle, and manage AdSlots (/admin/ads).
PROMPT FOR LLM IMPLEMENTATION:
1. Mount /admin/ads (GET/POST create) and /admin/ads/<uuid:id>/toggle (POST).
OFFLINE DOCKER TEST CASES:
- Cross-tenant ad slot toggle returns 404.
"""
EOF

cat << 'EOF' > app/templates/admin/ads_list.html
<!--
FILE PURPOSE: Tenant Admin Ad Slots & Moving Photo Strip Configuration UI.
PROMPT FOR LLM IMPLEMENTATION:
1. Extend shared/base.html with shared/sidebar_admin.html.
2. Form to add house_promo, sponsored_trek, or ad_network slot and toggle active status.
-->
EOF

cat << 'EOF' > app/templates/shared/_photo_strip.html
<!--
FILE PURPOSE: Accessible front-page moving photo strip component backed by TrekMedia.
PROMPT FOR LLM IMPLEMENTATION:
1. Reserved fixed height (220px) to prevent CLS, prefers-reduced-motion support, Pause/Resume button, hover zoom & caption, lazy loading & srcset.
-->
EOF

cat << 'EOF' > app/templates/shared/_ad_slot.html
<!--
FILE PURPOSE: Reusable ad slot partial rendering house promos, sponsored treks, or consented ad-network containers on browse/trek_detail only.
PROMPT FOR LLM IMPLEMENTATION:
1. Render distinct badge ("Sponsored" / "House Promo" / "Ad"), safe escaped links, and no ads if blocked by policy/consent.
-->
EOF

cat << 'EOF' > tests/unit/test_frontpage_and_ads.py
"""
FILE PURPOSE: Unit tests for P22 AdSlot page-policy guard, consent gating, house promos, and photo strip queries.
PROMPT FOR LLM IMPLEMENTATION:
1. Verify login/checkout/payment/error pages ALWAYS return ads=False.
2. Verify house promos prove layout under 'ads' feature flag and ad_network requires consent cookie.
3. Verify photo strip returns only approved/open TrekMedia.
OFFLINE DOCKER TEST CASES:
- pytest tests/unit/test_frontpage_and_ads.py passes.
"""
EOF

cat << 'EOF' > tests/integration/test_p22_frontpage_and_ads_routes.py
"""
FILE PURPOSE: Integration tests for landing photo strip accessibility attributes, browse/trek_detail ads, and cross-tenant isolation.
PROMPT FOR LLM IMPLEMENTATION:
1. Verify landing page renders moving strip with prefers-reduced-motion, pause button, loading="lazy", and reserved height.
2. Verify ads render on /browse and /treks/<id> when feature+consent enabled, and NEVER on /auth/login.
OFFLINE DOCKER TEST CASES:
- pytest tests/integration/test_p22_frontpage_and_ads_routes.py passes.
"""
EOF

echo "P22 seed complete on branch $BRANCH_NAME."
