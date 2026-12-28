"""
Agency Admin <-> Platform Connect, Issue Discussion, and Commercial Contract Routes (Milestone P27).
Strictly tenant-scoped to g.organization.id and guarded by admin RBAC.
"""

import json
import uuid

from flask import Response, abort, flash, g, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.admin import admin_bp
from app.auth.decorators import protected_capability_required, role_required
from app.extensions import db
from app.models.agency_platform import AgencyContract
from app.models.audit_log import AuditLog
from app.services import billing_service, contract_connect_service


@admin_bp.route("/platform-connect", methods=["GET"])
@login_required
@role_required("admin")
@protected_capability_required
def platform_connect_hub():
    overview = billing_service.get_tenant_billing_overview(g.organization.id)
    connect_ctx = contract_connect_service.get_org_contract_and_connect_context(g.organization.id)
    visible_contracts = [c for c in connect_ctx["contracts"] if c.status != "draft"]
    thread_scope = (request.args.get("scope") or "all").strip().lower()
    all_threads = connect_ctx["threads"]
    staff_threads_count = sum(1 for t in all_threads if t.opened_by_role == "staff")
    if thread_scope == "staff":
        filtered_threads = [t for t in all_threads if t.opened_by_role == "staff"]
    elif thread_scope == "commercial":
        filtered_threads = [t for t in all_threads if t.opened_by_role != "staff"]
    else:
        thread_scope = "all"
        filtered_threads = all_threads
    connect_ctx["threads"] = filtered_threads
    db.session.commit()
    return render_template(
        "admin/platform_connect.html",
        overview=overview,
        visible_contracts=visible_contracts,
        billing_mode_descriptions=billing_service.BILLING_MODE_DESCRIPTIONS,
        thread_scope=thread_scope,
        all_threads_count=len(all_threads),
        staff_threads_count=staff_threads_count,
        **connect_ctx,
    )


@admin_bp.route("/platform-connect/contracts/<uuid:contract_id>/accept", methods=["POST"])
@login_required
@role_required("admin")
@protected_capability_required
def accept_platform_contract(contract_id: uuid.UUID):
    contract = AgencyContract.query.filter_by(id=contract_id, organization_id=g.organization.id).first_or_404()
    if contract.status != "pending_acceptance":
        flash("Only contracts awaiting agency acceptance can be signed.", "warning")
        return redirect(url_for("admin.platform_connect_hub"))

    if request.form.get("confirm_acceptance") not in ("on", "true", "1", "yes"):
        flash("Please check the confirmation box to accept contract & billing terms.", "danger")
        return redirect(url_for("admin.platform_connect_hub"))

    signer_name = (request.form.get("accepted_by_name") or current_user.name or current_user.email).strip()
    sig_title = (request.form.get("agency_signatory_title") or "").strip()
    try:
        if sig_title:
            contract.agency_signatory_title = sig_title[:120]
        signed_pdf_file = request.files.get("signed_pdf")
        if signed_pdf_file and getattr(signed_pdf_file, "filename", ""):
            contract_connect_service.save_signed_contract_pdf(
                contract,
                signed_pdf_file,
                uploaded_by=signer_name,
            )
        activated = contract_connect_service.activate_contract(
            contract.id,
            g.organization.id,
            accepted_by_user_id=current_user.id,
            accepted_by_name=signer_name,
            sync_billing=True,
        )
        audit = AuditLog.record(
            actor_id=current_user.id,
            action="contract.accept",
            target_type="agency_contract",
            target_id=0,
            details=json.dumps(
                {
                    "contract_id": str(activated.id),
                    "contract_number": activated.contract_number,
                    "accepted_by_name": signer_name,
                }
            ),
        )
        db.session.add(audit)
        db.session.commit()
        flash(
            f"Contract {activated.contract_number} accepted! Billing settings and subscription tier are now aligned.",
            "success",
        )
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "danger")
    return redirect(url_for("admin.platform_connect_hub"))


@admin_bp.route("/platform-connect/contracts/<uuid:contract_id>/pdf", methods=["GET"])
@login_required
@role_required("admin")
@protected_capability_required
def download_platform_contract_pdf(contract_id: uuid.UUID):
    contract = AgencyContract.query.filter_by(id=contract_id, organization_id=g.organization.id).first_or_404()
    if contract.status == "draft":
        abort(404)
    kind = (request.args.get("kind") or "generated").strip().lower()
    inline = (request.args.get("inline") or "").strip().lower() in ("1", "true", "yes")
    try:
        pdf_bytes = contract_connect_service.load_contract_pdf_bytes(
            contract,
            g.organization,
            kind="signed" if kind == "signed" else "generated",
        )
        db.session.commit()
    except FileNotFoundError:
        abort(404)
    disposition = "inline" if inline else "attachment"
    suffix = "_signed" if kind == "signed" else ""
    return Response(
        pdf_bytes,
        mimetype="application/pdf",
        headers={"Content-Disposition": f'{disposition}; filename="{contract.contract_number}{suffix}.pdf"'},
    )


@admin_bp.route("/platform-connect/contracts/<uuid:contract_id>/docx", methods=["GET"])
@login_required
@role_required("admin")
@protected_capability_required
def download_platform_contract_docx(contract_id: uuid.UUID):
    contract = AgencyContract.query.filter_by(id=contract_id, organization_id=g.organization.id).first_or_404()
    if contract.status == "draft":
        abort(404)
    docx_bytes = contract_connect_service.render_contract_docx(contract, g.organization)
    return Response(
        docx_bytes,
        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{contract.contract_number}.docx"'},
    )


@admin_bp.route("/platform-connect/contracts/<uuid:contract_id>/signed-pdf", methods=["POST"])
@login_required
@role_required("admin")
@protected_capability_required
def upload_signed_platform_contract_pdf(contract_id: uuid.UUID):
    contract = AgencyContract.query.filter_by(id=contract_id, organization_id=g.organization.id).first_or_404()
    if contract.status == "draft":
        abort(404)
    try:
        uploader = (current_user.name or current_user.email or "Agency Admin").strip()
        contract_connect_service.save_signed_contract_pdf(
            contract,
            request.files.get("signed_pdf"),
            uploaded_by=uploader,
        )
        db.session.commit()
        flash(f"Signed PDF uploaded for contract {contract.contract_number}.", "success")
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "danger")
    return redirect(url_for("admin.platform_connect_hub"))


@admin_bp.route("/platform-connect/threads", methods=["POST"])
@login_required
@role_required("admin")
@protected_capability_required
def create_platform_thread():
    try:
        c_raw = request.form.get("contract_id", "").strip()
        inv_raw = request.form.get("invoice_id", "").strip()
        contract_id = uuid.UUID(c_raw) if c_raw else None
        invoice_id = uuid.UUID(inv_raw) if inv_raw else None

        thread = contract_connect_service.create_thread(
            g.organization.id,
            subject=request.form.get("subject", ""),
            category=request.form.get("category", "general"),
            priority=request.form.get("priority", "normal"),
            initial_message=request.form.get("message", ""),
            opened_by_role="tenant_admin",
            opened_by_name=current_user.name or "Agency Admin",
            opened_by_email=current_user.email,
            contract_id=contract_id,
            invoice_id=invoice_id,
            sender_user_id=current_user.id,
        )
        audit = AuditLog.record(
            actor_id=current_user.id,
            action="platform_connect.thread_create",
            target_type="agency_discussion_thread",
            target_id=0,
            details=json.dumps(
                {"thread_id": str(thread.id), "thread_number": thread.thread_number}
            ),
        )
        db.session.add(audit)
        db.session.commit()
        flash(f"Discussion {thread.thread_number} sent to Platform Team.", "success")
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "danger")
    return redirect(url_for("admin.platform_connect_hub") + "#discussions")


@admin_bp.route("/platform-connect/threads/<uuid:thread_id>/reply", methods=["POST"])
@login_required
@role_required("admin")
@protected_capability_required
def reply_platform_thread(thread_id: uuid.UUID):
    thread = contract_connect_service.get_thread_for_org(thread_id, g.organization.id)
    if thread is None:
        abort(404)
    try:
        contract_connect_service.post_message(
            thread.id,
            g.organization.id,
            sender_role="tenant_admin",
            sender_name=current_user.name or "Agency Admin",
            sender_email=current_user.email,
            body=request.form.get("body", ""),
            sender_user_id=current_user.id,
            is_internal_note=False,
        )
        db.session.commit()
        flash(f"Reply sent on {thread.thread_number}.", "success")
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "danger")
    return redirect(url_for("admin.platform_connect_hub") + "#discussions")


@admin_bp.route("/platform-connect/threads/<uuid:thread_id>/status", methods=["POST"])
@login_required
@role_required("admin")
@protected_capability_required
def update_platform_thread_status(thread_id: uuid.UUID):
    thread = contract_connect_service.get_thread_for_org(thread_id, g.organization.id)
    if thread is None:
        abort(404)
    requested = (request.form.get("status") or "resolved").strip().lower()
    if requested not in ("resolved", "awaiting_platform", "open"):
        flash("Agency can mark a discussion as Open or Resolved.", "warning")
        return redirect(url_for("admin.platform_connect_hub") + "#discussions")
    try:
        contract_connect_service.update_thread_status(thread.id, g.organization.id, requested)
        db.session.commit()
        flash(f"Thread {thread.thread_number} updated to '{requested.replace('_', ' ')}'.", "success")
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "danger")
    return redirect(url_for("admin.platform_connect_hub") + "#discussions")
