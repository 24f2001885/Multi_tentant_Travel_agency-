"""
Tenant Admin Ad Slots Management Routes (Milestone P22).
"""

import uuid

from flask import flash, g, redirect, render_template, request, url_for
from flask_login import login_required

from app.admin import admin_bp
from app.auth.decorators import protected_capability_required, role_required
from app.extensions import db
from app.models.ad_slot import AD_PAGE_SCOPES, AD_PLACEMENTS, AD_SOURCE_TYPES, AdSlot
from app.models.trek import Trek
from app.services import ad_service


@admin_bp.route("/ads", methods=["GET", "POST"])
@login_required
@role_required("admin")
@protected_capability_required
def ads_list():
    if request.method == "POST":
        sponsored_raw = request.form.get("sponsored_trek_id", "").strip()
        sponsored_id = int(sponsored_raw) if sponsored_raw.isdigit() else None
        try:
            slot = ad_service.create_ad_slot(
                org_id=g.organization.id,
                placement=request.form.get("placement", "in_feed"),
                source_type=request.form.get("source_type", "house_promo"),
                page_scope=request.form.get("page_scope", "all_content"),
                title=request.form.get("title", ""),
                body=request.form.get("body"),
                cta_label=request.form.get("cta_label"),
                target_url=request.form.get("target_url"),
                sponsored_trek_id=sponsored_id,
                ad_network_unit_id=request.form.get("ad_network_unit_id"),
                priority=int(request.form.get("priority", "10") or 10),
            )
            db.session.commit()
            flash(f"Added {slot.source_type} slot '{slot.title}'.", "success")
            return redirect(url_for("admin.ads_list"))
        except ValueError as exc:
            db.session.rollback()
            flash(str(exc), "danger")

    slots = (
        AdSlot.query.filter_by(organization_id=g.organization.id)
        .order_by(AdSlot.priority.asc(), AdSlot.created_at.desc())
        .all()
    )
    treks = Trek.query.filter_by(organization_id=g.organization.id).order_by(Trek.name.asc()).all()
    return render_template(
        "admin/ads_list.html",
        slots=slots,
        treks=treks,
        placements=AD_PLACEMENTS,
        source_types=AD_SOURCE_TYPES,
        page_scopes=AD_PAGE_SCOPES,
    )


@admin_bp.route("/ads/<uuid:id>/toggle", methods=["POST"])
@login_required
@role_required("admin")
@protected_capability_required
def ads_toggle(id: uuid.UUID):
    slot = AdSlot.query.filter_by(id=id, organization_id=g.organization.id).first_or_404()
    slot.is_active = not slot.is_active
    db.session.commit()
    flash(f"Ad slot '{slot.title}' {'activated' if slot.is_active else 'paused'}.", "info")
    return redirect(url_for("admin.ads_list"))
