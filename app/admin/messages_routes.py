"""
Tenant Admin routes for "Messages Sent" ledger, retries, and Saved Test Recipients (Milestone P18).
"""

import uuid

from flask import flash, g, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.admin import admin_bp
from app.auth.decorators import requires_capability, role_required
from app.extensions import db
from app.models.message_log import MessageLog, SavedTestRecipient
from app.services import message_log_service


@admin_bp.route("/messages", methods=["GET"])
@login_required
@role_required("admin", "staff")
def messages_sent():
    active_tab = (request.args.get("category") or "all").strip().lower()
    channel_filter = (request.args.get("channel") or "").strip().lower()

    query = MessageLog.query.filter_by(organization_id=g.organization.id)
    if active_tab != "all":
        query = query.filter_by(category=active_tab)
    if channel_filter in ("email", "sms", "whatsapp"):
        query = query.filter_by(channel=channel_filter)

    logs = query.order_by(MessageLog.created_at.desc()).limit(200).all()
    all_org_logs = (
        MessageLog.query.filter_by(organization_id=g.organization.id)
        .order_by(MessageLog.created_at.desc())
        .limit(500)
        .all()
    )
    summary = message_log_service.get_daily_summary(all_org_logs)
    layout = "shared/sidebar_admin.html" if current_user.role == "admin" else "shared/sidebar_staff.html"
    return render_template(
        "admin/messages_sent.html",
        logs=logs,
        summary=summary,
        active_tab=active_tab,
        channel_filter=channel_filter,
        subtabs=message_log_service.SUBTAB_FILTERS,
        layout=layout,
    )


@admin_bp.route("/messages/<uuid:id>/retry", methods=["POST"])
@login_required
@role_required("admin", "staff")
@requires_capability("campaigns.compose")
def messages_retry_single(id: uuid.UUID):
    entry = MessageLog.query.filter_by(id=id, organization_id=g.organization.id).first_or_404()
    res = message_log_service.retry_message(entry, actor=current_user, bypass_backoff=True)
    db.session.commit()
    flash(f"Message retry result: {res} (attempt {entry.attempt_count}/{entry.max_attempts}).", "info")
    return redirect(url_for("admin.messages_sent", category=request.args.get("category", "all")))


@admin_bp.route("/messages/bulk-retry", methods=["POST"])
@login_required
@role_required("admin", "staff")
@requires_capability("campaigns.compose")
def messages_retry_bulk():
    raw_ids = request.form.getlist("log_ids")
    parsed_ids = []
    for raw in raw_ids:
        try:
            parsed_ids.append(uuid.UUID(raw))
        except (ValueError, TypeError):
            continue
    if not parsed_ids:
        flash("Select at least one failed message to retry.", "warning")
        return redirect(url_for("admin.messages_sent"))

    counts = message_log_service.bulk_retry_failed(g.organization.id, parsed_ids, actor=current_user)
    db.session.commit()
    flash(
        f"Bulk retry finished: {counts['sent']} sent, {counts['failed']} failed, "
        f"{counts['dead_letter']} dead-letter, {counts['blocked']} consent-blocked.",
        "info",
    )
    return redirect(url_for("admin.messages_sent"))


@admin_bp.route("/campaigns/test-recipients", methods=["POST"])
@login_required
@role_required("admin", "staff")
@requires_capability("campaigns.compose")
def add_test_recipient():
    label = request.form.get("label", "").strip()
    email = request.form.get("email", "").strip() or None
    mobile = request.form.get("mobile", "").strip() or None
    next_url = request.form.get("next") or url_for("admin.campaigns_list")
    try:
        message_log_service.add_saved_test_recipient(
            org_id=g.organization.id,
            user_id=current_user.id,
            label=label,
            email=email,
            mobile=mobile,
        )
        db.session.commit()
        flash("Test recipient added.", "success")
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "danger")
    return redirect(next_url)


@admin_bp.route("/campaigns/test-recipients/<uuid:id>/delete", methods=["POST"])
@login_required
@role_required("admin", "staff")
@requires_capability("campaigns.compose")
def delete_test_recipient(id: uuid.UUID):
    rec = SavedTestRecipient.query.filter_by(
        id=id,
        organization_id=g.organization.id,
        user_id=current_user.id,
    ).first_or_404()
    db.session.delete(rec)
    db.session.commit()
    flash("Saved test recipient removed.", "info")
    return redirect(request.form.get("next") or url_for("admin.campaigns_list"))
