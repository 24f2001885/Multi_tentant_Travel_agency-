#!/usr/bin/env bash
###############################################################################
# P21.sh — v2.1 MILESTONE 21: Tenant Brand Assets, SVG Sanitization, Watermarks & Async PDF Polish
# TMA Platform — Multi-Tenant Trekking Management SaaS
#
# Covers (Master Project Blueprint v2.1 §3, phase P21):
#   - BrandAsset model (primary_logo, monochrome_logo, favicon, watermark,
#     email_header, pdf_header), TenantBrandConfig (per-use slots + watermark
#     controls), and PdfRenderJob (async PDF job queue for low-RAM hosts)
#   - branding_service: strict SVG XSS/DOCTYPE sanitization, Pillow EXIF
#     stripping & size validation, async/worker PDF job execution
#   - Admin Branding Manager UI (/admin/branding)
#   - Polished Itinerary PDF cover page, running @page headers/footers with
#     page numbers, day cards, and fixed-position watermarks
#
# Depends on: P20
###############################################################################

set -euo pipefail

BRANCH_NAME="phase/P21-branding-pdf-polish"

mkdir -p ./app/models ./app/services ./app/admin ./app/templates/admin ./tests/unit ./tests/integration ./migrations/versions

echo "STEP 1: Git branch setup ($BRANCH_NAME)..."
if git show-ref --verify --quiet "refs/heads/$BRANCH_NAME"; then
  git checkout "$BRANCH_NAME"
else
  git checkout -b "$BRANCH_NAME"
fi

echo "STEP 2: Seeding P21 placeholder files..."

cat << 'EOF' > app/models/brand_asset.py
"""
FILE PURPOSE: Tenant-scoped BrandAsset, TenantBrandConfig, and PdfRenderJob models.
PROMPT FOR LLM IMPLEMENTATION:
1. Create BrandAsset(TenantScopedMixin, db.Model) for kinds:
   primary_logo, monochrome_logo, favicon, watermark, email_header, pdf_header.
2. Create TenantBrandConfig(TenantScopedMixin, db.Model) for per-use slots (navbar, email,
   invoice, itinerary) and watermark toggles (enabled, opacity, position: centered|tiled|corner, apply_to_invoices).
3. Create PdfRenderJob(TenantScopedMixin, db.Model) tracking async PDF rendering.
OFFLINE DOCKER TEST CASES:
- All 3 models are auto-discovered and isolated by tenant_scoping.
"""
EOF

cat << 'EOF' > app/services/branding_service.py
"""
FILE PURPOSE: SVG sanitization, EXIF-stripping asset uploads, per-use resolution, and async PDF job processing.
PROMPT FOR LLM IMPLEMENTATION:
1. Implement sanitize_svg_bytes() rejecting XXE/DOCTYPE and stripping <script>, <foreignObject>, on* attributes, and javascript: URIs.
2. Implement save_brand_asset() validating extension/MIME/size and stripping EXIF metadata via Pillow.
3. Implement enqueue_pdf_render_job() and process_pdf_render_job().
OFFLINE DOCKER TEST CASES:
- Malicious SVG with <script> or onload= is sanitized cleanly; PNG/JPEG EXIF stripped cleanly.
"""
EOF

cat << 'EOF' > app/admin/branding_routes.py
"""
FILE PURPOSE: Tenant Admin Branding Manager routes (/admin/branding, asset upload, watermark settings, PDF jobs).
PROMPT FOR LLM IMPLEMENTATION:
1. Mount /admin/branding (GET/POST settings), /admin/branding/upload (POST), /admin/branding/pdf-jobs (POST).
OFFLINE DOCKER TEST CASES:
- Cross-tenant asset assignment or download returns 404.
"""
EOF

cat << 'EOF' > app/templates/admin/branding.html
<!--
FILE PURPOSE: Tenant Admin Branding, Per-Use Logo Slots & Watermark Controls UI.
PROMPT FOR LLM IMPLEMENTATION:
1. Extend shared/base.html with shared/sidebar_admin.html.
2. Form to upload BrandAssets, choose per-use assets (navbar, emails, invoice PDF, itinerary PDF),
   and configure watermark opacity/position/toggle.
-->
EOF

cat << 'EOF' > tests/unit/test_branding_and_pdf_polish.py
"""
FILE PURPOSE: Unit tests for P21 SVG sanitization, EXIF strip, watermark config, PDF HTML polish, and async jobs.
PROMPT FOR LLM IMPLEMENTATION:
1. Verify malicious SVG script/onload removal and valid SVG preservation.
2. Verify itinerary PDF HTML renders cover page, page counter CSS, and watermark style when enabled.
3. Verify enqueue_pdf_render_job + process_pdf_render_job lifecycle.
OFFLINE DOCKER TEST CASES:
- pytest tests/unit/test_branding_and_pdf_polish.py passes.
"""
EOF

cat << 'EOF' > tests/integration/test_p21_branding_routes.py
"""
FILE PURPOSE: Integration tests for P21 Branding Manager UI, SVG upload sanitization, and cross-tenant isolation.
PROMPT FOR LLM IMPLEMENTATION:
1. Test uploading SVG and configuring watermark settings via /admin/branding.
2. Test cross-tenant asset isolation (404 / rejection).
OFFLINE DOCKER TEST CASES:
- pytest tests/integration/test_p21_branding_routes.py passes.
"""
EOF

echo "P21 seed complete on branch $BRANCH_NAME."
