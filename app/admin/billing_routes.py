"""
Tenant Admin Billing Usage Statement & API Key Management Routes (Milestone P19).
"""

import os
import uuid

from flask import Response, flash, g, redirect, render_template, request, url_for
from flask_login import login_required

from app.admin import admin_bp
from app.auth.decorators import protected_capability_required, role_required
from app.extensions import db
from app.models.billing import PlatformTenantInvoice, TenantApiKey
from app.services import billing_service, contract_connect_service


@admin_bp.route("/billing", methods=["GET"])
@login_required
@role_required("admin")
@protected_capability_required
def billing_dashboard():
    overview = billing_service.get_tenant_billing_overview(g.organization.id)
    connect_ctx = contract_connect_service.get_org_contract_and_connect_context(g.organization.id)
    api_keys = (
        TenantApiKey.query.filter_by(organization_id=g.organization.id)
        .order_by(TenantApiKey.created_at.desc())
        .all()
    )
    return render_template(
        "admin/billing.html",
        statement=overview["statement"],
        overview=overview,
        billing_mode_descriptions=billing_service.BILLING_MODE_DESCRIPTIONS,
        api_keys=api_keys,
        active_contract=connect_ctx["active_contract"],
        pending_contracts=connect_ctx["pending_contracts"],
        open_thread_count=connect_ctx["open_thread_count"],
    )


@admin_bp.route("/billing/invoices/<uuid:invoice_id>/pdf", methods=["GET"])
@login_required
@role_required("admin")
@protected_capability_required
def download_platform_invoice_pdf(invoice_id: uuid.UUID):
    inv = PlatformTenantInvoice.query.filter_by(id=invoice_id, organization_id=g.organization.id).first_or_404()
    pdf_bytes = None
    if inv.pdf_path:
        abs_p = inv.pdf_path if os.path.isabs(inv.pdf_path) else os.path.join(os.getcwd(), inv.pdf_path)
        if os.path.exists(abs_p):
            with open(abs_p, "rb") as fh:
                pdf_bytes = fh.read()
    if pdf_bytes is None:
        pdf_bytes = billing_service.render_platform_invoice_pdf(inv, g.organization)
        db.session.commit()
    return Response(
        pdf_bytes,
        mimetype="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{inv.invoice_number}.pdf"'},
    )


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
