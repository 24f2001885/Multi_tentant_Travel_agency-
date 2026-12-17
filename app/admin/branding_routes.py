"""
Tenant Admin routes for BrandAssets, Per-Use Branding Slots,
Watermark Settings, and Background PDF Render Jobs (Milestone P21).
"""

import uuid

from flask import flash, g, redirect, render_template, request, send_file, url_for
from flask_login import login_required

from app.admin import admin_bp
from app.auth.decorators import protected_capability_required, role_required
from app.extensions import db
from app.models.brand_asset import BRAND_ASSET_KINDS, BrandAsset, PdfRenderJob
from app.services import branding_service


def _parse_optional_uuid(raw: str):
    val = (raw or "").strip()
    if not val:
        return None
    return uuid.UUID(val)


@admin_bp.route("/branding", methods=["GET", "POST"])
@login_required
@role_required("admin")
@protected_capability_required
def branding_settings():
    if request.method == "POST":
        try:
            branding_service.update_brand_config(
                org_id=g.organization.id,
                navbar_asset_id=_parse_optional_uuid(request.form.get("navbar_asset_id")),
                email_asset_id=_parse_optional_uuid(request.form.get("email_asset_id")),
                invoice_asset_id=_parse_optional_uuid(request.form.get("invoice_asset_id")),
                itinerary_asset_id=_parse_optional_uuid(request.form.get("itinerary_asset_id")),
                watermark_asset_id=_parse_optional_uuid(request.form.get("watermark_asset_id")),
                watermark_enabled=request.form.get("watermark_enabled") in ("on", "true", "1", "yes"),
                watermark_opacity=float(request.form.get("watermark_opacity", "0.12") or 0.12),
                watermark_position=request.form.get("watermark_position", "centered"),
                apply_watermark_to_invoices=request.form.get("apply_watermark_to_invoices")
                in ("on", "true", "1", "yes"),
            )
            db.session.commit()
            flash("Branding and PDF watermark settings updated.", "success")
            return redirect(url_for("admin.branding_settings"))
        except (ValueError, TypeError) as exc:
            db.session.rollback()
            flash(str(exc), "danger")

    config = branding_service.get_or_create_brand_config(g.organization.id)
    assets = (
        BrandAsset.query.filter_by(organization_id=g.organization.id, is_active=True)
        .order_by(BrandAsset.created_at.desc())
        .all()
    )
    jobs = (
        PdfRenderJob.query.filter_by(organization_id=g.organization.id)
        .order_by(PdfRenderJob.created_at.desc())
        .limit(20)
        .all()
    )
    return render_template(
        "admin/branding.html",
        config=config,
        assets=assets,
        kinds=BRAND_ASSET_KINDS,
        jobs=jobs,
    )


@admin_bp.route("/branding/upload", methods=["POST"])
@login_required
@role_required("admin")
@protected_capability_required
def branding_upload_asset():
    kind = request.form.get("kind", "primary_logo").strip()
    uploaded = request.files.get("asset_file")
    if uploaded is None or not uploaded.filename:
        flash("Please choose a PNG, JPEG, WEBP, or SVG file.", "danger")
        return redirect(url_for("admin.branding_settings"))

    try:
        asset = branding_service.save_brand_asset(
            org_id=g.organization.id,
            kind=kind,
            file_storage_or_bytes=uploaded,
        )
        db.session.commit()
        flash(f"Uploaded sanitized {asset.kind} asset '{asset.filename}'.", "success")
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "danger")
    return redirect(url_for("admin.branding_settings"))


@admin_bp.route("/branding/pdf-jobs/<uuid:job_id>/download", methods=["GET"])
@login_required
@role_required("admin", "staff")
def download_pdf_job(job_id: uuid.UUID):
    job = PdfRenderJob.query.filter_by(
        id=job_id,
        organization_id=g.organization.id,
    ).first_or_404()
    if job.status != "completed" or not job.output_path:
        flash("PDF job is not completed yet.", "warning")
        return redirect(url_for("admin.branding_settings"))
    return send_file(job.output_path, as_attachment=True, mimetype="application/pdf")
