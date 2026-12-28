"""
Platform Admin console routes (UI/UX v2 §3.2).
Every route except login uses @platform_admin_required. Runs under tenant_bypass().
"""

import os
import uuid
from typing import Any, Optional

from flask import (
    abort,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from sqlalchemy import func

from app.extensions import db, limiter
from app.models.booking import Booking
from app.models.domain import Domain
from app.models.organization import Organization
from app.models.platform_admin import PlatformAdmin
from app.platform import platform_bp, platform_root_bp
from app.platform.auth import (
    current_platform_admin,
    platform_admin_required,
    platform_login,
    platform_logout,
)
from app.platform.forms import (
    CustomDomainForm,
    OnboardOrganizationForm,
    OrganizationPayoutForm,
    PlatformChangePasswordForm,
    PlatformForcedPasswordChangeForm,
    PlatformLoginForm,
    PlatformProfileForm,
)
from app.services import tenancy_service
from app.services.tenant_features_service import (
    AVAILABLE_TENANT_FEATURES,
    SUBSCRIPTION_TIERS,
    update_organization_subscription,
)
from app.tenancy.scoping import tenant_bypass


@platform_bp.route("/login", methods=["GET", "POST"])
@limiter.limit("5 per minute")
def login() -> Any:
    """Platform Admin login route with rate limiting."""
    existing = current_platform_admin()
    if existing:
        if getattr(existing, "must_reset_password", False):
            return redirect(url_for("platform.forced_password_change"))
        return redirect(url_for("platform.dashboard"))

    form = PlatformLoginForm()
    if form.validate_on_submit():
        admin = platform_login(form.email.data, form.password.data)
        if admin:
            if getattr(admin, "must_reset_password", False):
                flash("Please set a new password before continuing.", "warning")
                return redirect(url_for("platform.forced_password_change"))
            flash(f"Welcome back, {admin.name}.", "success")
            return redirect(url_for("platform.dashboard"))
        flash("Invalid email or password.", "danger")

    return render_template("platform/login.html", form=form)


@platform_bp.route("/forced-password-change", methods=["GET", "POST"])
@platform_admin_required
def forced_password_change() -> Any:
    """Requires seeded Platform Admins to rotate their default password on first login."""
    admin = current_platform_admin()
    form = PlatformForcedPasswordChangeForm()
    if form.validate_on_submit():
        with tenant_bypass():
            target = db.session.get(PlatformAdmin, admin.id)
            target.set_password(form.new_password.data)
            target.must_reset_password = False
            db.session.commit()
        flash("Password updated. Welcome to the Platform Console.", "success")
        return redirect(url_for("platform.dashboard"))

    return render_template("platform/forced_password_change.html", admin=admin, form=form)


@platform_bp.route("/logout", methods=["POST"])
def logout() -> Any:
    """Platform Admin logout."""
    platform_logout()
    flash("You have been signed out of the Platform Console.", "info")
    return redirect(url_for("platform.login"))


@platform_bp.route("/dashboard", methods=["GET"])
@platform_admin_required
def dashboard() -> Any:
    """Platform dashboard showing tenant statistics and status overviews."""
    admin = current_platform_admin()

    with tenant_bypass():
        total_orgs = Organization.query.count()
        active_orgs = Organization.query.filter_by(status="active").count()
        suspended_orgs = Organization.query.filter_by(status="suspended").count()
        total_bookings = Booking.query.count()

    orgs_data = tenancy_service.list_organizations_with_counts()
    from app.services import monitoring_service
    business_metrics = monitoring_service.get_platform_business_metrics()
    infra_metrics = monitoring_service.get_platform_infra_metrics()

    return render_template(
        "platform/dashboard.html",
        admin=admin,
        total_orgs=total_orgs,
        active_orgs=active_orgs,
        suspended_orgs=suspended_orgs,
        total_bookings=total_bookings,
        orgs=orgs_data,
        business=business_metrics,
        infra=infra_metrics,
    )


@platform_bp.route("/organizations", methods=["GET"])
@platform_root_bp.route("/organizations", methods=["GET"])
@platform_admin_required
def organizations_list() -> Any:
    """List of all tenant organizations."""
    admin = current_platform_admin()
    orgs_data = tenancy_service.list_organizations_with_counts()
    return render_template("platform/organizations_list.html", admin=admin, orgs=orgs_data)


@platform_bp.route("/organizations/new", methods=["GET", "POST"])
@platform_root_bp.route("/organizations/new", methods=["GET", "POST"])
@platform_admin_required
def organization_new() -> Any:
    """Onboards a new organization and shows the one-time temporary password."""
    admin = current_platform_admin()
    form = OnboardOrganizationForm()
    base_domain = os.environ.get("BASE_DOMAIN", "localhost")

    if form.validate_on_submit():
        try:
            org, admin_user, temp_password = tenancy_service.create_organization(
                name=form.name.data,
                subdomain=form.subdomain.data,
                tenant_admin_email=form.tenant_admin_email.data,
                tenant_admin_name=form.tenant_admin_name.data,
                platform_admin=admin,
                theme=form.theme.data if hasattr(form, "theme") and form.theme.data else None,
                subscription_tier=form.subscription_tier.data if hasattr(form, "subscription_tier") and form.subscription_tier.data else "enterprise",
            )
            # Render one-time temporary password result state
            return render_template(
                "platform/onboard_organization.html",
                admin=admin,
                form=form,
                temp_password=temp_password,
                new_org=org,
                admin_user=admin_user,
                base_domain=base_domain,
            )
        except ValueError as err:
            flash(str(err), "danger")

    return render_template(
        "platform/onboard_organization.html",
        admin=admin,
        form=form,
        temp_password=None,
        base_domain=base_domain,
    )


@platform_bp.route("/organizations/<uuid:id>", methods=["GET"])
@platform_root_bp.route("/organizations/<uuid:id>", methods=["GET"])
@platform_admin_required
def organization_detail(id: uuid.UUID) -> Any:
    """Detailed view of an organization, domains, and controls."""
    from datetime import date
    from decimal import Decimal
    from app.services import billing_service, contract_connect_service, platform_config_service
    from app.services.tenant_features_service import get_subscription_tiers

    admin = current_platform_admin()
    with tenant_bypass():
        org = db.session.get(Organization, id)
        if not org:
            abort(404)
        if billing_service.ensure_default_channel_pricing() > 0:
            db.session.commit()
        platform_config_service.ensure_default_plan_configs()
        platform_config_service.ensure_default_platform_settings()
        domains = Domain.query.filter_by(organization_id=org.id).order_by(Domain.is_primary.desc()).all()
        billing_overview = billing_service.get_tenant_billing_overview(org.id)
        connect_ctx = contract_connect_service.get_org_contract_and_connect_context(org.id)
        all_platform_contracts = contract_connect_service.list_platform_contracts()
        base_contract_presets = _serialize_base_contract_presets(all_platform_contracts)
        tenant_settings = platform_config_service.list_effective_settings_for_org(org.id)
        default_gst_rate_pct = platform_config_service.get_setting_decimal(
            "platform_gst_rate_pct", Decimal("18.00"), org_id=org.id
        )
        subscription_tiers = get_subscription_tiers()
        db.session.commit()

    domain_form = CustomDomainForm()
    payout_form = OrganizationPayoutForm(
        razorpay_route_account_id=org.razorpay_route_account_id or "",
        gst_number=org.gst_number or "",
        theme=org.theme or "",
    )
    return render_template(
        "platform/organization_detail.html",
        admin=admin,
        org=org,
        domains=domains,
        domain_form=domain_form,
        payout_form=payout_form,
        subscription_tiers=subscription_tiers,
        available_features=AVAILABLE_TENANT_FEATURES,
        billing_overview=billing_overview,
        tenant_settings=tenant_settings,
        billing_mode_descriptions=billing_service.BILLING_MODE_DESCRIPTIONS,
        default_gst_rate_pct=default_gst_rate_pct,
        base_contracts=all_platform_contracts,
        base_contract_presets=base_contract_presets,
        today_str=date.today().isoformat(),
        **connect_ctx,
    )


@platform_bp.route("/organizations/<uuid:id>/subscription", methods=["POST"])
@platform_admin_required
def organization_update_subscription(id: uuid.UUID) -> Any:
    """Updates SaaS subscription tier and enabled features for a tenant."""
    admin = current_platform_admin()
    with tenant_bypass():
        org = db.session.get(Organization, id)
        if not org:
            abort(404)

        tier = request.form.get("subscription_tier", "starter").strip().lower()
        selected_features = request.form.getlist("features")

        update_organization_subscription(
            org=org,
            tier=tier,
            selected_features=selected_features,
            actor=admin,
        )

    flash(f"Subscription and feature entitlements updated for '{org.name}' ({tier.capitalize()}).", "success")
    return redirect(url_for("platform.organization_detail", id=id))


@platform_bp.route("/organizations/<uuid:id>/payout", methods=["POST"])
@platform_root_bp.route("/organizations/<uuid:id>/payout", methods=["POST"])
@platform_admin_required
def organization_update_payout(id: uuid.UUID) -> Any:
    """Updates Razorpay Route linked account, and optionally GST and UI theme details without clobbering omitted fields."""
    from app.models.platform_access_log import PlatformAccessLog

    admin = current_platform_admin()
    next_target = (request.form.get("next") or "").strip()
    with tenant_bypass():
        org = db.session.get(Organization, id)
        if not org:
            abort(404)

        if "razorpay_route_account_id" in request.form:
            route_acc = request.form.get("razorpay_route_account_id", "").strip()
            if len(route_acc) > 100:
                flash("Razorpay Route Account ID must be 100 characters or fewer.", "danger")
                return redirect(
                    url_for("platform.organizations_list")
                    if next_target == "organizations"
                    else url_for("platform.organization_detail", id=id)
                )
            org.razorpay_route_account_id = route_acc if route_acc else None

        if "gst_number" in request.form:
            gst = request.form.get("gst_number", "").strip()
            org.gst_number = gst[:20] if gst else None

        if "theme" in request.form:
            theme = request.form.get("theme", "").strip()
            org.theme = theme[:100] if theme else None

        db.session.add(
            PlatformAccessLog(
                platform_admin_id=admin.id,
                organization_id=org.id,
                action=f"payout.update:{org.razorpay_route_account_id or 'unlinked'}"[:100],
            )
        )
        db.session.commit()

    if org.razorpay_route_account_id:
        flash(
            f"Route linkage and payout configuration updated for '{org.name}' ({org.razorpay_route_account_id}).",
            "success",
        )
    else:
        flash(f"Payout configuration updated for '{org.name}' (Route unlinked).", "success")

    if next_target == "organizations":
        return redirect(url_for("platform.organizations_list"))
    return redirect(url_for("platform.organization_detail", id=id))


@platform_bp.route("/organizations/<uuid:id>/suspend", methods=["POST"])
@platform_admin_required
def organization_suspend(id: uuid.UUID) -> Any:
    """Suspends an organization."""
    admin = current_platform_admin()
    with tenant_bypass():
        org = db.session.get(Organization, id)
        if not org:
            abort(404)
    tenancy_service.suspend_organization(org, admin)
    flash(f"Organization '{org.name}' has been suspended.", "warning")
    return redirect(url_for("platform.organization_detail", id=id))


@platform_bp.route("/organizations/<uuid:id>/reactivate", methods=["POST"])
@platform_admin_required
def organization_reactivate(id: uuid.UUID) -> Any:
    """Reactivates a suspended organization."""
    admin = current_platform_admin()
    with tenant_bypass():
        org = db.session.get(Organization, id)
        if not org:
            abort(404)
    tenancy_service.reactivate_organization(org, admin)
    flash(f"Organization '{org.name}' has been reactivated.", "success")
    return redirect(url_for("platform.organization_detail", id=id))


@platform_bp.route("/organizations/<uuid:id>/domains", methods=["POST"])
@platform_admin_required
def organization_add_domain(id: uuid.UUID) -> Any:
    """Adds a custom domain to an organization."""
    with tenant_bypass():
        org = db.session.get(Organization, id)
        if not org:
            abort(404)

    form = CustomDomainForm()
    if form.validate_on_submit():
        try:
            tenancy_service.add_custom_domain(org, form.domain_name.data)
            flash(f"Custom domain '{form.domain_name.data}' added.", "success")
        except ValueError as err:
            flash(str(err), "danger")
    else:
        for field, errors in form.errors.items():
            for error in errors:
                flash(error, "danger")

    return redirect(url_for("platform.organization_detail", id=id))


@platform_bp.route("/domains/<uuid:id>/verify", methods=["POST"])
@platform_admin_required
def domain_verify(id: uuid.UUID) -> Any:
    """Marks a custom domain as verified."""
    admin = current_platform_admin()
    with tenant_bypass():
        domain = db.session.get(Domain, id)
        if not domain:
            abort(404)
    tenancy_service.mark_domain_verified(domain, admin)
    flash(f"Domain '{domain.domain_name}' marked as verified.", "success")
    return redirect(url_for("platform.organization_detail", id=domain.organization_id))


@platform_bp.route("/organizations/<uuid:id>/audit-logs", methods=["GET"])
@platform_admin_required
def organization_audit_logs(id: uuid.UUID) -> Any:
    """Cross-tenant audit log viewer with recorded meta-audit access."""
    admin = current_platform_admin()
    with tenant_bypass():
        org = db.session.get(Organization, id)
        if not org:
            abort(404)

    page = request.args.get("page", 1, type=int)
    audit_pagination = tenancy_service.read_tenant_audit_log(
        platform_admin=admin,
        org=org,
        page=page,
        per_page=20,
    )

    return render_template(
        "platform/audit_viewer.html",
        admin=admin,
        org=org,
        pagination=audit_pagination,
        page=page,
    )


@platform_bp.route("/profile", methods=["GET", "POST"])
@platform_admin_required
def profile() -> Any:
    """Platform Admin profile settings and password change."""
    admin = current_platform_admin()
    profile_form = PlatformProfileForm(name=admin.name)
    password_form = PlatformChangePasswordForm()

    if request.method == "POST":
        action = request.form.get("form_action")
        if action == "profile" and profile_form.validate_on_submit():
            with tenant_bypass():
                target = db.session.get(PlatformAdmin, admin.id)
                target.name = profile_form.name.data.strip()
                db.session.commit()
            flash("Profile updated successfully.", "success")
            return redirect(url_for("platform.profile"))

        elif action == "password" and password_form.validate_on_submit():
            with tenant_bypass():
                target = db.session.get(PlatformAdmin, admin.id)
                if not target.check_password(password_form.current_password.data):
                    flash("Incorrect current password.", "danger")
                else:
                    target.set_password(password_form.new_password.data)
                    db.session.commit()
                    flash("Password changed successfully.", "success")
                    return redirect(url_for("platform.profile"))

    return render_template(
        "platform/profile.html",
        admin=admin,
        profile_form=profile_form,
        password_form=password_form,
    )


# --- Milestone P13: Monitoring & Platform Backups ---
@platform_bp.route("/monitoring", methods=["GET"])
@platform_root_bp.route("/monitoring", methods=["GET"])
@platform_admin_required
def monitoring() -> Any:
    """Platform business and infrastructure load monitoring dashboard."""
    from app.services import monitoring_service
    admin = current_platform_admin()
    business_metrics = monitoring_service.get_platform_business_metrics()
    infra_metrics = monitoring_service.get_platform_infra_metrics()
    return render_template(
        "platform/monitoring.html",
        admin=admin,
        business=business_metrics,
        infra=infra_metrics,
    )


@platform_bp.route("/backups", methods=["GET"])
@platform_root_bp.route("/backups", methods=["GET"])
@platform_admin_required
def backups() -> Any:
    """Platform & tenant backup console."""
    from app.models.tenant_backup import TenantBackup
    admin = current_platform_admin()
    with tenant_bypass():
        all_backups = TenantBackup.query.order_by(TenantBackup.created_at.desc()).all()
        orgs = Organization.query.order_by(Organization.name.asc()).all()
    return render_template(
        "platform/backups.html",
        admin=admin,
        backups=all_backups,
        orgs=orgs,
    )


@platform_bp.route("/backups/trigger", methods=["POST"])
@platform_root_bp.route("/backups/trigger", methods=["POST"])
@platform_admin_required
def trigger_backup() -> Any:
    """Triggers either full platform backup or a targeted tenant export."""
    from app.services import backup_service
    admin = current_platform_admin()
    target = request.form.get("target", "all").strip()

    try:
        if target == "all":
            backup = backup_service.create_platform_backup(platform_admin_id=admin.id)
            flash("Full platform backup created successfully.", "success")
        else:
            org_id = uuid.UUID(target)
            backup = backup_service.create_tenant_backup(
                organization_id=org_id,
                triggered_by_platform_admin_id=admin.id,
            )
            flash("Targeted tenant backup created successfully.", "success")
    except Exception as e:
        flash(f"Backup generation failed: {str(e)}", "danger")

    return redirect(url_for("platform.backups"))


@platform_bp.route("/backups/<uuid:id>/download", methods=["GET"])
@platform_root_bp.route("/backups/<uuid:id>/download", methods=["GET"])
@platform_admin_required
def download_backup(id: uuid.UUID) -> Any:
    """Allows platform admin to securely download any backup archive."""
    from flask import send_file
    from app.models.tenant_backup import TenantBackup
    with tenant_bypass():
        backup = db.get_or_404(TenantBackup, id)

    if not os.path.exists(backup.storage_location):
        abort(404)

    dl_name = f"platform_{backup.backup_type}_{backup.created_at.strftime('%Y%m%d_%H%M%S')}.json.gz"
    return send_file(backup.storage_location, as_attachment=True, download_name=dl_name, mimetype="application/gzip")


@platform_bp.route("/audit-logs", methods=["GET"])
@platform_root_bp.route("/audit-logs", methods=["GET"])
@platform_admin_required
def audit_logs() -> Any:
    """Meta-audit trail displaying platform admin accesses across tenants."""
    from app.models.platform_access_log import PlatformAccessLog
    admin = current_platform_admin()
    with tenant_bypass():
        logs = PlatformAccessLog.query.order_by(PlatformAccessLog.created_at.desc()).limit(100).all()
    return render_template("platform/audit_logs.html", admin=admin, logs=logs)


@platform_bp.route("/sender-identities", methods=["GET", "POST"])
@platform_root_bp.route("/sender-identities", methods=["GET", "POST"])
@platform_admin_required
def sender_identities() -> Any:
    """Platform Admin control plane for creating, reviewing, verifying, editing, revoking, and reassigning sender identities."""
    from app.models.tenant_sender_identity import TenantSenderIdentity
    from app.services import sender_identity_service
    admin = current_platform_admin()
    with tenant_bypass():
        if request.method == "POST":
            org_id_raw = request.form.get("organization_id", "").strip()
            try:
                org_id = uuid.UUID(org_id_raw)
            except (ValueError, TypeError):
                flash("Please select a valid target organization.", "danger")
                return redirect(url_for("platform.sender_identities"))

            target_org = db.session.get(Organization, org_id)
            if not target_org:
                flash("Selected organization does not exist.", "danger")
                return redirect(url_for("platform.sender_identities"))

            channel = request.form.get("channel", "").strip().lower()
            kind = request.form.get("kind", "").strip().lower()
            value = request.form.get("value", "").strip()
            verify_now = request.form.get("verify_immediately") in ("1", "true", "on", "yes")
            default_cat = request.form.get("default_category", "").strip().lower() or None
            notes = request.form.get("notes", "").strip() or None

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
                created = sender_identity_service.platform_create_identity(
                    organization_id=target_org.id,
                    platform_admin=admin,
                    channel=channel,
                    kind=kind,
                    value=value,
                    credentials=creds or None,
                    verify_immediately=verify_now,
                    default_category=default_cat,
                    notes=notes,
                )
                db.session.commit()
                status_label = "verified" if created.status == "verified" else "pending"
                flash(
                    f"Created {status_label} {created.channel} sender identity '{created.value}' for {target_org.name}.",
                    "success",
                )
                return redirect(url_for("platform.sender_identities"))
            except sender_identity_service.SenderIdentityError as err:
                db.session.rollback()
                flash(str(err), "danger")

        identities = TenantSenderIdentity.query.order_by(TenantSenderIdentity.created_at.desc()).all()
        orgs = Organization.query.order_by(Organization.name.asc()).all()
    return render_template("platform/sender_identities.html", admin=admin, identities=identities, orgs=orgs)


@platform_bp.route("/sender-identities/<uuid:id>/verify", methods=["POST"])
@platform_admin_required
def sender_identity_verify(id: uuid.UUID) -> Any:
    from app.models.tenant_sender_identity import TenantSenderIdentity
    from app.services import sender_identity_service
    admin = current_platform_admin()
    with tenant_bypass():
        ident = db.get_or_404(TenantSenderIdentity, id)
        notes = request.form.get("notes", "").strip() or None
        sender_identity_service.platform_verify_identity(ident, admin, notes=notes)
        db.session.commit()
    flash(f"Sender identity '{ident.value}' verified.", "success")
    return redirect(url_for("platform.sender_identities"))


@platform_bp.route("/sender-identities/<uuid:id>/revoke", methods=["POST"])
@platform_admin_required
def sender_identity_revoke(id: uuid.UUID) -> Any:
    from app.models.tenant_sender_identity import TenantSenderIdentity
    from app.services import sender_identity_service
    admin = current_platform_admin()
    with tenant_bypass():
        ident = db.get_or_404(TenantSenderIdentity, id)
        reason = request.form.get("reason", "").strip() or None
        sender_identity_service.platform_revoke_identity(ident, admin, reason=reason)
        db.session.commit()
    flash(f"Sender identity '{ident.value}' revoked.", "warning")
    return redirect(url_for("platform.sender_identities"))


@platform_bp.route("/sender-identities/<uuid:id>/edit", methods=["POST"])
@platform_admin_required
def sender_identity_edit(id: uuid.UUID) -> Any:
    from app.models.tenant_sender_identity import TenantSenderIdentity
    from app.services import sender_identity_service
    admin = current_platform_admin()
    with tenant_bypass():
        ident = db.get_or_404(TenantSenderIdentity, id)
        try:
            sender_identity_service.platform_edit_identity(
                ident,
                admin,
                value=request.form.get("value"),
                kind=request.form.get("kind"),
            )
            db.session.commit()
            flash("Sender identity updated.", "success")
        except sender_identity_service.SenderIdentityError as err:
            db.session.rollback()
            flash(str(err), "danger")
    return redirect(url_for("platform.sender_identities"))


@platform_bp.route("/sender-identities/<uuid:id>/reassign", methods=["POST"])
@platform_admin_required
def sender_identity_reassign(id: uuid.UUID) -> Any:
    from app.models.tenant_sender_identity import TenantSenderIdentity
    from app.services import sender_identity_service
    admin = current_platform_admin()
    target_org_str = request.form.get("target_organization_id", "").strip()
    try:
        target_org_id = uuid.UUID(target_org_str)
    except (ValueError, TypeError):
        flash("Invalid target organization.", "danger")
        return redirect(url_for("platform.sender_identities"))

    with tenant_bypass():
        ident = db.get_or_404(TenantSenderIdentity, id)
        target_org = db.get_or_404(Organization, target_org_id)
        sender_identity_service.platform_reassign_identity(ident, admin, target_org.id)
        db.session.commit()
    flash(f"Sender identity reassigned to '{target_org.name}'.", "success")
    return redirect(url_for("platform.sender_identities"))


@platform_bp.route("/templates", methods=["GET", "POST"])
@platform_root_bp.route("/templates", methods=["GET", "POST"])
@platform_admin_required
def platform_templates() -> Any:
    """Platform Admin control plane for default MessageTemplates, tenant requests, and Meta WhatsApp submission."""
    from app.models.message_template import MessageTemplate, MessageTemplateRequest
    from app.models.platform_access_log import PlatformAccessLog
    from app.services import template_service

    admin = current_platform_admin()
    with tenant_bypass():
        template_service.ensure_platform_default_templates()
        if request.method == "POST":
            request_mode = (request.form.get("request_mode") or "").strip().lower()
            custom_event_key = request.form.get("custom_event_key", "").strip()
            existing_event_key = request.form.get("event_key", "").strip()
            if request_mode == "request_new":
                if not custom_event_key:
                    flash("Please enter a New System Event Key (e.g. trek_reminder_24h).", "danger")
                    return redirect(url_for("platform.platform_templates"))
                if custom_event_key.strip().lower() in template_service.EVENT_CATALOG:
                    flash(
                        f"System event '{custom_event_key}' already exists — choose 'Update Existing Message' to edit it.",
                        "warning",
                    )
                    return redirect(url_for("platform.platform_templates"))
                event_key = custom_event_key
                allow_custom = True
            elif request_mode == "update_existing":
                event_key = existing_event_key
                allow_custom = bool(existing_event_key)
            else:
                event_key = custom_event_key or existing_event_key
                allow_custom = bool(custom_event_key)

            raw_target_org = (request.form.get("org_id") or "").strip()
            variant_label = (request.form.get("variant_label") or "").strip() or None
            try:
                if raw_target_org:
                    target_org = db.get_or_404(Organization, uuid.UUID(raw_target_org))
                    req = template_service.propose_template_change_for_tenant(
                        org_id=target_org.id,
                        admin_id=admin.id,
                        event_key=event_key,
                        channel=request.form.get("channel", "").strip(),
                        subject=request.form.get("subject", "").strip() or None,
                        body=request.form.get("body", "").strip(),
                        action_button_label=request.form.get("action_button_label", "").strip() or None,
                        action_button_url_var=request.form.get("action_button_url_var", "").strip() or None,
                        meta_template_name=request.form.get("meta_template_name", "").strip() or None,
                        meta_category=request.form.get("meta_category", "").strip() or None,
                        include_policy_footer=request.form.get("include_policy_footer") in ("on", "true", "1", "yes"),
                        allow_custom=True,
                        variant_label=variant_label,
                    )
                    db.session.add(
                        PlatformAccessLog(
                            platform_admin_id=admin.id,
                            organization_id=target_org.id,
                            action=f"template_proposal:{req.event_key}:{req.variant_label or 'variant'}"[:100],
                        )
                    )
                    db.session.commit()
                    flash(
                        f"Proposed variant {req.variant_label} ({req.event_key}/{req.channel}) for '{target_org.name}'. "
                        "It will NOT go live until the Tenant Admin approves it.",
                        "info",
                    )
                    return redirect(url_for("platform.platform_templates"))

                tpl = template_service.save_template(
                    org_id=None,
                    event_key=event_key,
                    channel=request.form.get("channel", "").strip(),
                    subject=request.form.get("subject", "").strip() or None,
                    body=request.form.get("body", "").strip(),
                    action_button_label=request.form.get("action_button_label", "").strip() or None,
                    action_button_url_var=request.form.get("action_button_url_var", "").strip() or None,
                    meta_template_name=request.form.get("meta_template_name", "").strip() or None,
                    meta_category=request.form.get("meta_category", "").strip() or None,
                    meta_status=request.form.get("meta_status", "").strip() or None,
                    include_policy_footer=request.form.get("include_policy_footer") in ("on", "true", "1", "yes"),
                    allow_custom=allow_custom,
                    variant_label=variant_label,
                )
                db.session.commit()
                flash(
                    f"Saved platform default template {tpl.event_key} ({tpl.channel}, {tpl.variant_label or f'v{tpl.version}'}).",
                    "success",
                )
                return redirect(url_for("platform.platform_templates"))
            except (ValueError, template_service.TemplateSecurityError) as exc:
                db.session.rollback()
                flash(str(exc), "danger")

        orgs = Organization.query.order_by(Organization.name.asc()).all()
        matrix = template_service.list_catalog_matrix(None)
        tenant_branches = template_service.list_tenant_template_branches()
        template_requests = MessageTemplateRequest.query.order_by(MessageTemplateRequest.created_at.desc()).all()
        tenant_wa_templates = (
            MessageTemplate.query.filter(
                MessageTemplate.organization_id.isnot(None),
                MessageTemplate.channel == "whatsapp",
                MessageTemplate.is_active.is_(True),
            )
            .order_by(MessageTemplate.updated_at.desc())
            .all()
        )
    return render_template(
        "platform/templates.html",
        admin=admin,
        orgs=orgs,
        matrix=matrix,
        tenant_branches=tenant_branches,
        template_requests=template_requests,
        tenant_wa_templates=tenant_wa_templates,
        event_catalog=template_service.EVENT_CATALOG,
        allowed_vars=sorted(template_service.ALLOWED_TEMPLATE_VARIABLES),
    )


@platform_bp.route("/templates/requests/<uuid:req_id>/approve", methods=["POST"])
@platform_admin_required
def platform_template_request_approve(req_id: uuid.UUID) -> Any:
    from app.models.message_template import MessageTemplateRequest
    from app.models.platform_access_log import PlatformAccessLog
    from app.services import template_service

    admin = current_platform_admin()
    submit_to_meta = request.form.get("submit_to_meta") in ("on", "true", "1", "yes")
    require_tenant_approval = request.form.get("require_tenant_approval") in ("on", "true", "1", "yes")
    reviewer_notes = request.form.get("reviewer_notes", "").strip() or None
    override_body = request.form.get("override_body")
    override_subject = request.form.get("override_subject")
    override_variant_label = request.form.get("override_variant_label")
    with tenant_bypass():
        req = db.get_or_404(MessageTemplateRequest, req_id)
        try:
            tpl = template_service.approve_template_change_request(
                req,
                admin_id=admin.id,
                submit_to_meta=submit_to_meta,
                reviewer_notes=reviewer_notes,
                require_tenant_approval=require_tenant_approval,
                override_body=override_body,
                override_subject=override_subject,
                override_variant_label=override_variant_label,
            )
            if tpl is None:
                db.session.add(
                    PlatformAccessLog(
                        platform_admin_id=admin.id,
                        organization_id=req.organization_id,
                        action=f"template_request.sent_to_tenant:{req.event_key}:{req.channel}"[:100],
                    )
                )
                db.session.commit()
                flash(
                    f"Updated request ({req.variant_label or 'variant'}) sent to Tenant Admin for final approval.",
                    "info",
                )
            else:
                db.session.add(
                    PlatformAccessLog(
                        platform_admin_id=admin.id,
                        organization_id=req.organization_id,
                        action=f"template_request.approved:{tpl.event_key}:{tpl.channel}"[:100],
                    )
                )
                db.session.commit()
                flash(
                    f"Approved tenant template request ({tpl.variant_label or f'v{tpl.version}'}) for {tpl.event_key} ({tpl.channel}, v{tpl.version})"
                    + (" and submitted to Meta." if submit_to_meta and tpl.channel == "whatsapp" else "."),
                    "success",
                )
        except (ValueError, template_service.TemplateSecurityError) as exc:
            db.session.rollback()
            flash(f"Could not approve/submit template request: {exc}", "danger")
    return redirect(url_for("platform.platform_templates"))


@platform_bp.route("/templates/requests/<uuid:req_id>/reject", methods=["POST"])
@platform_admin_required
def platform_template_request_reject(req_id: uuid.UUID) -> Any:
    from app.models.message_template import MessageTemplateRequest
    from app.models.platform_access_log import PlatformAccessLog
    from app.services import template_service

    admin = current_platform_admin()
    reviewer_notes = request.form.get("reviewer_notes", "").strip() or None
    with tenant_bypass():
        req = db.get_or_404(MessageTemplateRequest, req_id)
        template_service.reject_template_change_request(
            req,
            admin_id=admin.id,
            reviewer_notes=reviewer_notes,
        )
        db.session.add(
            PlatformAccessLog(
                platform_admin_id=admin.id,
                organization_id=req.organization_id,
                action=f"template_request.rejected:{req.event_key}:{req.channel}"[:100],
            )
        )
        db.session.commit()
        flash(f"Rejected template request for {req.event_key} ({req.channel}).", "warning")
    return redirect(url_for("platform.platform_templates"))


@platform_bp.route("/templates/<uuid:tpl_id>/meta-submit", methods=["POST"])
@platform_admin_required
def platform_template_meta_submit(tpl_id: uuid.UUID) -> Any:
    from app.models.message_template import MessageTemplate
    from app.services import template_service

    with tenant_bypass():
        tpl = db.get_or_404(MessageTemplate, tpl_id)
        try:
            template_service.submit_whatsapp_template_to_meta(tpl, tpl.organization_id)
            db.session.commit()
            flash(f"Submitted '{tpl.meta_template_name}' to Meta ({tpl.meta_status}).", "success")
        except ValueError as exc:
            db.session.rollback()
            flash(str(exc), "danger")
    return redirect(url_for("platform.platform_templates"))


@platform_bp.route("/templates/<uuid:tpl_id>/meta-sync", methods=["POST"])
@platform_admin_required
def platform_template_meta_sync(tpl_id: uuid.UUID) -> Any:
    from app.models.message_template import MessageTemplate
    from app.services import template_service

    with tenant_bypass():
        tpl = db.get_or_404(MessageTemplate, tpl_id)
        try:
            template_service.sync_whatsapp_template_status(tpl, tpl.organization_id)
            db.session.commit()
            flash(f"Synced Meta status for '{tpl.meta_template_name}': {tpl.meta_status}.", "info")
        except ValueError as exc:
            db.session.rollback()
            flash(str(exc), "danger")
    return redirect(url_for("platform.platform_templates"))


@platform_bp.route("/policies", methods=["GET", "POST"])
@platform_root_bp.route("/policies", methods=["GET", "POST"])
@platform_admin_required
def platform_policies() -> Any:
    """Platform Admin control plane for Global Default Policies and per-tenant Policy overrides (non-destructive)."""
    from app.models.platform_access_log import PlatformAccessLog
    from app.services import policy_service

    admin = current_platform_admin()
    raw_org = (request.values.get("org_id") or "").strip()
    target_org_id: Optional[uuid.UUID] = None
    if raw_org:
        try:
            target_org_id = uuid.UUID(raw_org)
        except (ValueError, TypeError):
            target_org_id = None

    with tenant_bypass():
        policy_service.ensure_platform_default_policies()
        selected_org = db.session.get(Organization, target_org_id) if target_org_id else None
        if target_org_id and selected_org is None:
            flash("Selected organization not found; showing global defaults.", "warning")
            target_org_id = None

        if request.method == "POST":
            action = (request.form.get("action") or "publish").strip().lower()
            try:
                if action == "restore":
                    ver_raw = (request.form.get("version_id") or "").strip()
                    ver_id = uuid.UUID(ver_raw)
                    pol = policy_service.restore_policy_version(target_org_id, ver_id)
                    msg = f"Restored {pol.policy_type} as new saved version v{pol.version}."
                    audit_tag = f"policy.restore:{pol.policy_type}:v{pol.version}"
                elif action == "revert_default":
                    if target_org_id is None:
                        raise ValueError("Global defaults cannot be reverted to a parent default.")
                    pt = request.form.get("policy_type", "").strip()
                    policy_service.revert_to_platform_default(target_org_id, pt)
                    msg = f"Reverted '{selected_org.name}' {pt} policy to inherit Platform Default (all prior versions preserved)."
                    audit_tag = f"policy.revert_default:{pt}"
                else:
                    pol = policy_service.publish_policy(
                        org_id=target_org_id,
                        policy_type=request.form.get("policy_type", "").strip(),
                        title=request.form.get("title", "").strip(),
                        body=request.form.get("body", "").strip(),
                    )
                    scope_label = selected_org.name if selected_org else "Platform Default"
                    msg = f"Published {scope_label} {pol.policy_type} policy v{pol.version}."
                    audit_tag = f"policy.publish:{pol.policy_type}:v{pol.version}"

                if selected_org is not None:
                    db.session.add(
                        PlatformAccessLog(
                            platform_admin_id=admin.id,
                            organization_id=selected_org.id,
                            action=audit_tag[:100],
                        )
                    )
                db.session.commit()
                flash(msg, "success")
                return redirect(
                    url_for("platform.platform_policies", org_id=str(target_org_id))
                    if target_org_id
                    else url_for("platform.platform_policies")
                )
            except (ValueError, TypeError) as exc:
                db.session.rollback()
                flash(str(exc), "danger")

        orgs = Organization.query.order_by(Organization.name.asc()).all()
        policies = policy_service.list_resolved_policies(target_org_id)
        all_history = policy_service.list_policy_history(target_org_id)
    return render_template(
        "platform/policies.html",
        admin=admin,
        orgs=orgs,
        selected_org=selected_org,
        selected_org_id=str(target_org_id) if target_org_id else "",
        policies=policies,
        all_history=all_history,
    )


@platform_bp.route("/messages", methods=["GET"])
@platform_root_bp.route("/messages", methods=["GET"])
@platform_admin_required
def platform_messages() -> Any:
    """Platform-wide Messages Sent ledger across all tenants."""
    from app.models.message_log import MessageLog
    from app.services import message_log_service

    admin = current_platform_admin()
    active_tab = (request.args.get("category") or "all").strip().lower()
    channel_filter = (request.args.get("channel") or "").strip().lower()
    raw_org_id = (request.args.get("org_id") or "").strip()
    selected_org_id: Optional[uuid.UUID] = None
    if raw_org_id:
        try:
            selected_org_id = uuid.UUID(raw_org_id)
        except (ValueError, TypeError):
            selected_org_id = None

    with tenant_bypass():
        orgs = Organization.query.order_by(Organization.name.asc()).all()
        base_query = MessageLog.query
        if selected_org_id is not None:
            base_query = base_query.filter_by(organization_id=selected_org_id)
        summary = message_log_service.get_daily_summary(
            base_query.order_by(MessageLog.created_at.desc()).limit(500).all()
        )

        query = base_query
        if active_tab != "all":
            query = query.filter_by(category=active_tab)
        if channel_filter in ("email", "sms", "whatsapp"):
            query = query.filter_by(channel=channel_filter)
        logs = query.order_by(MessageLog.created_at.desc()).limit(250).all()

    return render_template(
        "platform/messages_sent.html",
        admin=admin,
        logs=logs,
        summary=summary,
        active_tab=active_tab,
        channel_filter=channel_filter,
        orgs=orgs,
        selected_org_id=str(selected_org_id) if selected_org_id else "",
        subtabs=message_log_service.SUBTAB_FILTERS,
    )


@platform_bp.route("/billing", methods=["GET"])
@platform_root_bp.route("/billing", methods=["GET"])
@platform_admin_required
def platform_billing() -> Any:
    """Cross-tenant billing statements, channel pricing table, quota governance, DB plans/settings, and invoices."""
    from datetime import date
    from decimal import Decimal
    from app.models.billing import ChannelPricing, PlatformBillingTransaction, PlatformTenantInvoice
    from app.services import billing_service, platform_config_service

    admin = current_platform_admin()
    raw_org_id = (request.args.get("org_id") or "").strip()
    selected_org_id: Optional[uuid.UUID] = None
    if raw_org_id:
        try:
            selected_org_id = uuid.UUID(raw_org_id)
        except (ValueError, TypeError):
            selected_org_id = None

    with tenant_bypass():
        from app.services import contract_connect_service

        billing_service.ensure_default_channel_pricing()
        plan_configs = platform_config_service.list_plan_configs()
        platform_settings = platform_config_service.list_platform_settings()
        default_gst_rate_pct = platform_config_service.get_setting_decimal(
            "platform_gst_rate_pct", Decimal("18.00")
        )
        prices = ChannelPricing.query.filter_by(is_active=True).order_by(ChannelPricing.channel.asc()).all()
        orgs = Organization.query.order_by(Organization.name.asc()).all()
        overviews = [billing_service.get_tenant_billing_overview(o.id) for o in orgs]
        commission_rows = [
            {
                "org": o,
                "rates": platform_config_service.get_effective_commission_rates(o.id),
                "active_contract": contract_connect_service.get_active_contract(o.id),
            }
            for o in orgs
        ]
        override_org = next((o for o in orgs if o.id == selected_org_id), orgs[0] if orgs else None)
        tenant_settings = (
            platform_config_service.list_effective_settings_for_org(override_org.id)
            if override_org is not None
            else []
        )
        db.session.commit()

        inv_q = PlatformTenantInvoice.query
        txn_q = PlatformBillingTransaction.query
        if selected_org_id is not None:
            inv_q = inv_q.filter_by(organization_id=selected_org_id)
            txn_q = txn_q.filter_by(organization_id=selected_org_id)
        all_invoices = inv_q.order_by(PlatformTenantInvoice.created_at.desc()).limit(100).all()
        all_transactions = txn_q.order_by(PlatformBillingTransaction.created_at.desc()).limit(100).all()

    return render_template(
        "platform/billing.html",
        admin=admin,
        prices=prices,
        plan_configs=plan_configs,
        platform_settings=platform_settings,
        tenant_settings=tenant_settings,
        override_org=override_org,
        commission_rows=commission_rows,
        default_gst_rate_pct=default_gst_rate_pct,
        overviews=overviews,
        statements=overviews,
        all_invoices=all_invoices,
        all_transactions=all_transactions,
        orgs=orgs,
        selected_org_id=str(selected_org_id) if selected_org_id else "",
        billing_mode_descriptions=billing_service.BILLING_MODE_DESCRIPTIONS,
        today_str=date.today().isoformat(),
    )


@platform_bp.route("/billing/plans/<string:tier_key>/update", methods=["POST"])
@platform_admin_required
def platform_billing_plan_update(tier_key: str) -> Any:
    from decimal import Decimal, InvalidOperation
    from app.models.platform_access_log import PlatformAccessLog
    from app.services import platform_config_service

    admin = current_platform_admin()
    apply_scope = (request.form.get("apply_scope") or "catalog_only").strip().lower()
    with tenant_bypass():
        try:
            rent = Decimal(request.form.get("monthly_rent", "0").strip() or "0")
            quota = int(request.form.get("default_monthly_quota_units", "10000").strip() or "10000")
            plan = platform_config_service.update_plan_config(
                tier_key,
                monthly_rent=rent,
                default_monthly_quota_units=quota,
                description=request.form.get("description"),
            )
            synced_orgs = []
            if apply_scope == "matching_tenants":
                synced_orgs = platform_config_service.apply_subscription_tier_to_tenants(
                    plan.tier_key,
                    matching_only=True,
                    monthly_rent=plan.monthly_rent,
                    monthly_quota_units=plan.default_monthly_quota_units,
                    sync_billing=True,
                )
            elif apply_scope == "all_tenants":
                synced_orgs = platform_config_service.apply_subscription_tier_to_tenants(
                    plan.tier_key,
                    apply_to_all=True,
                    monthly_rent=plan.monthly_rent,
                    monthly_quota_units=plan.default_monthly_quota_units,
                    sync_billing=True,
                )
            for org in synced_orgs:
                db.session.add(
                    PlatformAccessLog(
                        platform_admin_id=admin.id,
                        organization_id=org.id,
                        action=f"plan.sync:{plan.tier_key}:{apply_scope}"[:100],
                    )
                )
            db.session.commit()
            suffix = f" (applied to {len(synced_orgs)} tenant(s))" if synced_orgs else ""
            flash(
                f"Updated plan '{plan.name}': rent ₹{plan.monthly_rent}, default quota {plan.default_monthly_quota_units}{suffix}.",
                "success",
            )
        except (ValueError, InvalidOperation) as exc:
            db.session.rollback()
            flash(str(exc), "danger")
    return redirect(url_for("platform.platform_billing") + "#subscription-plans")


@platform_bp.route("/billing/plans/assign", methods=["POST"])
@platform_admin_required
def platform_billing_plan_assign() -> Any:
    """Assigns or updates a subscription tier for one, a few selected, or all tenants."""
    from decimal import Decimal, InvalidOperation
    from app.models.platform_access_log import PlatformAccessLog
    from app.services import platform_config_service

    admin = current_platform_admin()
    tier_key = (request.form.get("tier_key") or "enterprise").strip().lower()
    target_mode = (request.form.get("target_mode") or "selected").strip().lower()
    sync_billing = request.form.get("sync_billing", "on") in ("on", "true", "1", "yes")
    rent_raw = (request.form.get("monthly_rent") or "").strip()
    quota_raw = (request.form.get("monthly_quota_units") or "").strip()

    with tenant_bypass():
        try:
            rent_val = Decimal(rent_raw) if rent_raw else None
            quota_val = int(quota_raw) if quota_raw else None
            org_ids: list[uuid.UUID] = []
            for raw_id in request.form.getlist("org_ids"):
                clean_id = (raw_id or "").strip()
                if clean_id:
                    org_ids.append(uuid.UUID(clean_id))

            updated = platform_config_service.apply_subscription_tier_to_tenants(
                tier_key,
                org_ids=org_ids,
                apply_to_all=(target_mode == "all"),
                monthly_rent=rent_val,
                monthly_quota_units=quota_val,
                sync_billing=sync_billing,
            )
            for org in updated:
                db.session.add(
                    PlatformAccessLog(
                        platform_admin_id=admin.id,
                        organization_id=org.id,
                        action=f"plan.assign:{tier_key}:{target_mode}"[:100],
                    )
                )
            db.session.commit()
            names = ", ".join(o.name for o in updated[:5])
            extra = f" (+{len(updated) - 5} more)" if len(updated) > 5 else ""
            flash(
                f"Applied '{tier_key.title()}' subscription tier to {len(updated)} tenant(s): {names}{extra}.",
                "success",
            )
        except (ValueError, InvalidOperation) as exc:
            db.session.rollback()
            flash(str(exc), "danger")
    return redirect(url_for("platform.platform_billing") + "#subscription-plans")


@platform_bp.route("/billing/settings", methods=["POST"])
@platform_admin_required
def platform_billing_settings_update() -> Any:
    from decimal import InvalidOperation
    from app.services import platform_config_service

    with tenant_bypass():
        try:
            for item in platform_config_service.list_platform_settings():
                field_name = f"setting_{item.key}"
                if field_name in request.form:
                    platform_config_service.set_platform_setting(
                        item.key,
                        request.form.get(field_name, ""),
                    )
            db.session.commit()
            flash("Saved dynamic platform parameters to database.", "success")
        except (ValueError, InvalidOperation) as exc:
            db.session.rollback()
            flash(f"Invalid platform setting value: {exc}", "danger")
    return redirect(url_for("platform.platform_billing"))


@platform_bp.route("/organizations/<uuid:org_id>/settings", methods=["POST"])
@platform_admin_required
def platform_tenant_settings_update(org_id: uuid.UUID) -> Any:
    """Saves or clears per-tenant overrides for tax, commission, quotas, and upload limits."""
    from decimal import InvalidOperation
    from app.models.platform_access_log import PlatformAccessLog
    from app.services import platform_config_service

    admin = current_platform_admin()
    next_target = (request.form.get("next") or "").strip()
    with tenant_bypass():
        org = db.get_or_404(Organization, org_id)
        try:
            updated_keys = []
            for item in platform_config_service.list_platform_settings():
                field_name = f"tenant_setting_{item.key}"
                if field_name in request.form:
                    val = request.form.get(field_name, "")
                    res = platform_config_service.set_tenant_setting_override(org.id, item.key, val)
                    if res is not None:
                        updated_keys.append(item.key)
            db.session.add(
                PlatformAccessLog(
                    platform_admin_id=admin.id,
                    organization_id=org.id,
                    action=f"tenant_settings.update:{len(updated_keys)}_overrides"[:100],
                )
            )
            db.session.commit()
            flash(f"Saved per-tenant parameter overrides for '{org.name}'.", "success")
        except (ValueError, InvalidOperation) as exc:
            db.session.rollback()
            flash(f"Invalid tenant setting override: {exc}", "danger")

    if next_target == "org_detail":
        return redirect(url_for("platform.organization_detail", id=org_id) + "#tenant-settings")
    return redirect(url_for("platform.platform_billing", org_id=str(org_id)) + "#tenant-parameters")


@platform_bp.route("/organizations/<uuid:org_id>/commission", methods=["POST"])
@platform_admin_required
def platform_tenant_commission_update(org_id: uuid.UUID) -> Any:
    """Quick per-tenant commission override endpoint (Razorpay Route split % & telemetry est. %)."""
    from decimal import InvalidOperation
    from app.models.platform_access_log import PlatformAccessLog
    from app.services import platform_config_service

    admin = current_platform_admin()
    action = (request.form.get("action") or "save").strip().lower()
    next_target = (request.form.get("next") or "").strip()
    with tenant_bypass():
        org = db.get_or_404(Organization, org_id)
        try:
            if action == "reset":
                platform_config_service.set_tenant_setting_override(org.id, "razorpay_commission_percent", "")
                platform_config_service.set_tenant_setting_override(org.id, "monitoring_commission_rate_pct", "")
                audit_action = "tenant_commission.reset_global"
                msg = f"Reset commission rates for '{org.name}' back to Global Defaults."
            else:
                route_val = request.form.get("razorpay_commission_percent", "").strip()
                mon_val = request.form.get("monitoring_commission_rate_pct", "").strip()
                if route_val and not mon_val:
                    mon_val = route_val
                platform_config_service.set_tenant_setting_override(
                    org.id, "razorpay_commission_percent", route_val
                )
                platform_config_service.set_tenant_setting_override(
                    org.id, "monitoring_commission_rate_pct", mon_val
                )
                audit_action = f"tenant_commission.update:{route_val or 'global'}/{mon_val or 'global'}"[:100]
                msg = f"Updated commission settings for '{org.name}'."
            db.session.add(
                PlatformAccessLog(
                    platform_admin_id=admin.id,
                    organization_id=org.id,
                    action=audit_action,
                )
            )
            db.session.commit()
            flash(msg, "success")
        except (ValueError, InvalidOperation) as exc:
            db.session.rollback()
            flash(f"Invalid commission rate: {exc}", "danger")

    if next_target == "org_detail":
        return redirect(url_for("platform.organization_detail", id=org_id) + "#tenant-settings")
    return redirect(url_for("platform.platform_billing", org_id=str(org_id)) + "#tenant-commissions")


@platform_bp.route("/billing/pricing", methods=["POST"])
@platform_admin_required
def platform_billing_pricing() -> Any:
    from decimal import Decimal, InvalidOperation
    from app.services import billing_service

    admin = current_platform_admin()
    channel = request.form.get("channel", "").strip()
    category = request.form.get("category", "").strip() or None
    unit_cost_str = request.form.get("unit_cost", "0").strip()
    try:
        cost = Decimal(unit_cost_str)
        with tenant_bypass():
            billing_service.set_channel_price(
                channel=channel,
                unit_cost=cost,
                category=category,
                admin_id=admin.id,
            )
            db.session.commit()
        flash("Channel pricing updated.", "success")
    except (ValueError, InvalidOperation) as exc:
        db.session.rollback()
        flash(str(exc), "danger")
    return redirect(url_for("platform.platform_billing"))


@platform_bp.route("/billing/<uuid:org_id>/update", methods=["POST"])
@platform_admin_required
def platform_billing_account_update(org_id: uuid.UUID) -> Any:
    from decimal import Decimal, InvalidOperation
    from app.models.platform_access_log import PlatformAccessLog
    from app.services import billing_service

    admin = current_platform_admin()
    next_target = (request.form.get("next") or "").strip()
    with tenant_bypass():
        org = db.get_or_404(Organization, org_id)
        try:
            acct = billing_service.update_tenant_billing_settings(
                org.id,
                billing_mode=request.form.get("billing_mode", "postpaid").strip(),
                credit_balance=Decimal(request.form.get("credit_balance", "0").strip() or "0"),
                monthly_quota_units=int(request.form.get("monthly_quota_units", "10000").strip() or "10000"),
                monthly_rent=Decimal(request.form.get("monthly_rent", "0").strip() or "0"),
                feature_usage_charge=Decimal(request.form.get("feature_usage_charge", "0").strip() or "0"),
                autopay_enabled=request.form.get("autopay_enabled") in ("on", "true", "1", "yes"),
                autopay_reference=request.form.get("autopay_reference", ""),
                payment_due_day=int(request.form.get("payment_due_day", "5").strip() or "5"),
            )
        except (ValueError, InvalidOperation) as exc:
            db.session.rollback()
            flash(f"Invalid billing value: {exc}", "danger")
            if next_target == "org_detail":
                return redirect(url_for("platform.organization_detail", id=org.id))
            return redirect(url_for("platform.platform_billing"))

        db.session.add(
            PlatformAccessLog(
                platform_admin_id=admin.id,
                organization_id=org.id,
                action=f"billing.updated:{acct.billing_mode}:{acct.monthly_rent}:{acct.monthly_quota_units}"[:100],
            )
        )
        db.session.commit()
    flash(f"Updated billing settings for '{org.name}'.", "success")
    if next_target == "org_detail":
        return redirect(url_for("platform.organization_detail", id=org.id))
    return redirect(url_for("platform.platform_billing"))


@platform_bp.route("/billing/<uuid:org_id>/generate-invoice", methods=["POST"])
@platform_admin_required
def platform_billing_generate_invoice(org_id: uuid.UUID) -> Any:
    from datetime import date
    from decimal import Decimal, InvalidOperation
    from app.models.platform_access_log import PlatformAccessLog
    from app.services import billing_service

    admin = current_platform_admin()
    next_target = (request.form.get("next") or "").strip()
    with tenant_bypass():
        org = db.get_or_404(Organization, org_id)
        try:
            rent_raw = request.form.get("monthly_rent", "").strip()
            feat_raw = request.form.get("feature_usage_charge", "").strip()
            gst_raw = request.form.get("gst_rate_pct", "").strip()
            due_raw = request.form.get("due_date", "").strip()
            deduct_autopay = request.form.get("deduct_autopay") in ("on", "true", "1", "yes")
            send_email = request.form.get("send_email", "on") in ("on", "true", "1", "yes")
            notes = request.form.get("notes", "").strip() or None

            inv = billing_service.generate_platform_tenant_invoice(
                org_id=org.id,
                monthly_rent=Decimal(rent_raw) if rent_raw else None,
                feature_usage_charge=Decimal(feat_raw) if feat_raw else None,
                gst_rate_pct=Decimal(gst_raw) if gst_raw else None,
                due_date=date.fromisoformat(due_raw) if due_raw else None,
                deduct_autopay=deduct_autopay,
                send_email=send_email,
                notes=notes,
                admin_id=admin.id,
            )
            db.session.add(
                PlatformAccessLog(
                    platform_admin_id=admin.id,
                    organization_id=org.id,
                    action=f"billing.invoice:{inv.invoice_number}:{inv.status}"[:100],
                )
            )
            db.session.commit()
            email_note = (
                f" Emailed to {inv.emailed_to}." if inv.emailed_to else " (No tenant owner email sent.)"
            )
            flash(
                f"Generated invoice {inv.invoice_number} (₹{inv.total_amount}, status: {inv.status}).{email_note}",
                "success",
            )
        except (ValueError, InvalidOperation) as exc:
            db.session.rollback()
            flash(f"Could not generate invoice: {exc}", "danger")
    if next_target == "org_detail":
        return redirect(url_for("platform.organization_detail", id=org_id))
    return redirect(url_for("platform.platform_billing"))


@platform_bp.route("/billing/invoices/<uuid:invoice_id>/collect", methods=["POST"])
@platform_admin_required
def platform_billing_collect_invoice(invoice_id: uuid.UUID) -> Any:
    from app.models.platform_access_log import PlatformAccessLog
    from app.services import billing_service

    admin = current_platform_admin()
    next_target = (request.form.get("next") or "").strip()
    via_autopay = request.form.get("via_autopay") in ("on", "true", "1", "yes")
    ref_id = request.form.get("reference_id", "").strip() or None
    org_id = None
    with tenant_bypass():
        try:
            inv = billing_service.collect_invoice_payment(
                invoice_id,
                via_autopay=via_autopay,
                reference_id=ref_id,
            )
            org_id = inv.organization_id
            db.session.add(
                PlatformAccessLog(
                    platform_admin_id=admin.id,
                    organization_id=inv.organization_id,
                    action=f"billing.collect:{inv.invoice_number}:{inv.status}"[:100],
                )
            )
            db.session.commit()
            flash(f"Recorded payment for {inv.invoice_number} (status: {inv.status}).", "success")
        except ValueError as exc:
            db.session.rollback()
            flash(str(exc), "danger")
    if next_target == "org_detail" and org_id is not None:
        return redirect(url_for("platform.organization_detail", id=org_id))
    return redirect(url_for("platform.platform_billing"))


@platform_bp.route("/billing/invoices/<uuid:invoice_id>/email", methods=["POST"])
@platform_admin_required
def platform_billing_email_invoice(invoice_id: uuid.UUID) -> Any:
    from app.models.billing import PlatformTenantInvoice
    from app.services import billing_service

    next_target = (request.form.get("next") or "").strip()
    org_id = None
    with tenant_bypass():
        inv = db.get_or_404(PlatformTenantInvoice, invoice_id)
        org_id = inv.organization_id
        sent = billing_service.send_platform_tenant_invoice_email(inv)
        db.session.commit()
        if sent:
            flash(f"Emailed invoice {inv.invoice_number} to {inv.emailed_to}.", "success")
        else:
            flash("Could not send invoice email (missing tenant owner email or mail error).", "warning")
    if next_target == "org_detail" and org_id is not None:
        return redirect(url_for("platform.organization_detail", id=org_id))
    return redirect(url_for("platform.platform_billing"))


@platform_bp.route("/billing/invoices/<uuid:invoice_id>/pdf", methods=["GET"])
@platform_admin_required
def platform_billing_invoice_pdf(invoice_id: uuid.UUID) -> Any:
    import os
    from flask import Response
    from app.models.billing import PlatformTenantInvoice
    from app.services import billing_service

    with tenant_bypass():
        inv = db.get_or_404(PlatformTenantInvoice, invoice_id)
        org = db.get_or_404(Organization, inv.organization_id)
        pdf_bytes = None
        if inv.pdf_path:
            abs_p = inv.pdf_path if os.path.isabs(inv.pdf_path) else os.path.join(os.getcwd(), inv.pdf_path)
            if os.path.exists(abs_p):
                with open(abs_p, "rb") as fh:
                    pdf_bytes = fh.read()
        if pdf_bytes is None:
            pdf_bytes = billing_service.render_platform_invoice_pdf(inv, org)
            db.session.commit()
    return Response(
        pdf_bytes,
        mimetype="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{inv.invoice_number}.pdf"'},
    )


@platform_bp.route("/itinerary-templates", methods=["GET"])
@platform_root_bp.route("/itinerary-templates", methods=["GET"])
@platform_admin_required
def platform_itinerary_templates() -> Any:
    """Platform Admin control plane for itinerary UI/PDF views, marketplace pricing, and custom PDF requests."""
    from app.models.itinerary_template import ITINERARY_VIEW_STYLES, TEMPLATE_CATEGORIES, CustomTemplateRequest
    from app.services import itinerary_template_service

    admin = current_platform_admin()
    preview_style = (request.args.get("preview") or "accordion").strip().lower()
    if preview_style not in ITINERARY_VIEW_STYLES:
        preview_style = "accordion"

    with tenant_bypass():
        marketplace_templates = itinerary_template_service.list_platform_marketplace()
        custom_requests = CustomTemplateRequest.query.order_by(CustomTemplateRequest.created_at.desc()).all()
    return render_template(
        "platform/itinerary_templates.html",
        admin=admin,
        marketplace_templates=marketplace_templates,
        custom_requests=custom_requests,
        platform_views=itinerary_template_service.PLATFORM_ITINERARY_VIEWS,
        categories=TEMPLATE_CATEGORIES,
        view_styles=ITINERARY_VIEW_STYLES,
        preview_style=preview_style,
    )


@platform_bp.route("/itinerary-templates/views/<string:style>/preview", methods=["GET"])
@platform_root_bp.route("/itinerary-templates/views/<string:style>/preview", methods=["GET"])
@platform_admin_required
def platform_itinerary_view_preview(style: str) -> Any:
    """Renders live preview of any built-in itinerary UI or PDF brochure style."""
    from app.models.itinerary_template import ItineraryTemplate
    from app.services import itinerary_template_service

    tpl_obj = None
    raw_tpl_id = (request.args.get("template_id") or "").strip()
    with tenant_bypass():
        if raw_tpl_id:
            try:
                tpl_obj = db.session.get(ItineraryTemplate, uuid.UUID(raw_tpl_id))
            except (ValueError, TypeError):
                tpl_obj = None
        trek_stub, preview_days, org_stub = itinerary_template_service.build_itinerary_view_preview(
            style,
            template=tpl_obj,
        )
    if style.strip().lower() == "pdf_brochure":
        return render_template("trekker/itinerary_pdf.html", trek=trek_stub, itinerary=preview_days, org=org_stub)
    return render_template(
        "shared/itinerary_view_preview.html",
        layout_style=trek_stub.itinerary_layout,
        trek=trek_stub,
        itinerary=preview_days,
        org=org_stub,
    )


@platform_bp.route("/itinerary-templates/create", methods=["POST"])
@platform_admin_required
def platform_itinerary_template_create() -> Any:
    from decimal import Decimal, InvalidOperation
    from app.services import itinerary_template_service

    admin = current_platform_admin()
    with tenant_bypass():
        try:
            price = Decimal(request.form.get("price", "0").strip() or "0")
            is_premium = request.form.get("is_premium") in ("on", "true", "1", "yes")
            is_published = request.form.get("is_published", "on") in ("on", "true", "1", "yes")
            tpl = itinerary_template_service.create_platform_template(
                title=request.form.get("title", "").strip(),
                category=request.form.get("category", "high_altitude").strip(),
                difficulty=request.form.get("difficulty", "moderate").strip(),
                duration_days=int(request.form.get("duration_days", "3").strip() or "3"),
                layout_style=request.form.get("layout_style", "accordion").strip(),
                style_notes=request.form.get("style_notes", "").strip() or None,
                summary=request.form.get("summary", "").strip() or None,
                is_premium=is_premium,
                price=price,
                is_published=is_published,
            )
            current_app.logger.info("PlatformAdmin %s created itinerary template %s (price=%s)", admin.id, tpl.slug, tpl.price)
            db.session.commit()
            flash(f"Added marketplace template '{tpl.title}' ({tpl.layout_style}, ₹{tpl.price}).", "success")
        except (ValueError, InvalidOperation) as exc:
            db.session.rollback()
            flash(str(exc), "danger")
    return redirect(url_for("platform.platform_itinerary_templates"))


@platform_bp.route("/itinerary-templates/<uuid:tpl_id>/update", methods=["POST"])
@platform_admin_required
def platform_itinerary_template_update(tpl_id: uuid.UUID) -> Any:
    from decimal import Decimal, InvalidOperation
    from app.models.itinerary_template import ItineraryTemplate
    from app.services import itinerary_template_service

    admin = current_platform_admin()
    with tenant_bypass():
        tpl = db.get_or_404(ItineraryTemplate, tpl_id)
        try:
            is_premium = request.form.get("is_premium") in ("on", "true", "1", "yes")
            is_published = request.form.get("is_published") in ("on", "true", "1", "yes")
            price = Decimal(request.form.get("price", "0").strip() or "0")
            dur = int(request.form.get("duration_days", str(tpl.duration_days)).strip() or tpl.duration_days)
            itinerary_template_service.update_platform_template(
                tpl,
                title=request.form.get("title", tpl.title).strip(),
                layout_style=request.form.get("layout_style", tpl.layout_style).strip(),
                duration_days=dur,
                is_premium=is_premium,
                price=price,
                is_published=is_published,
                style_notes=request.form.get("style_notes"),
            )
            current_app.logger.info("PlatformAdmin %s updated itinerary template %s (price=%s)", admin.id, tpl.slug, tpl.price)
            db.session.commit()
            flash(f"Updated template '{tpl.title}' (₹{tpl.price}, visible={tpl.is_published}).", "success")
        except (ValueError, InvalidOperation) as exc:
            db.session.rollback()
            flash(str(exc), "danger")
    return redirect(url_for("platform.platform_itinerary_templates"))


@platform_bp.route("/itinerary-templates/<uuid:tpl_id>/delete", methods=["POST"])
@platform_admin_required
def platform_itinerary_template_delete(tpl_id: uuid.UUID) -> Any:
    from app.models.itinerary_template import ItineraryTemplate
    from app.services import itinerary_template_service

    admin = current_platform_admin()
    with tenant_bypass():
        tpl = db.get_or_404(ItineraryTemplate, tpl_id)
        itinerary_template_service.remove_platform_template(tpl)
        current_app.logger.info("PlatformAdmin %s removed itinerary template %s", admin.id, tpl.slug)
        db.session.commit()
        flash(f"Removed template '{tpl.title}' from marketplace and tenant libraries.", "warning")
    return redirect(url_for("platform.platform_itinerary_templates"))


@platform_bp.route("/itinerary-templates/custom/<uuid:req_id>/pdf", methods=["GET"])
@platform_admin_required
def platform_custom_template_pdf(req_id: uuid.UUID) -> Any:
    from flask import Response
    from app.models.itinerary_template import CustomTemplateRequest

    with tenant_bypass():
        req = db.get_or_404(CustomTemplateRequest, req_id)
        if not req.reference_pdf_path:
            abort(404)
        abs_p = (
            req.reference_pdf_path
            if os.path.isabs(req.reference_pdf_path)
            else os.path.join(os.getcwd(), req.reference_pdf_path)
        )
        if not os.path.exists(abs_p):
            abort(404)
        with open(abs_p, "rb") as fh:
            pdf_bytes = fh.read()
    return Response(
        pdf_bytes,
        mimetype="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="custom_sample_{req.id}.pdf"'},
    )


@platform_bp.route("/itinerary-templates/custom/<uuid:req_id>/quote", methods=["POST"])
@platform_admin_required
def platform_custom_template_quote(req_id: uuid.UUID) -> Any:
    from decimal import Decimal, InvalidOperation
    from app.models.itinerary_template import CustomTemplateRequest
    from app.services import itinerary_template_service

    with tenant_bypass():
        req = db.get_or_404(CustomTemplateRequest, req_id)
        try:
            itinerary_template_service.quote_custom_request(req, Decimal(request.form.get("quoted_price", "0")))
            db.session.commit()
            flash(f"Updated custom template quote to ₹{req.quoted_price}.", "success")
        except (ValueError, InvalidOperation) as exc:
            db.session.rollback()
            flash(str(exc), "danger")
    return redirect(url_for("platform.platform_itinerary_templates"))


@platform_bp.route("/itinerary-templates/custom/<uuid:req_id>/reject", methods=["POST"])
@platform_admin_required
def platform_custom_template_reject(req_id: uuid.UUID) -> Any:
    from app.models.itinerary_template import CustomTemplateRequest
    from app.services import itinerary_template_service

    with tenant_bypass():
        req = db.get_or_404(CustomTemplateRequest, req_id)
        itinerary_template_service.reject_custom_request(req)
        db.session.commit()
        flash(f"Marked custom request '{req.title}' as rejected.", "warning")
    return redirect(url_for("platform.platform_itinerary_templates"))


@platform_bp.route("/itinerary-templates/custom/<uuid:req_id>/deliver", methods=["POST"])
@platform_admin_required
def platform_custom_template_deliver(req_id: uuid.UUID) -> Any:
    from app.models.itinerary_template import CustomTemplateRequest
    from app.services import itinerary_template_service

    with tenant_bypass():
        req = db.get_or_404(CustomTemplateRequest, req_id)
        layout_style = request.form.get("layout_style", req.preferred_layout or "magazine").strip()
        style_notes = request.form.get("style_notes", "").strip() or None
        days_payload = [
            {
                "day_number": d,
                "title": f"{req.title} — Day {d}",
                "description": req.brief,
            }
            for d in range(1, max(1, int(req.duration_days or 1)) + 1)
        ]
        itinerary_template_service.deliver_custom_request(
            req,
            days_payload,
            layout_style=layout_style,
            style_notes=style_notes,
        )
        db.session.commit()
    flash(f"Delivered custom template '{req.title}' ({layout_style}) to tenant library.", "success")
    return redirect(url_for("platform.platform_itinerary_templates"))


def _serialize_base_contract_presets(contracts: list) -> list[dict[str, Any]]:
    """Builds JSON-safe presets from existing contracts so any agency's clauses can act as base."""
    presets: list[dict[str, Any]] = []
    for c in contracts:
        org_name = c.organization.name if getattr(c, "organization", None) else "Agency"
        presets.append(
            {
                "id": str(c.id),
                "contract_number": c.contract_number,
                "organization_name": org_name,
                "title": c.title,
                "subscription_tier": c.subscription_tier,
                "billing_mode": c.billing_mode,
                "billing_cycle": c.billing_cycle,
                "monthly_rent": f"{c.monthly_rent:.2f}",
                "feature_addon_fee": f"{c.feature_addon_fee:.2f}",
                "setup_fee": f"{c.setup_fee:.2f}",
                "monthly_quota_units": str(c.monthly_quota_units),
                "platform_commission_pct": f"{c.platform_commission_pct:.2f}",
                "payment_due_day": str(c.payment_due_day),
                "sla_uptime_pct": f"{c.sla_uptime_pct:.2f}",
                "notice_period_days": str(c.notice_period_days),
                "autopay_required": bool(c.autopay_required),
                "auto_renew": bool(c.auto_renew),
                "commercial_terms": c.commercial_terms or "",
            }
        )
    return presets


def _extract_contract_form_kwargs(org: Organization) -> dict[str, Any]:
    """Parses shared Platform <-> Agency contract creation & draft editing form inputs."""
    from datetime import date
    from decimal import Decimal
    from app.services import contract_connect_service

    start_raw = request.form.get("start_date", "").strip()
    end_raw = request.form.get("end_date", "").strip()
    rent_raw = request.form.get("monthly_rent", "").strip()
    addon_raw = request.form.get("feature_addon_fee", "0").strip()
    setup_raw = request.form.get("setup_fee", "0").strip()
    quota_raw = request.form.get("monthly_quota_units", "").strip()
    comm_raw = request.form.get("platform_commission_pct", "2.50").strip()
    sla_raw = request.form.get("sla_uptime_pct", "99.90").strip()
    due_raw = request.form.get("payment_due_day", "5").strip()
    notice_raw = request.form.get("notice_period_days", "30").strip()
    base_raw = request.form.get("base_contract_id", "").strip()

    clauses_text = request.form.get("commercial_terms", "")
    docx_file = request.files.get("clauses_docx")
    if docx_file and getattr(docx_file, "filename", ""):
        clauses_text = contract_connect_service.extract_docx_clauses_text(docx_file)

    return {
        "title": request.form.get("title", ""),
        "subscription_tier": request.form.get("subscription_tier", org.subscription_tier or "enterprise"),
        "billing_mode": request.form.get("billing_mode", "plan"),
        "billing_cycle": request.form.get("billing_cycle", "monthly"),
        "monthly_rent": Decimal(rent_raw) if rent_raw else None,
        "feature_addon_fee": Decimal(addon_raw or "0"),
        "setup_fee": Decimal(setup_raw or "0"),
        "monthly_quota_units": int(quota_raw) if quota_raw else None,
        "platform_commission_pct": Decimal(comm_raw or "2.50"),
        "payment_due_day": int(due_raw or 5),
        "autopay_required": request.form.get("autopay_required") in ("on", "true", "1", "yes"),
        "start_date": date.fromisoformat(start_raw) if start_raw else None,
        "end_date": date.fromisoformat(end_raw) if end_raw else None,
        "auto_renew": request.form.get("auto_renew", "on") in ("on", "true", "1", "yes"),
        "notice_period_days": int(notice_raw or 30),
        "sla_uptime_pct": Decimal(sla_raw or "99.90"),
        "commercial_terms": clauses_text,
        "base_contract_id": uuid.UUID(base_raw) if base_raw else None,
        "agency_legal_name": request.form.get("agency_legal_name", ""),
        "agency_address": request.form.get("agency_address", ""),
        "agency_signatory_title": request.form.get("agency_signatory_title", ""),
        "signing_link_url": request.form.get("signing_link_url", ""),
    }


@platform_bp.route("/organizations/<uuid:id>/contracts", methods=["POST"])
@platform_admin_required
def organization_create_contract(id: uuid.UUID) -> Any:
    """Drafts, sends, or activates a Platform <-> Agency contract and aligns billing settings."""
    from decimal import InvalidOperation
    from app.models.platform_access_log import PlatformAccessLog
    from app.services import contract_connect_service

    admin = current_platform_admin()
    with tenant_bypass():
        org = db.get_or_404(Organization, id)
        try:
            kwargs = _extract_contract_form_kwargs(org)
            contract = contract_connect_service.create_contract(
                org.id,
                **kwargs,
                initial_status=request.form.get("initial_status", "pending_acceptance"),
                admin_id=admin.id,
            )
            docx_file = request.files.get("clauses_docx")
            if docx_file and getattr(docx_file, "filename", ""):
                contract_connect_service.save_uploaded_contract_docx(
                    contract,
                    docx_file,
                    update_clauses=True,
                )
            signed_pdf_file = request.files.get("signed_pdf")
            if signed_pdf_file and getattr(signed_pdf_file, "filename", ""):
                contract_connect_service.save_signed_contract_pdf(
                    contract,
                    signed_pdf_file,
                    uploaded_by=f"Platform Admin ({admin.name})",
                )
            db.session.add(
                PlatformAccessLog(
                    platform_admin_id=admin.id,
                    organization_id=org.id,
                    action=f"contract.create:{contract.contract_number}:{contract.status}"[:100],
                )
            )
            db.session.commit()
            flash(
                f"Contract {contract.contract_number} created ({contract.status.replace('_', ' ')}).",
                "success",
            )
        except (ValueError, InvalidOperation) as exc:
            db.session.rollback()
            flash(f"Could not create contract: {exc}", "danger")
    if (request.form.get("next") or "").strip() == "contracts":
        return redirect(url_for("platform.platform_contracts"))
    return redirect(url_for("platform.organization_detail", id=id) + "#agency-contract")


@platform_bp.route("/organizations/<uuid:id>/contracts/<uuid:contract_id>/action", methods=["POST"])
@platform_admin_required
def organization_contract_action(id: uuid.UUID, contract_id: uuid.UUID) -> Any:
    """Lifecycle transitions on an agency contract (send, activate + sync billing, sync_billing, terminate)."""
    from app.models.agency_platform import AgencyContract
    from app.models.platform_access_log import PlatformAccessLog
    from app.services import contract_connect_service
    from app.services.tenant_features_service import get_subscription_tiers

    admin = current_platform_admin()
    action = (request.form.get("action") or "").strip().lower()
    next_target = (request.form.get("next") or "").strip()
    with tenant_bypass():
        org = db.get_or_404(Organization, id)
        try:
            if action == "send":
                c = contract_connect_service.send_contract_for_acceptance(contract_id, org.id)
                msg = f"Contract {c.contract_number} sent to agency for review & acceptance."
            elif action == "activate":
                c = contract_connect_service.activate_contract(
                    contract_id,
                    org.id,
                    accepted_by_name=f"Platform Admin ({admin.name})",
                    sync_billing=True,
                )
                msg = f"Contract {c.contract_number} activated and synced with agency billing profile."
            elif action == "sync_billing":
                c = AgencyContract.query.filter_by(id=contract_id, organization_id=org.id).first()
                if c is None:
                    raise ValueError("Contract not found for this agency.")
                contract_connect_service.sync_contract_to_billing(c)
                msg = f"Synced billing profile with contract {c.contract_number}."
            elif action == "terminate":
                reason = request.form.get("termination_reason", "").strip()
                c = contract_connect_service.terminate_contract(contract_id, org.id, reason=reason)
                msg = f"Contract {c.contract_number} terminated."
            elif action == "update_signing":
                c = contract_connect_service.update_contract_signing_details(
                    contract_id,
                    org.id,
                    signing_link_url=request.form.get("signing_link_url"),
                    agency_legal_name=request.form.get("agency_legal_name"),
                    agency_address=request.form.get("agency_address"),
                    agency_signatory_title=request.form.get("agency_signatory_title"),
                )
                signed_pdf_file = request.files.get("signed_pdf")
                if signed_pdf_file and getattr(signed_pdf_file, "filename", ""):
                    contract_connect_service.save_signed_contract_pdf(
                        c,
                        signed_pdf_file,
                        uploaded_by=f"Platform Admin ({admin.name})",
                    )
                msg = f"Updated signing details / PDF archive for contract {c.contract_number}."
            elif action == "upload_word":
                c = AgencyContract.query.filter_by(id=contract_id, organization_id=org.id).first()
                if c is None:
                    raise ValueError("Contract not found for this agency.")
                docx_file = request.files.get("clauses_docx")
                contract_connect_service.save_uploaded_contract_docx(
                    c,
                    docx_file,
                    update_clauses=(c.status in ("draft", "pending_acceptance")),
                )
                msg = (
                    f"Uploaded Word contract (.docx) and refreshed clauses for {c.contract_number}."
                    if c.status in ("draft", "pending_acceptance")
                    else f"Archived uploaded Word contract (.docx) on {c.contract_number}."
                )
            else:
                raise ValueError(f"Unsupported contract action: '{action}'.")

            db.session.add(
                PlatformAccessLog(
                    platform_admin_id=admin.id,
                    organization_id=org.id,
                    action=f"contract.{action}:{c.contract_number}"[:100],
                )
            )
            db.session.commit()
            flash(msg, "success")
        except ValueError as exc:
            db.session.rollback()
            flash(str(exc), "danger")
    if next_target == "contracts":
        return redirect(url_for("platform.platform_contracts"))
    return redirect(url_for("platform.organization_detail", id=id) + "#agency-contract")


@platform_bp.route("/contracts/<uuid:contract_id>/pdf", methods=["GET"])
@platform_admin_required
def platform_contract_pdf(contract_id: uuid.UUID) -> Any:
    """Views (inline=1) or downloads the generated or signed PDF for a Platform <-> Agency contract."""
    from flask import Response
    from app.models.agency_platform import AgencyContract
    from app.services import contract_connect_service

    kind = (request.args.get("kind") or "generated").strip().lower()
    inline = (request.args.get("inline") or "").strip().lower() in ("1", "true", "yes")
    with tenant_bypass():
        contract = db.get_or_404(AgencyContract, contract_id)
        org = db.get_or_404(Organization, contract.organization_id)
        try:
            pdf_bytes = contract_connect_service.load_contract_pdf_bytes(
                contract,
                org,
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


@platform_bp.route("/contracts/<uuid:contract_id>/docx", methods=["GET"])
@platform_admin_required
def platform_contract_docx(contract_id: uuid.UUID) -> Any:
    """Downloads either the agency-merged Word (.docx) or original uploaded Word contract."""
    from flask import Response
    from app.models.agency_platform import AgencyContract
    from app.services import contract_connect_service

    kind = (request.args.get("kind") or "generated").strip().lower()
    with tenant_bypass():
        contract = db.get_or_404(AgencyContract, contract_id)
        org = db.get_or_404(Organization, contract.organization_id)
        try:
            docx_bytes = contract_connect_service.load_contract_docx_bytes(
                contract,
                org,
                kind="uploaded" if kind == "uploaded" else "generated",
            )
        except FileNotFoundError:
            abort(404)
    suffix = "_uploaded" if kind == "uploaded" else ""
    return Response(
        docx_bytes,
        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f'attachment; filename="{contract.contract_number}{suffix}.docx"'},
    )


@platform_bp.route("/contracts/master-template/docx", methods=["GET"])
@platform_admin_required
def platform_master_contract_docx() -> Any:
    """Downloads the Master Base Contract Clauses template as an editable Word (.docx) file."""
    from flask import Response
    from app.services import contract_connect_service

    docx_bytes = contract_connect_service.render_master_template_docx()
    return Response(
        docx_bytes,
        mimetype="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": 'attachment; filename="TMA_Master_Base_Clauses.docx"'},
    )


@platform_bp.route("/contracts/extract-docx", methods=["POST"])
@platform_admin_required
def platform_contract_extract_docx() -> Any:
    """Extracts paragraph clauses from an uploaded Word (.docx) contract for live editor loading."""
    from flask import jsonify
    from app.services import contract_connect_service

    docx_file = request.files.get("clauses_docx") or request.files.get("master_clauses_docx")
    try:
        clauses_text = contract_connect_service.extract_docx_clauses_text(docx_file)
        return jsonify({
            "ok": True,
            "clauses_text": clauses_text,
            "filename": getattr(docx_file, "filename", "") or "contract.docx",
        })
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400


@platform_bp.route("/contracts/preview-clauses", methods=["POST"])
@platform_admin_required
def platform_contract_preview_clauses() -> Any:
    """Previews variable-substituted Word clauses before creating or finalizing a contract PDF."""
    from datetime import date
    from decimal import Decimal, InvalidOperation
    from flask import jsonify
    from app.models.agency_platform import AgencyContract
    from app.services import contract_connect_service

    org_raw = (request.form.get("organization_id") or "").strip()
    if not org_raw:
        return jsonify({"ok": False, "error": "Select an agency first to preview tailored fields."}), 400
    try:
        org_uuid = uuid.UUID(org_raw)
    except ValueError:
        return jsonify({"ok": False, "error": "Invalid agency ID."}), 400

    with tenant_bypass():
        org = db.session.get(Organization, org_uuid)
        if org is None:
            return jsonify({"ok": False, "error": "Agency not found."}), 404
        try:
            clauses_src = (request.form.get("commercial_terms") or "").strip()
            base_raw = (request.form.get("base_contract_id") or "").strip()
            if not clauses_src and base_raw:
                base_c = db.session.get(AgencyContract, uuid.UUID(base_raw))
                if base_c is not None:
                    clauses_src = base_c.commercial_terms or ""

            rent_raw = (request.form.get("monthly_rent") or "").strip()
            addon_raw = (request.form.get("feature_addon_fee") or "0").strip()
            setup_raw = (request.form.get("setup_fee") or "0").strip()
            quota_raw = (request.form.get("monthly_quota_units") or "").strip()
            comm_raw = (request.form.get("platform_commission_pct") or "2.50").strip()
            sla_raw = (request.form.get("sla_uptime_pct") or "99.90").strip()
            due_raw = (request.form.get("payment_due_day") or "5").strip()
            notice_raw = (request.form.get("notice_period_days") or "30").strip()
            start_raw = (request.form.get("start_date") or "").strip()
            end_raw = (request.form.get("end_date") or "").strip()

            rendered_text = contract_connect_service.preview_contract_clauses_text(
                clauses_src,
                org,
                title=request.form.get("title") or "Enterprise Platform Partnership Agreement",
                subscription_tier=request.form.get("subscription_tier") or org.subscription_tier,
                billing_mode=request.form.get("billing_mode") or "plan",
                billing_cycle=request.form.get("billing_cycle") or "monthly",
                monthly_rent=Decimal(rent_raw) if rent_raw else None,
                feature_addon_fee=Decimal(addon_raw or "0"),
                setup_fee=Decimal(setup_raw or "0"),
                monthly_quota_units=int(quota_raw) if quota_raw else None,
                platform_commission_pct=Decimal(comm_raw or "2.50"),
                payment_due_day=int(due_raw or 5),
                notice_period_days=int(notice_raw or 30),
                sla_uptime_pct=Decimal(sla_raw or "99.90"),
                start_date=date.fromisoformat(start_raw) if start_raw else None,
                end_date=date.fromisoformat(end_raw) if end_raw else None,
                agency_legal_name=request.form.get("agency_legal_name") or "",
                agency_address=request.form.get("agency_address") or "",
                agency_signatory_title=request.form.get("agency_signatory_title") or "",
                signing_link_url=request.form.get("signing_link_url") or "",
            )
            return jsonify({"ok": True, "rendered_text": rendered_text})
        except (ValueError, InvalidOperation) as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400


@platform_bp.route("/contracts/<uuid:contract_id>/edit", methods=["GET", "POST"])
@platform_admin_required
def platform_contract_edit(contract_id: uuid.UUID) -> Any:
    """Word-style contract clause & detail editor before finalizing to PDF and sending for sign-off."""
    from datetime import date
    from decimal import InvalidOperation
    from app.models.agency_platform import AgencyContract
    from app.models.platform_access_log import PlatformAccessLog
    from app.services import contract_connect_service
    from app.services.tenant_features_service import get_subscription_tiers

    admin = current_platform_admin()
    with tenant_bypass():
        contract = db.get_or_404(AgencyContract, contract_id)
        org = db.get_or_404(Organization, contract.organization_id)
        all_platform_contracts = contract_connect_service.list_platform_contracts()
        base_contract_presets = _serialize_base_contract_presets(all_platform_contracts)

        if request.method == "POST":
            workflow_action = (request.form.get("workflow_action") or "save_draft").strip().lower()
            try:
                kwargs = _extract_contract_form_kwargs(org)
                base_id = kwargs.pop("base_contract_id", None)
                if not (kwargs.get("commercial_terms") or "").strip() and base_id is not None:
                    base_c = db.session.get(AgencyContract, base_id)
                    if base_c is None:
                        raise ValueError("Selected base contract was not found.")
                    kwargs["commercial_terms"] = base_c.commercial_terms or ""

                docx_file = request.files.get("clauses_docx")
                if workflow_action == "save_as_master":
                    master_src = (kwargs.get("commercial_terms") or "").strip()
                    if not master_src:
                        raise ValueError("Clauses text cannot be empty when saving as Master Base template.")
                    contract_connect_service.save_master_contract_clauses_template(master_src)
                    db.session.add(
                        PlatformAccessLog(
                            platform_admin_id=admin.id,
                            organization_id=org.id,
                            action=f"contract.save_master_clauses:{contract.contract_number}"[:100],
                        )
                    )
                    db.session.commit()
                    flash("Saved clauses as the platform's Master Base Clauses template.", "success")
                    return redirect(url_for("platform.platform_contract_edit", contract_id=contract.id))

                if workflow_action == "clone_draft":
                    cloned = contract_connect_service.create_contract(
                        org.id,
                        **kwargs,
                        initial_status="draft",
                        admin_id=admin.id,
                    )
                    if docx_file and getattr(docx_file, "filename", ""):
                        contract_connect_service.save_uploaded_contract_docx(
                            cloned,
                            docx_file,
                            update_clauses=True,
                        )
                    db.session.add(
                        PlatformAccessLog(
                            platform_admin_id=admin.id,
                            organization_id=org.id,
                            action=f"contract.clone_draft:{cloned.contract_number}"[:100],
                        )
                    )
                    db.session.commit()
                    flash(f"Created new editable Word draft {cloned.contract_number} from clauses.", "success")
                    return redirect(url_for("platform.platform_contract_edit", contract_id=cloned.id))

                updated = contract_connect_service.update_draft_contract(
                    contract.id,
                    org.id,
                    **kwargs,
                )
                if docx_file and getattr(docx_file, "filename", ""):
                    contract_connect_service.save_uploaded_contract_docx(
                        updated,
                        docx_file,
                        update_clauses=True,
                    )
                signed_pdf_file = request.files.get("signed_pdf")
                if signed_pdf_file and getattr(signed_pdf_file, "filename", ""):
                    contract_connect_service.save_signed_contract_pdf(
                        updated,
                        signed_pdf_file,
                        uploaded_by=f"Platform Admin ({admin.name})",
                    )

                if workflow_action == "convert_and_send":
                    if updated.status == "draft":
                        updated = contract_connect_service.send_contract_for_acceptance(updated.id, org.id)
                    contract_connect_service.render_contract_pdf(updated, org)
                    msg = f"Converted {updated.contract_number} to PDF and sent to '{org.name}' for sign-off."
                elif workflow_action == "convert_and_activate":
                    updated = contract_connect_service.activate_contract(
                        updated.id,
                        org.id,
                        accepted_by_name=f"Platform Admin ({admin.name})",
                        sync_billing=True,
                    )
                    contract_connect_service.render_contract_pdf(updated, org)
                    msg = f"Finalized PDF and activated contract {updated.contract_number}."
                else:
                    msg = f"Saved Word draft changes for {updated.contract_number}."

                db.session.add(
                    PlatformAccessLog(
                        platform_admin_id=admin.id,
                        organization_id=org.id,
                        action=f"contract.edit.{workflow_action}:{updated.contract_number}"[:100],
                    )
                )
                db.session.commit()
                flash(msg, "success")
                if workflow_action in ("convert_and_send", "convert_and_activate"):
                    return redirect(url_for("platform.platform_contracts"))
                return redirect(url_for("platform.platform_contract_edit", contract_id=updated.id))
            except (ValueError, InvalidOperation) as exc:
                db.session.rollback()
                flash(f"Could not save contract draft: {exc}", "danger")

        rendered_preview = contract_connect_service.render_contract_clauses(contract, org)
        subscription_tiers = get_subscription_tiers()

    return render_template(
        "platform/contract_editor.html",
        admin=admin,
        contract=contract,
        org=org,
        rendered_preview=rendered_preview,
        base_contracts=all_platform_contracts,
        base_contract_presets=base_contract_presets,
        subscription_tiers=subscription_tiers,
        contract_template_vars=contract_connect_service.CONTRACT_TEMPLATE_VARIABLES,
        today_str=date.today().isoformat(),
    )


def _redirect_connect_target(
    next_target: str,
    org_id: uuid.UUID,
    thread_id: Optional[uuid.UUID] = None,
) -> Any:
    """Routes Platform Connect POST actions back to Contracts, standalone Chat, or embedded Side Drawer."""
    if next_target == "connect_embed":
        return redirect(
            url_for(
                "platform.platform_connect",
                embed="1",
                org_id=str(org_id),
                thread_id=str(thread_id) if thread_id else None,
            )
        )
    if next_target == "connect":
        return redirect(
            url_for(
                "platform.platform_connect",
                org_id=str(org_id),
                thread_id=str(thread_id) if thread_id else None,
            )
        )
    if next_target == "contracts":
        return redirect(url_for("platform.platform_contracts") + "#connect-inbox")
    return redirect(url_for("platform.organization_detail", id=org_id) + "#agency-connect")


@platform_bp.route("/organizations/<uuid:id>/connect/threads", methods=["POST"])
@platform_admin_required
def organization_connect_create_thread(id: uuid.UUID) -> Any:
    """Starts a new issue discussion or partnership conversation with the agency."""
    from app.models.platform_access_log import PlatformAccessLog
    from app.services import contract_connect_service

    admin = current_platform_admin()
    next_target = (request.form.get("next") or "").strip()
    created_thread_id: Optional[uuid.UUID] = None
    with tenant_bypass():
        org = db.get_or_404(Organization, id)
        try:
            c_raw = request.form.get("contract_id", "").strip()
            inv_raw = request.form.get("invoice_id", "").strip()
            contract_id = uuid.UUID(c_raw) if c_raw else None
            invoice_id = uuid.UUID(inv_raw) if inv_raw else None

            thread = contract_connect_service.create_thread(
                org.id,
                subject=request.form.get("subject", ""),
                category=request.form.get("category", "general"),
                priority=request.form.get("priority", "normal"),
                initial_message=request.form.get("message", ""),
                opened_by_role="platform_admin",
                opened_by_name=admin.name or "Platform Operator",
                opened_by_email=admin.email,
                contract_id=contract_id,
                invoice_id=invoice_id,
                sender_platform_admin_id=admin.id,
            )
            created_thread_id = thread.id
            db.session.add(
                PlatformAccessLog(
                    platform_admin_id=admin.id,
                    organization_id=org.id,
                    action=f"connect.thread.create:{thread.thread_number}"[:100],
                )
            )
            db.session.commit()
            flash(f"Discussion {thread.thread_number} started with '{org.name}'.", "success")
        except ValueError as exc:
            db.session.rollback()
            flash(f"Could not start discussion: {exc}", "danger")
    return _redirect_connect_target(next_target, id, created_thread_id)


@platform_bp.route("/organizations/<uuid:id>/connect/threads/<uuid:thread_id>/reply", methods=["POST"])
@platform_admin_required
def organization_connect_reply(id: uuid.UUID, thread_id: uuid.UUID) -> Any:
    """Posts a Platform Operator reply (or internal note) onto an agency discussion thread."""
    from app.models.platform_access_log import PlatformAccessLog
    from app.services import contract_connect_service

    admin = current_platform_admin()
    next_target = (request.form.get("next") or "").strip()
    with tenant_bypass():
        org = db.get_or_404(Organization, id)
        try:
            is_internal = request.form.get("is_internal_note") in ("on", "true", "1", "yes")
            contract_connect_service.post_message(
                thread_id,
                org.id,
                sender_role="platform_admin",
                sender_name=admin.name or "Platform Operator",
                sender_email=admin.email,
                body=request.form.get("body", ""),
                sender_platform_admin_id=admin.id,
                is_internal_note=is_internal,
            )
            db.session.add(
                PlatformAccessLog(
                    platform_admin_id=admin.id,
                    organization_id=org.id,
                    action=f"connect.reply:{'internal' if is_internal else 'public'}"[:100],
                )
            )
            db.session.commit()
            flash("Internal operator note added." if is_internal else "Reply sent to agency.", "success")
        except ValueError as exc:
            db.session.rollback()
            flash(str(exc), "danger")
    return _redirect_connect_target(next_target, id, thread_id)


@platform_bp.route("/organizations/<uuid:id>/connect/threads/<uuid:thread_id>/status", methods=["POST"])
@platform_admin_required
def organization_connect_status(id: uuid.UUID, thread_id: uuid.UUID) -> Any:
    """Updates issue discussion status from Platform Admin console."""
    from app.models.platform_access_log import PlatformAccessLog
    from app.services import contract_connect_service

    admin = current_platform_admin()
    next_target = (request.form.get("next") or "").strip()
    with tenant_bypass():
        org = db.get_or_404(Organization, id)
        try:
            new_status = request.form.get("status", "resolved")
            thread = contract_connect_service.update_thread_status(thread_id, org.id, new_status)
            db.session.add(
                PlatformAccessLog(
                    platform_admin_id=admin.id,
                    organization_id=org.id,
                    action=f"connect.status:{thread.thread_number}:{thread.status}"[:100],
                )
            )
            db.session.commit()
            flash(f"Thread {thread.thread_number} marked as '{thread.status.replace('_', ' ')}'.", "success")
        except ValueError as exc:
            db.session.rollback()
            flash(str(exc), "danger")
    return _redirect_connect_target(next_target, id, thread_id)


@platform_bp.route("/contracts", methods=["GET", "POST"])
@platform_root_bp.route("/contracts", methods=["GET", "POST"])
@platform_admin_required
def platform_contracts() -> Any:
    """Dedicated Platform Admin hub for managing all Agency <-> Platform contracts and issue discussions."""
    from datetime import date
    from decimal import Decimal, InvalidOperation
    from app.models.platform_access_log import PlatformAccessLog
    from app.services import contract_connect_service

    admin = current_platform_admin()
    raw_org = (request.args.get("org_id") or "").strip()
    status_filter = (request.args.get("status") or "").strip().lower()
    selected_org_id: Optional[uuid.UUID] = None
    if raw_org:
        try:
            selected_org_id = uuid.UUID(raw_org)
        except (ValueError, TypeError):
            selected_org_id = None

    with tenant_bypass():
        if request.method == "POST":
            form_kind = (request.form.get("form_kind") or "contract").strip()
            if form_kind == "master_template":
                try:
                    master_action = (request.form.get("master_action") or "save").strip().lower()
                    master_docx = request.files.get("master_clauses_docx")
                    if master_action == "reset":
                        contract_connect_service.reset_master_contract_clauses_template()
                        flash("Restored Master Base Clauses template to built-in standard terms.", "success")
                    elif master_docx and getattr(master_docx, "filename", ""):
                        extracted = contract_connect_service.extract_docx_clauses_text(master_docx)
                        contract_connect_service.save_master_contract_clauses_template(extracted)
                        flash(
                            f"Imported Word contract '{master_docx.filename}' into Master Base Clauses template.",
                            "success",
                        )
                    else:
                        contract_connect_service.save_master_contract_clauses_template(
                            request.form.get("master_clauses_template", "")
                        )
                        flash("Saved Base Contract Clauses template with field variables.", "success")
                    db.session.commit()
                except Exception as exc:
                    db.session.rollback()
                    flash(f"Could not save master contract template: {exc}", "danger")
                return redirect(url_for("platform.platform_contracts") + "#master-base-clauses")

            target_org_raw = (request.form.get("organization_id") or "").strip()
            try:
                target_org_id = uuid.UUID(target_org_raw)
            except (ValueError, TypeError):
                flash("Please select a valid target organization.", "danger")
                return redirect(url_for("platform.platform_contracts"))
            org = db.get_or_404(Organization, target_org_id)

            if form_kind == "thread":
                try:
                    c_raw = request.form.get("contract_id", "").strip()
                    thread = contract_connect_service.create_thread(
                        org.id,
                        subject=request.form.get("subject", ""),
                        category=request.form.get("category", "general"),
                        priority=request.form.get("priority", "normal"),
                        initial_message=request.form.get("message", ""),
                        opened_by_role="platform_admin",
                        opened_by_name=admin.name or "Platform Operator",
                        opened_by_email=admin.email,
                        contract_id=uuid.UUID(c_raw) if c_raw else None,
                        sender_platform_admin_id=admin.id,
                    )
                    db.session.add(
                        PlatformAccessLog(
                            platform_admin_id=admin.id,
                            organization_id=org.id,
                            action=f"connect.thread.create:{thread.thread_number}"[:100],
                        )
                    )
                    db.session.commit()
                    flash(f"Discussion {thread.thread_number} started with '{org.name}'.", "success")
                except (ValueError, InvalidOperation) as exc:
                    db.session.rollback()
                    flash(f"Could not start discussion: {exc}", "danger")
                return redirect(url_for("platform.platform_contracts") + "#connect-inbox")

            try:
                kwargs = _extract_contract_form_kwargs(org)
                contract = contract_connect_service.create_contract(
                    org.id,
                    **kwargs,
                    initial_status=request.form.get("initial_status", "pending_acceptance"),
                    admin_id=admin.id,
                )
                docx_file = request.files.get("clauses_docx")
                if docx_file and getattr(docx_file, "filename", ""):
                    contract_connect_service.save_uploaded_contract_docx(
                        contract,
                        docx_file,
                        update_clauses=True,
                    )
                if request.form.get("save_as_master_base") in ("on", "true", "1", "yes"):
                    contract_connect_service.save_master_contract_clauses_template(
                        contract.commercial_terms or ""
                    )
                signed_pdf_file = request.files.get("signed_pdf")
                if signed_pdf_file and getattr(signed_pdf_file, "filename", ""):
                    contract_connect_service.save_signed_contract_pdf(
                        contract,
                        signed_pdf_file,
                        uploaded_by=f"Platform Admin ({admin.name})",
                    )
                db.session.add(
                    PlatformAccessLog(
                        platform_admin_id=admin.id,
                        organization_id=org.id,
                        action=f"contract.create:{contract.contract_number}:{contract.status}"[:100],
                    )
                )
                db.session.commit()
                flash(
                    f"Contract {contract.contract_number} created for '{org.name}' ({contract.status.replace('_', ' ')}).",
                    "success",
                )
            except (ValueError, InvalidOperation) as exc:
                db.session.rollback()
                flash(f"Could not create contract: {exc}", "danger")
            return redirect(url_for("platform.platform_contracts"))

        orgs = Organization.query.order_by(Organization.name.asc()).all()
        contracts = contract_connect_service.list_platform_contracts(
            org_id=selected_org_id,
            status=status_filter or None,
        )
        threads = contract_connect_service.list_platform_threads(org_id=selected_org_id)
        all_contracts = contract_connect_service.list_platform_contracts()
        all_threads = contract_connect_service.list_platform_threads()
        base_contract_presets = _serialize_base_contract_presets(all_contracts)

    active_count = sum(1 for c in all_contracts if c.status == "active")
    pending_count = sum(1 for c in all_contracts if c.status == "pending_acceptance")
    open_threads_count = sum(
        1 for t in all_threads if t.status in ("open", "awaiting_agency", "awaiting_platform")
    )
    rendered_clauses_map = {
        str(c.id): contract_connect_service.render_contract_clauses(c, c.organization)
        for c in contracts
        if c.organization is not None
    }
    return render_template(
        "platform/contracts.html",
        admin=admin,
        orgs=orgs,
        contracts=contracts,
        threads=threads,
        selected_org_id=str(selected_org_id) if selected_org_id else "",
        selected_thread_id=(request.args.get("thread_id") or "").strip(),
        connect_next="contracts",
        connect_post_url=url_for("platform.platform_contracts"),
        is_embed_chat=False,
        status_filter=status_filter,
        total_contracts_count=len(all_contracts),
        active_contracts_count=active_count,
        pending_contracts_count=pending_count,
        open_threads_count=open_threads_count,
        billing_cycle_labels=contract_connect_service.BILLING_CYCLE_LABELS,
        thread_category_labels=contract_connect_service.THREAD_CATEGORY_LABELS,
        thread_sla_meta=contract_connect_service.THREAD_CATEGORY_SLA_META,
        thread_status_labels=contract_connect_service.THREAD_STATUS_LABELS,
        rendered_clauses_map=rendered_clauses_map,
        base_contracts=all_contracts,
        base_contract_presets=base_contract_presets,
        master_clauses_template=contract_connect_service.get_master_contract_clauses_template(),
        contract_template_vars=contract_connect_service.CONTRACT_TEMPLATE_VARIABLES,
        today_str=date.today().isoformat(),
    )


@platform_bp.route("/connect", methods=["GET", "POST"])
@platform_root_bp.route("/connect", methods=["GET", "POST"])
@platform_admin_required
def platform_connect() -> Any:
    """Dedicated Agency Connect & Issue Resolution Chat page (also rendered in global Side Drawer via ?embed=1)."""
    from app.models.platform_access_log import PlatformAccessLog
    from app.services import contract_connect_service

    admin = current_platform_admin()
    is_embed = (request.args.get("embed") or request.form.get("embed") or "").strip() in ("1", "true", "yes")
    next_target = (request.form.get("next") or ("connect_embed" if is_embed else "connect")).strip()

    raw_org = (request.args.get("org_id") or "").strip()
    selected_org_id: Optional[uuid.UUID] = None
    if raw_org:
        try:
            selected_org_id = uuid.UUID(raw_org)
        except (ValueError, TypeError):
            selected_org_id = None
    selected_thread_id = (request.args.get("thread_id") or "").strip()

    with tenant_bypass():
        if request.method == "POST":
            target_raw = (request.form.get("organization_id") or "").strip()
            if not target_raw:
                flash("Please choose a target organization.", "danger")
                return redirect(url_for("platform.platform_connect", embed="1" if is_embed else None))
            org = db.get_or_404(Organization, uuid.UUID(target_raw))
            created_thread_id: Optional[uuid.UUID] = None
            try:
                c_raw = request.form.get("contract_id", "").strip()
                thread = contract_connect_service.create_thread(
                    org.id,
                    subject=request.form.get("subject", ""),
                    category=request.form.get("category", "general"),
                    priority=request.form.get("priority", "normal"),
                    initial_message=request.form.get("message", ""),
                    opened_by_role="platform_admin",
                    opened_by_name=admin.name or "Platform Operator",
                    opened_by_email=admin.email,
                    contract_id=uuid.UUID(c_raw) if c_raw else None,
                    sender_platform_admin_id=admin.id,
                )
                created_thread_id = thread.id
                db.session.add(
                    PlatformAccessLog(
                        platform_admin_id=admin.id,
                        organization_id=org.id,
                        action=f"connect.thread.create:{thread.thread_number}"[:100],
                    )
                )
                db.session.commit()
                flash(f"Discussion {thread.thread_number} started with '{org.name}'.", "success")
            except ValueError as exc:
                db.session.rollback()
                flash(f"Could not start discussion: {exc}", "danger")
            return _redirect_connect_target(next_target, org.id, created_thread_id)

        orgs = Organization.query.order_by(Organization.name.asc()).all()
        contracts = contract_connect_service.list_platform_contracts(org_id=selected_org_id)
        all_threads = contract_connect_service.list_platform_threads()
        threads = all_threads

    open_threads_count = sum(
        1 for t in all_threads if t.status in ("open", "awaiting_agency", "awaiting_platform")
    )
    return render_template(
        "platform/connect_hub.html",
        admin=admin,
        orgs=orgs,
        contracts=contracts,
        threads=threads,
        selected_org_id=str(selected_org_id) if selected_org_id else "",
        selected_thread_id=selected_thread_id,
        open_threads_count=open_threads_count,
        thread_category_labels=contract_connect_service.THREAD_CATEGORY_LABELS,
        thread_sla_meta=contract_connect_service.THREAD_CATEGORY_SLA_META,
        thread_status_labels=contract_connect_service.THREAD_STATUS_LABELS,
        connect_next="connect_embed" if is_embed else "connect",
        connect_post_url=url_for("platform.platform_connect", embed="1" if is_embed else None),
        is_embed_chat=is_embed,
    )

