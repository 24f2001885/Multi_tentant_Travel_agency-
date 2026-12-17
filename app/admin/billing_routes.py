"""
Tenant Admin Billing Usage Statement & API Key Management Routes (Milestone P19).
"""

import uuid

from flask import flash, g, redirect, render_template, request, url_for
from flask_login import login_required

from app.admin import admin_bp
from app.auth.decorators import protected_capability_required, role_required
from app.extensions import db
from app.models.billing import TenantApiKey
from app.services import billing_service


@admin_bp.route("/billing", methods=["GET"])
@login_required
@role_required("admin")
@protected_capability_required
def billing_dashboard():
    statement = billing_service.get_monthly_statement(g.organization.id)
    api_keys = (
        TenantApiKey.query.filter_by(organization_id=g.organization.id)
        .order_by(TenantApiKey.created_at.desc())
        .all()
    )
    return render_template("admin/billing.html", statement=statement, api_keys=api_keys)


@admin_bp.route("/billing/api-keys", methods=["POST"])
@login_required
@role_required("admin")
@protected_capability_required
def create_api_key():
    name = request.form.get("name", "").strip()
    scopes = request.form.getlist("scopes") or ["messages:send", "messages:read"]
    rate_limit = request.form.get("rate_limit_per_min", "60")
    try:
        row, raw_key = billing_service.create_api_key(
            org_id=g.organization.id,
            name=name,
            scopes=scopes,
            rate_limit_per_min=int(rate_limit or 60),
        )
        db.session.commit()
        flash(f"API key created (save now, shown once): {raw_key}", "success")
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "danger")
    return redirect(url_for("admin.billing_dashboard"))


@admin_bp.route("/billing/api-keys/<uuid:id>/revoke", methods=["POST"])
@login_required
@role_required("admin")
@protected_capability_required
def revoke_api_key(id: uuid.UUID):
    row = TenantApiKey.query.filter_by(id=id, organization_id=g.organization.id).first_or_404()
    row.is_active = False
    db.session.commit()
    flash(f"API key '{row.name}' revoked.", "warning")
    return redirect(url_for("admin.billing_dashboard"))
