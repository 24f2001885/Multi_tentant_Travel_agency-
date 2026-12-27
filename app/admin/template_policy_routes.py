"""
Tenant Admin routes for Message Templates, Preview/Test-Send, Meta Sync,
and Versioned Policies (Milestone P17).
"""

import json
import uuid

from flask import abort, flash, g, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.admin import admin_bp
from app.auth.decorators import protected_capability_required, role_required
from app.extensions import db
from app.models.audit_log import AuditLog
from app.models.message_template import MessageTemplate, MessageTemplateRequest
from app.models.policy import POLICY_TYPES
from app.services import notification_service, policy_service, template_service


@admin_bp.route("/templates", methods=["GET", "POST"])
@login_required
@role_required("admin")
@protected_capability_required
def templates_list():
    if request.method == "POST":
        request_mode = (request.form.get("request_mode") or "").strip().lower()
        custom_event_key = request.form.get("custom_event_key", "").strip()
        existing_event_key = request.form.get("event_key", "").strip()
        if request_mode == "request_new":
            if not custom_event_key:
                flash("Please enter a New System Event Key (e.g. trek_reminder_24h).", "danger")
                return redirect(url_for("admin.templates_list"))
            if custom_event_key.strip().lower() in template_service.EVENT_CATALOG:
                flash(
                    f"System event '{custom_event_key}' already exists — choose 'Update Existing Message' to edit it.",
                    "warning",
                )
                return redirect(url_for("admin.templates_list"))
            event_key = custom_event_key
            allow_custom = True
        elif request_mode == "update_existing":
            event_key = existing_event_key
            allow_custom = bool(existing_event_key)
        else:
            event_key = custom_event_key or existing_event_key
            allow_custom = bool(custom_event_key)

        channel = request.form.get("channel", "").strip()
        subject = request.form.get("subject", "").strip() or None
        body = request.form.get("body", "").strip()
        action_button_label = request.form.get("action_button_label", "").strip() or None
        action_button_url_var = request.form.get("action_button_url_var", "").strip() or None
        meta_template_name = request.form.get("meta_template_name", "").strip() or None
        meta_category = request.form.get("meta_category", "").strip() or None
        include_policy_footer = request.form.get("include_policy_footer") in ("on", "true", "1", "yes")

        try:
            req = template_service.submit_template_change_request(
                org_id=g.organization_id,
                requested_by_user_id=current_user.id,
                event_key=event_key,
                channel=channel,
                subject=subject,
                body=body,
                action_button_label=action_button_label,
                action_button_url_var=action_button_url_var,
                meta_template_name=meta_template_name,
                meta_category=meta_category,
                include_policy_footer=include_policy_footer,
                allow_custom=allow_custom,
                variant_label=request.form.get("variant_label", "").strip() or None,
            )
            db.session.commit()
            flash(
                f"Submitted template update request for {req.event_key} ({req.channel}, {req.variant_label or 'variant'}) to Platform Admin for review & Meta submission.",
                "success",
            )
            return redirect(url_for("admin.templates_list"))
        except (ValueError, template_service.TemplateSecurityError) as exc:
            db.session.rollback()
            flash(str(exc), "danger")

    matrix = template_service.list_catalog_matrix(g.organization_id)
    approved_wa = template_service.list_approved_whatsapp_templates(g.organization_id)
    requests = (
        MessageTemplateRequest.query.filter_by(organization_id=g.organization_id)
        .order_by(MessageTemplateRequest.created_at.desc())
        .all()
    )
    awaiting_tenant = [r for r in requests if r.status == "awaiting_tenant_approval"]
    return render_template(
        "admin/templates_list.html",
        matrix=matrix,
        requests=requests,
        awaiting_tenant=awaiting_tenant,
        event_catalog=template_service.EVENT_CATALOG,
        allowed_vars=sorted(template_service.ALLOWED_TEMPLATE_VARIABLES),
        approved_wa=approved_wa,
    )


@admin_bp.route("/templates/requests/<uuid:req_id>/tenant-approve", methods=["POST"])
@login_required
@role_required("admin")
@protected_capability_required
def templates_request_tenant_approve(req_id: uuid.UUID):
    req = MessageTemplateRequest.query.filter_by(
        id=req_id, organization_id=g.organization_id
    ).first_or_404()
    try:
        tpl = template_service.tenant_approve_template_request(
            req,
            g.organization_id,
            tenant_user_id=current_user.id,
        )
        db.session.add(
            AuditLog.record(
                actor_id=current_user.id,
                action="template.tenant_approve",
                target_type="message_template",
                target_id=0,
                details=json.dumps(
                    {
                        "event_key": tpl.event_key,
                        "channel": tpl.channel,
                        "variant_label": tpl.variant_label,
                        "version": tpl.version,
                    }
                ),
            )
        )
        db.session.commit()
        flash(
            f"Approved & activated {tpl.variant_label or f'v{tpl.version}'} for {tpl.event_key} ({tpl.channel}).",
            "success",
        )
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "danger")
    return redirect(url_for("admin.templates_list"))


@admin_bp.route("/templates/requests/<uuid:req_id>/tenant-reject", methods=["POST"])
@login_required
@role_required("admin")
@protected_capability_required
def templates_request_tenant_reject(req_id: uuid.UUID):
    req = MessageTemplateRequest.query.filter_by(
        id=req_id, organization_id=g.organization_id
    ).first_or_404()
    try:
        template_service.tenant_reject_template_request(
            req,
            g.organization_id,
            tenant_user_id=current_user.id,
            notes=request.form.get("notes", ""),
        )
        db.session.commit()
        flash(f"Declined proposed change for {req.event_key} ({req.channel}).", "info")
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "danger")
    return redirect(url_for("admin.templates_list"))


@admin_bp.route("/templates/revert", methods=["POST"])
@login_required
@role_required("admin")
@protected_capability_required
def templates_revert_default():
    event_key = request.form.get("event_key", "").strip()
    channel = request.form.get("channel", "").strip()
    try:
        template_service.revert_template_to_platform_default(g.organization_id, event_key, channel)
        db.session.commit()
        flash(f"Reverted {event_key} ({channel}) to Platform Default (saved versions preserved).", "info")
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "danger")
    return redirect(url_for("admin.templates_list"))


@admin_bp.route("/templates/preview", methods=["POST"])
@login_required
@role_required("admin")
@protected_capability_required
def templates_preview():
    event_key = request.form.get("event_key", "").strip()
    channel = request.form.get("channel", "email").strip()
    subject = request.form.get("subject", "")
    body = request.form.get("body", "")
    template_id = request.form.get("template_id", "").strip()

    try:
        if template_id:
            try:
                tpl_uuid = uuid.UUID(template_id)
            except (ValueError, TypeError):
                return jsonify({"ok": False, "error": "Invalid template_id"}), 400
            tpl = MessageTemplate.query.filter_by(
                id=tpl_uuid,
                organization_id=g.organization_id,
            ).first_or_404()
        else:
            canonical_key = template_service.normalize_event_key(event_key)
            tpl = template_service.StarterTemplateFallback(
                canonical_key,
                channel,
                organization_id=g.organization_id,
            )
            if subject:
                tpl.subject = subject
            if body:
                tpl.body = body
        sample_ctx = template_service.build_sample_context(tpl.event_key, org=getattr(g, "organization", None))
        rendered = template_service.render_template_object(tpl, sample_ctx)
        return jsonify({"ok": True, **rendered})
    except (ValueError, template_service.TemplateSecurityError) as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@admin_bp.route("/templates/<uuid:id>/test-send", methods=["POST"])
@login_required
@role_required("admin")
@protected_capability_required
def templates_test_send(id):
    tpl = MessageTemplate.query.filter_by(
        id=id,
        organization_id=g.organization_id,
    ).first_or_404()

    org = getattr(g, "organization", None)
    sample_ctx = template_service.build_sample_context(tpl.event_key, org=org)
    try:
        rendered = template_service.render_template_object(tpl, sample_ctx)
    except (ValueError, template_service.TemplateSecurityError) as exc:
        flash(str(exc), "danger")
        return redirect(url_for("admin.templates_list"))

    recipient = request.form.get("recipient", "").strip()
    if tpl.channel == "email":
        target = recipient or current_user.email
        notification_service.send_test_email(
            recipient_email=target,
            subject=rendered["subject"] or f"Test: {tpl.event_key}",
            body=rendered["body"],
            org=org,
        )
    elif tpl.channel == "sms":
        target = recipient or f"{current_user.mobile_country_code}{current_user.mobile_number}"
        notification_service.send_test_sms(recipient_mobile=target, body=rendered["body"])
    elif tpl.channel == "whatsapp":
        target = recipient or f"{current_user.mobile_country_code}{current_user.mobile_number}"
        notification_service.send_test_whatsapp(
            recipient_mobile=target,
            template_name=tpl.meta_template_name or tpl.event_key,
            body=rendered["body"],
        )
    flash(f"Sample test send triggered for {tpl.event_key} ({tpl.channel}).", "info")
    return redirect(url_for("admin.templates_list"))


@admin_bp.route("/templates/<uuid:id>/meta-submit", methods=["POST"])
@login_required
@role_required("admin")
@protected_capability_required
def templates_meta_submit(id):
    MessageTemplate.query.filter_by(
        id=id,
        organization_id=g.organization_id,
    ).first_or_404()
    abort(403)


@admin_bp.route("/templates/<uuid:id>/meta-sync", methods=["POST"])
@login_required
@role_required("admin")
@protected_capability_required
def templates_meta_sync(id):
    MessageTemplate.query.filter_by(
        id=id,
        organization_id=g.organization_id,
    ).first_or_404()
    abort(403)


@admin_bp.route("/policies", methods=["GET", "POST"])
@login_required
@role_required("admin")
@protected_capability_required
def policies_manage():
    if request.method == "POST":
        action = (request.form.get("action") or "publish").strip().lower()
        try:
            if action == "restore":
                ver_id = uuid.UUID((request.form.get("version_id") or "").strip())
                pol = policy_service.restore_policy_version(g.organization_id, ver_id)
                audit = AuditLog.record(
                    actor_id=current_user.id,
                    action="policy.restore",
                    target_type="policy",
                    target_id=0,
                    details=json.dumps({"policy_type": pol.policy_type, "version": pol.version}),
                )
                db.session.add(audit)
                db.session.commit()
                flash(f"Restored {pol.policy_type} policy as new saved version v{pol.version}.", "success")
                return redirect(url_for("admin.policies_manage"))
            if action == "revert_default":
                policy_type = request.form.get("policy_type", "").strip()
                policy_service.revert_to_platform_default(g.organization_id, policy_type)
                audit = AuditLog.record(
                    actor_id=current_user.id,
                    action="policy.revert_default",
                    target_type="policy",
                    target_id=0,
                    details=json.dumps({"policy_type": policy_type}),
                )
                db.session.add(audit)
                db.session.commit()
                flash(
                    f"Reverted {policy_type} to Platform Default (all previous agency versions remain saved).",
                    "info",
                )
                return redirect(url_for("admin.policies_manage"))

            policy_type = request.form.get("policy_type", "").strip()
            title = request.form.get("title", "").strip()
            body = request.form.get("body", "").strip()
            pol = policy_service.publish_policy(
                org_id=g.organization_id,
                policy_type=policy_type,
                title=title,
                body=body,
            )
            audit = AuditLog.record(
                actor_id=current_user.id,
                action="policy.publish",
                target_type="policy",
                target_id=0,
                details=json.dumps({"policy_type": pol.policy_type, "version": pol.version}),
            )
            db.session.add(audit)
            db.session.commit()
            flash(f"Published {pol.policy_type} policy v{pol.version}.", "success")
            return redirect(url_for("admin.policies_manage"))
        except (ValueError, TypeError) as exc:
            db.session.rollback()
            flash(str(exc), "danger")

    policies = policy_service.list_resolved_policies(g.organization_id)
    return render_template("admin/policies.html", policies=policies, policy_types=POLICY_TYPES)
