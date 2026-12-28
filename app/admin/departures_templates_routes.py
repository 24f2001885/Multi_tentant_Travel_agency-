"""
Tenant Admin & Staff routes for Repeatable Trek Departures and
Curated / Paid / Custom Itinerary Templates (Milestone P20).
"""

import json
from datetime import datetime, time, timezone
from decimal import Decimal, InvalidOperation
import uuid

from flask import abort, current_app, flash, g, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.admin import admin_bp
from app.auth.decorators import requires_capability, role_required
from app.extensions import db
from app.models.audit_log import AuditLog
from app.models.itinerary_template import ItineraryTemplate, TemplatePurchase
from app.models.trek import Trek
from app.models.trek_departure import TrekDeparture
from app.services import departure_service, id_codec, itinerary_template_service


def _resolve_trek_or_404(raw_id: str) -> Trek:
    tid = id_codec.decode(raw_id)
    if tid is None:
        try:
            tid = int(raw_id)
        except (ValueError, TypeError):
            abort(404)
    return Trek.query.filter_by(id=tid, organization_id=g.organization.id).first_or_404()


@admin_bp.route("/treks/<trek_ref>/departures", methods=["GET", "POST"])
@login_required
@role_required("admin", "staff")
@requires_capability("treks.manage_assigned")
def trek_departures(trek_ref: str):
    trek = _resolve_trek_or_404(trek_ref)
    if request.method == "POST":
        batch_label = request.form.get("batch_label", "").strip()
        start_str = request.form.get("start_date", "").strip()
        end_str = request.form.get("end_date", "").strip()
        slots_str = request.form.get("total_slots", "10").strip()
        price_str = request.form.get("price_override", "").strip()
        status = request.form.get("status", "open").strip()
        try:
            start_dt = datetime.fromisoformat(start_str)
            if start_dt.tzinfo is None:
                start_dt = start_dt.replace(tzinfo=timezone.utc)
            end_dt = datetime.fromisoformat(end_str)
            if end_dt.tzinfo is None:
                end_dt = end_dt.replace(tzinfo=timezone.utc)
            price_override = Decimal(price_str) if price_str else None
            dep = departure_service.create_departure(
                trek=trek,
                batch_label=batch_label,
                start_date=start_dt,
                end_date=end_dt,
                total_slots=int(slots_str or 10),
                price_override=price_override,
                status=status,
            )
            db.session.commit()
            flash(f"Added departure '{dep.batch_label or dep.start_date.strftime('%Y-%m-%d')}'.", "success")
            return redirect(url_for("admin.trek_departures", trek_ref=trek_ref))
        except (ValueError, InvalidOperation) as exc:
            db.session.rollback()
            flash(str(exc), "danger")

    departures = departure_service.list_departures_for_trek(trek.id, g.organization.id)
    reviews_summary = departure_service.get_trek_review_rollup(trek.id, g.organization.id)
    attendance_summaries = {
        str(d.id): departure_service.get_departure_attendance_summary(d.id, g.organization.id)
        for d in departures
    }
    window_states = {
        str(d.id): departure_service.evaluate_attendance_window(d, actor=current_user)
        for d in departures
    }
    layout = "shared/sidebar_admin.html" if current_user.role == "admin" else "shared/sidebar_staff.html"
    return render_template(
        "admin/trek_departures.html",
        trek=trek,
        trek_ref=trek_ref,
        departures=departures,
        reviews_summary=reviews_summary,
        attendance_summaries=attendance_summaries,
        window_states=window_states,
        layout=layout,
    )


@admin_bp.route("/treks/<trek_ref>/departures/<uuid:departure_id>/attendance-window", methods=["POST"])
@login_required
@role_required("admin")
def configure_departure_attendance_window(trek_ref: str, departure_id: uuid.UUID):
    """Agency Admin grants/revokes departure-day attendance marking permission & hours for staff."""
    trek = _resolve_trek_or_404(trek_ref)
    dep = TrekDeparture.query.filter_by(
        id=departure_id, trek_id=trek.id, organization_id=g.organization.id
    ).first_or_404()

    enabled = request.form.get("enabled", "") in ("1", "on", "true", "yes")
    start_raw = (request.form.get("window_start_time") or "05:00").strip()
    end_raw = (request.form.get("window_end_time") or "20:00").strip()
    try:
        sh, sm = [int(x) for x in start_raw.split(":", 1)]
        eh, em = [int(x) for x in end_raw.split(":", 1)]
        departure_service.configure_attendance_window(
            dep,
            admin_user=current_user,
            enabled=enabled,
            window_start_time=time(sh, sm),
            window_end_time=time(eh, em),
        )
        db.session.add(
            AuditLog(
                organization_id=g.organization.id,
                user_id=current_user.id,
                action="departure.attendance_window",
                target_type="trek_departure",
                target_id=0,
                details=json.dumps({
                    "departure_id": str(dep.id),
                    "trek_id": trek.id,
                    "enabled": bool(dep.attendance_window_enabled),
                    "start": dep.attendance_window_start.isoformat() if dep.attendance_window_start else None,
                    "end": dep.attendance_window_end.isoformat() if dep.attendance_window_end else None,
                }),
            )
        )
        db.session.commit()
        state_lbl = "opened on departure day" if enabled else "locked"
        flash(f"Attendance window {state_lbl} for {dep.batch_label or dep.start_date.strftime('%Y-%m-%d')}.", "success")
    except (ValueError, departure_service.AttendanceWindowError) as exc:
        db.session.rollback()
        flash(str(exc), "danger")
    return redirect(url_for("admin.trek_departures", trek_ref=trek_ref))


@admin_bp.route("/treks/<trek_ref>/departures/<uuid:departure_id>/attendance", methods=["GET", "POST"])
@login_required
@role_required("admin")
def admin_departure_attendance(trek_ref: str, departure_id: uuid.UUID):
    """Agency Admin view and attendance marking sheet for a specific departure batch."""
    trek = _resolve_trek_or_404(trek_ref)
    dep = TrekDeparture.query.filter_by(
        id=departure_id, trek_id=trek.id, organization_id=g.organization.id
    ).first_or_404()

    window_info = departure_service.evaluate_attendance_window(dep, actor=current_user)
    if request.method == "POST":
        booking_id = request.form.get("booking_id", type=int)
        att_status = request.form.get("attendance_status", "").strip()
        note = request.form.get("note", "").strip()
        try:
            b = departure_service.mark_departure_attendance(
                dep,
                booking_id=booking_id,
                attendance_status=att_status,
                actor=current_user,
                note=note,
            )
            db.session.add(
                AuditLog(
                    organization_id=g.organization.id,
                    user_id=current_user.id,
                    action="departure.attendance.mark",
                    target_type="booking",
                    target_id=int(b.id),
                    details=json.dumps({"departure_id": str(dep.id), "attendance_status": b.attendance_status}),
                )
            )
            db.session.commit()
            flash(f"Marked {b.user.name} as {b.attendance_status.upper()}.", "success")
            return redirect(url_for("admin.admin_departure_attendance", trek_ref=trek_ref, departure_id=dep.id))
        except (ValueError, departure_service.AttendanceWindowError) as exc:
            db.session.rollback()
            flash(str(exc), "danger")
            bookings = departure_service.list_departure_bookings(dep.id, g.organization.id)
            summary = departure_service.get_departure_attendance_summary(dep.id, g.organization.id)
            return (
                render_template(
                    "staff/departure_attendance.html",
                    trek=trek,
                    departure=dep,
                    bookings=bookings,
                    window_info=window_info,
                    summary=summary,
                    post_url=url_for("admin.admin_departure_attendance", trek_ref=trek_ref, departure_id=dep.id),
                    back_url=url_for("admin.trek_departures", trek_ref=trek_ref),
                    layout="shared/sidebar_admin.html",
                ),
                403,
            )

    bookings = departure_service.list_departure_bookings(dep.id, g.organization.id)
    summary = departure_service.get_departure_attendance_summary(dep.id, g.organization.id)
    return render_template(
        "staff/departure_attendance.html",
        trek=trek,
        departure=dep,
        bookings=bookings,
        window_info=window_info,
        summary=summary,
        post_url=url_for("admin.admin_departure_attendance", trek_ref=trek_ref, departure_id=dep.id),
        back_url=url_for("admin.trek_departures", trek_ref=trek_ref),
        layout="shared/sidebar_admin.html",
    )


@admin_bp.route("/itinerary-templates", methods=["GET"])
@login_required
@role_required("admin", "staff")
@requires_capability("itinerary.use_templates")
def itinerary_templates_list():
    library = itinerary_template_service.list_library_for_org(g.organization.id)
    treks = Trek.query.filter_by(organization_id=g.organization.id).order_by(Trek.name.asc()).all()
    from app.models.itinerary_template import CustomTemplateRequest
    custom_requests = (
        CustomTemplateRequest.query.filter_by(organization_id=g.organization.id)
        .order_by(CustomTemplateRequest.created_at.desc())
        .all()
    )
    layout = "shared/sidebar_admin.html" if current_user.role == "admin" else "shared/sidebar_staff.html"
    return render_template(
        "admin/itinerary_templates.html",
        library=library,
        treks=treks,
        custom_requests=custom_requests,
        platform_views=itinerary_template_service.PLATFORM_ITINERARY_VIEWS,
        layout=layout,
    )


@admin_bp.route("/itinerary-templates/views/<string:style>/preview", methods=["GET"])
@login_required
@role_required("admin", "staff")
@requires_capability("itinerary.use_templates")
def itinerary_view_preview(style: str):
    tpl_obj = None
    raw_tpl_id = (request.args.get("template_id") or "").strip()
    if raw_tpl_id:
        try:
            tpl_uuid = uuid.UUID(raw_tpl_id)
            tpl_obj = ItineraryTemplate.query.filter(
                ItineraryTemplate.id == tpl_uuid,
                (ItineraryTemplate.organization_id == g.organization.id) | ItineraryTemplate.organization_id.is_(None),
            ).first_or_404()
        except ValueError:
            tpl_obj = None

    trek_stub, preview_days, org_stub = itinerary_template_service.build_itinerary_view_preview(
        style,
        template=tpl_obj,
        org=g.organization,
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


@admin_bp.route("/itinerary-templates/<uuid:id>/apply", methods=["POST"])
@login_required
@role_required("admin", "staff")
@requires_capability("itinerary.use_templates")
def itinerary_template_apply(id: uuid.UUID):
    tpl = ItineraryTemplate.query.filter(
        ItineraryTemplate.id == id,
        (ItineraryTemplate.organization_id == g.organization.id) | ItineraryTemplate.organization_id.is_(None),
    ).first_or_404()
    trek = _resolve_trek_or_404(request.form.get("trek_id", ""))
    try:
        days = itinerary_template_service.apply_template_to_trek(
            trek=trek,
            template=tpl,
            org_id=g.organization.id,
        )
        db.session.commit()
        flash(f"Copied {len(days)} itinerary days from '{tpl.title}' to '{trek.name}'.", "success")
    except (PermissionError, ValueError) as exc:
        db.session.rollback()
        flash(str(exc), "danger")
    return redirect(url_for("admin.itinerary_templates_list"))


@admin_bp.route("/itinerary-templates/<uuid:id>/purchase", methods=["POST"])
@login_required
@role_required("admin")
@requires_capability("itinerary.use_templates")
def itinerary_template_purchase(id: uuid.UUID):
    tpl = ItineraryTemplate.query.filter(
        ItineraryTemplate.id == id,
        ItineraryTemplate.organization_id.is_(None),
        ItineraryTemplate.is_published.is_(True),
    ).first_or_404()
    try:
        purchase = itinerary_template_service.initiate_template_purchase(
            org_id=g.organization.id,
            template=tpl,
            buyer_user_id=current_user.id,
        )
        if purchase.status == "paid":
            db.session.commit()
            flash(f"Premium template '{tpl.title}' is already unlocked in your library.", "success")
            return redirect(url_for("admin.itinerary_templates_list"))

        pay_id = request.form.get("razorpay_payment_id", "").strip()
        if pay_id:
            itinerary_template_service.confirm_template_purchase(
                purchase.razorpay_order_id, pay_id, g.organization.id
            )
            db.session.add(
                AuditLog.record(
                    actor_id=current_user.id,
                    action="template.purchase",
                    target_type="itinerary_template",
                    target_id=0,
                    details=json.dumps(
                        {
                            "template_id": str(tpl.id),
                            "title": tpl.title,
                            "order_id": purchase.razorpay_order_id,
                            "amount": str(purchase.amount),
                        }
                    ),
                )
            )
            db.session.commit()
            flash(f"Unlocked premium template '{tpl.title}'! You can now copy it into any trek.", "success")
            return redirect(url_for("admin.itinerary_templates_list"))

        db.session.commit()
        return redirect(url_for("admin.itinerary_template_checkout", purchase_id=purchase.id))
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "danger")
        return redirect(url_for("admin.itinerary_templates_list"))


@admin_bp.route("/itinerary-templates/checkout/<uuid:purchase_id>", methods=["GET"])
@login_required
@role_required("admin")
@requires_capability("itinerary.use_templates")
def itinerary_template_checkout(purchase_id: uuid.UUID):
    purchase = TemplatePurchase.query.filter_by(
        id=purchase_id, organization_id=g.organization.id
    ).first_or_404()
    tpl = ItineraryTemplate.query.filter_by(id=purchase.template_id).first_or_404()
    if purchase.status == "paid":
        flash(f"Premium template '{tpl.title}' is already unlocked.", "success")
        return redirect(url_for("admin.itinerary_templates_list"))

    razorpay_key = (current_app.config.get("RAZORPAY_KEY_ID") or "").strip()
    is_live_order = (
        bool(razorpay_key)
        and razorpay_key != "rzp_test_placeholder"
        and not purchase.razorpay_order_id.startswith("order_tpl_")
    )
    amount_paise = int((Decimal(str(purchase.amount or tpl.price)) * 100).quantize(Decimal("1")))
    layout = "shared/sidebar_admin.html" if current_user.role == "admin" else "shared/sidebar_staff.html"
    return render_template(
        "admin/template_checkout.html",
        purchase=purchase,
        template=tpl,
        razorpay_key=razorpay_key,
        amount_paise=amount_paise,
        is_live_order=is_live_order,
        layout=layout,
    )


@admin_bp.route("/itinerary-templates/checkout/<uuid:purchase_id>/confirm", methods=["POST"])
@login_required
@role_required("admin")
@requires_capability("itinerary.use_templates")
def itinerary_template_checkout_confirm(purchase_id: uuid.UUID):
    purchase = TemplatePurchase.query.filter_by(
        id=purchase_id, organization_id=g.organization.id
    ).first_or_404()
    tpl = ItineraryTemplate.query.filter_by(id=purchase.template_id).first_or_404()

    pay_id = request.form.get("razorpay_payment_id", "").strip()
    sig = request.form.get("razorpay_signature", "").strip() or None
    demo_confirm = request.form.get("demo_confirm") in ("1", "true", "on", "yes")

    if not pay_id and demo_confirm:
        if not purchase.razorpay_order_id.startswith("order_tpl_") and not current_app.config.get("TESTING"):
            flash("Please complete live Razorpay checkout to unlock this template.", "warning")
            return redirect(url_for("admin.itinerary_template_checkout", purchase_id=purchase.id))
        pay_id = f"pay_sandbox_{uuid.uuid4().hex[:14]}"

    try:
        paid = itinerary_template_service.confirm_template_purchase(
            purchase.razorpay_order_id,
            pay_id,
            g.organization.id,
            signature=sig,
        )
        db.session.add(
            AuditLog.record(
                actor_id=current_user.id,
                action="template.purchase",
                target_type="itinerary_template",
                target_id=0,
                details=json.dumps(
                    {
                        "template_id": str(tpl.id),
                        "title": tpl.title,
                        "order_id": paid.razorpay_order_id,
                        "payment_id": paid.razorpay_payment_id,
                        "amount": str(paid.amount),
                    }
                ),
            )
        )
        db.session.commit()
        flash(f"Payment confirmed! '{tpl.title}' is now unlocked in your template library.", "success")
        return redirect(url_for("admin.itinerary_templates_list"))
    except Exception as exc:
        db.session.rollback()
        flash(f"Could not confirm payment: {exc}", "danger")
        return redirect(url_for("admin.itinerary_template_checkout", purchase_id=purchase.id))


@admin_bp.route("/itinerary-templates/custom-request", methods=["POST"])
@login_required
@role_required("admin", "staff")
@requires_capability("itinerary.use_templates")
def itinerary_custom_request():
    title = request.form.get("title", "").strip()
    brief = request.form.get("brief", "").strip()
    duration = request.form.get("duration_days", "5").strip()
    preferred_layout = request.form.get("preferred_layout", "custom_pdf").strip()
    pdf_file = request.files.get("reference_pdf")
    try:
        itinerary_template_service.submit_custom_request(
            org_id=g.organization.id,
            requester_user_id=current_user.id,
            title=title,
            brief=brief,
            duration_days=int(duration or 5),
            preferred_layout=preferred_layout,
            pdf_file=pdf_file,
        )
        db.session.commit()
        flash("Custom itinerary template request submitted to platform team.", "success")
    except ValueError as exc:
        db.session.rollback()
        flash(str(exc), "danger")
    return redirect(url_for("admin.itinerary_templates_list"))
