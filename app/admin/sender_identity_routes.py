"""Tenant Admin sender identity request and category-default management routes (P16)."""

from typing import Any
import uuid

from flask import flash, g, redirect, render_template, request, url_for
from flask_login import login_required

from app.admin import admin_bp
from app.auth.decorators import protected_capability_required, role_required
from app.extensions import db
from app.models.tenant_sender_identity import TenantSenderIdentity
from app.services import sender_identity_service
from app.services.sender_identity_service import SenderIdentityError


@admin_bp.route("/sender-identities", methods=["GET", "POST"])
@login_required
@role_required("admin")
@protected_capability_required
def sender_identities() -> Any:
    """Lists tenant sender identities and handles new identity requests."""
    if request.method == "POST":
        channel = request.form.get("channel", "").strip().lower()
        kind = request.form.get("kind", "").strip().lower()
        value = request.form.get("value", "").strip()

        creds = {}
        if channel == "email":
            if request.form.get("sendgrid_api_key", "").strip():
                creds["sendgrid_api_key"] = request.form.get("sendgrid_api_key", "").strip()
        elif channel == "sms":
            if request.form.get("twilio_account_sid", "").strip():
                creds["twilio_account_sid"] = request.form.get("twilio_account_sid", "").strip()
            if request.form.get("twilio_auth_token", "").strip():
                creds["twilio_auth_token"] = request.form.get("twilio_auth_token", "").strip()
        elif channel == "whatsapp":
            if request.form.get("whatsapp_access_token", "").strip():
                creds["whatsapp_access_token"] = request.form.get("whatsapp_access_token", "").strip()
            if request.form.get("whatsapp_phone_number_id", "").strip():
                creds["whatsapp_phone_number_id"] = request.form.get("whatsapp_phone_number_id", "").strip()

        try:
            sender_identity_service.request_identity(
                organization_id=g.organization_id,
                channel=channel,
                kind=kind,
                value=value,
                credentials=creds or None,
            )
            db.session.commit()
            flash("Sender identity requested. Awaiting Platform Admin ownership verification.", "success")
            return redirect(url_for("admin.sender_identities"))
        except SenderIdentityError as err:
            db.session.rollback()
            flash(str(err), "danger")

    identities = (
        TenantSenderIdentity.query.filter_by(organization_id=g.organization_id)
        .order_by(TenantSenderIdentity.created_at.desc())
        .all()
    )
    return render_template("admin/sender_identities.html", identities=identities)


@admin_bp.route("/sender-identities/<uuid:id>/default", methods=["POST"])
@login_required
@role_required("admin")
@protected_capability_required
def sender_identity_set_default(id: uuid.UUID) -> Any:
    """Selects a verified sender identity as default for transactional, campaign, or all messages."""
    identity = TenantSenderIdentity.query.filter_by(
        id=id,
        organization_id=g.organization_id,
    ).first_or_404()

    category = request.form.get("default_category", "all").strip().lower()
    try:
        sender_identity_service.set_default_identity(identity, category=category)
        db.session.commit()
        flash(f"Updated default sender for {identity.channel} ({category}).", "success")
    except SenderIdentityError as err:
        db.session.rollback()
        flash(str(err), "danger")
    return redirect(url_for("admin.sender_identities"))


@admin_bp.route("/sender-identities/<uuid:id>/verify-otp", methods=["POST"])
@login_required
@role_required("admin")
@protected_capability_required
def sender_identity_verify_otp(id: uuid.UUID) -> Any:
    """Verifies an SMS OTP ownership challenge on a pending sender identity."""
    identity = TenantSenderIdentity.query.filter_by(
        id=id,
        organization_id=g.organization_id,
    ).first_or_404()

    otp = request.form.get("otp_code", "").strip()
    if sender_identity_service.verify_sms_otp_challenge(identity, otp):
        db.session.commit()
        flash("Phone ownership OTP confirmed. Platform Admin can now complete approval.", "success")
    else:
        flash("Invalid or expired OTP code.", "danger")
    return redirect(url_for("admin.sender_identities"))
