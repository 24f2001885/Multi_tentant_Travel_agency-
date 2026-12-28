"""Integration & cross-tenant isolation tests for P27 Platform <-> Agency Contract & Connect workflow."""

from decimal import Decimal

from app.extensions import db
from app.models.agency_platform import AgencyContract, AgencyDiscussionThread
from app.models.billing import TenantBillingAccount
from app.models.organization import Organization
from app.tenancy.scoping import tenant_context


def test_platform_agency_contract_billing_sync_and_connect_flow(
    app, org_a, org_b, make_user, client_a, client_b, client_platform, platform_admin
):
    with app.app_context(), tenant_context(org_a.id):
        admin_a = make_user(org_a, role="admin", email="agency_a_owner@example.com")
        db.session.get(Organization, org_a.id).tenant_admin_user_id = admin_a.id
        admin_a_id = admin_a.id
        db.session.commit()

    with app.app_context(), tenant_context(org_b.id):
        admin_b = make_user(org_b, role="admin", email="agency_b_owner@example.com")
        db.session.get(Organization, org_b.id).tenant_admin_user_id = admin_b.id
        admin_b_id = admin_b.id
        db.session.commit()

    with client_platform.session_transaction() as sess:
        sess["platform_admin_id"] = str(platform_admin.id)

    # 1. Platform Admin creates & sends a contract to Org A from the Agency detail page
    c_resp = client_platform.post(
        f"/platform/organizations/{org_a.id}/contracts",
        data={
            "title": "FY26 Enterprise Commercial Agreement",
            "subscription_tier": "enterprise",
            "billing_mode": "plan",
            "billing_cycle": "annual",
            "monthly_rent": "3999.00",
            "feature_addon_fee": "450.00",
            "setup_fee": "1000.00",
            "platform_commission_pct": "1.75",
            "monthly_quota_units": "25000",
            "payment_due_day": "7",
            "sla_uptime_pct": "99.95",
            "commercial_terms": "Dedicated custom domain SSL + monthly tax invoice settlement.",
            "initial_status": "pending_acceptance",
        },
        follow_redirects=True,
    )
    assert c_resp.status_code == 200
    assert b"FY26 Enterprise Commercial Agreement" in c_resp.data

    with app.app_context(), tenant_context(org_a.id):
        pending_c = AgencyContract.query.filter_by(organization_id=org_a.id).first()
        assert pending_c is not None
        assert pending_c.status == "pending_acceptance"
        pending_c_id = pending_c.id

    # Platform also drafts an unshared internal contract to ensure Agency Admin cannot download draft PDFs
    client_platform.post(
        f"/platform/organizations/{org_a.id}/contracts",
        data={
            "title": "Internal Draft Proposal",
            "subscription_tier": "starter",
            "billing_mode": "postpaid",
            "billing_cycle": "monthly",
            "monthly_rent": "999.00",
            "initial_status": "draft",
        },
        follow_redirects=True,
    )
    with app.app_context(), tenant_context(org_a.id):
        draft_c = AgencyContract.query.filter_by(organization_id=org_a.id, status="draft").first()
        assert draft_c is not None
        draft_c_id = draft_c.id

    # 2. Platform Admin opens a discussion thread on Org A page and posts an internal note + public message
    t_resp = client_platform.post(
        f"/platform/organizations/{org_a.id}/connect/threads",
        data={
            "subject": "Review FY26 Commercial Contract Terms",
            "category": "contract_amendment",
            "priority": "high",
            "contract_id": str(pending_c_id),
            "message": "Please review the attached annual rent and commission schedule.",
        },
        follow_redirects=True,
    )
    assert t_resp.status_code == 200
    assert b"Review FY26 Commercial Contract Terms" in t_resp.data

    with app.app_context(), tenant_context(org_a.id):
        thread_a = AgencyDiscussionThread.query.filter_by(organization_id=org_a.id).first()
        assert thread_a is not None
        thread_a_id = thread_a.id

    internal_reply = client_platform.post(
        f"/platform/organizations/{org_a.id}/connect/threads/{thread_a_id}/reply",
        data={
            "body": "SECRET_OPERATOR_NOTE_DO_NOT_SHOW_AGENCY",
            "is_internal_note": "on",
        },
        follow_redirects=True,
    )
    assert internal_reply.status_code == 200
    assert b"SECRET_OPERATOR_NOTE_DO_NOT_SHOW_AGENCY" in internal_reply.data

    # 3. Agency A Admin logs into /admin/platform-connect:
    #    - sees pending contract and public thread message
    #    - does NOT see SECRET_OPERATOR_NOTE_DO_NOT_SHOW_AGENCY
    #    - cannot access draft contract PDF (404)
    #    - CAN accept the pending contract and sync billing!
    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(admin_a_id)

    hub_resp = client_a.get("/admin/platform-connect")
    assert hub_resp.status_code == 200
    assert b"FY26 Enterprise Commercial Agreement" in hub_resp.data
    assert b"Review FY26 Commercial Contract Terms" in hub_resp.data
    assert b"Please review the attached annual rent and commission schedule." in hub_resp.data
    assert b"SECRET_OPERATOR_NOTE_DO_NOT_SHOW_AGENCY" not in hub_resp.data

    draft_pdf_resp = client_a.get(f"/admin/platform-connect/contracts/{draft_c_id}/pdf")
    assert draft_pdf_resp.status_code == 404

    accept_resp = client_a.post(
        f"/admin/platform-connect/contracts/{pending_c_id}/accept",
        data={"accepted_by_name": "Agency Director A", "confirm_acceptance": "on"},
        follow_redirects=True,
    )
    assert accept_resp.status_code == 200
    assert b"accepted!" in accept_resp.data

    with app.app_context(), tenant_context(org_a.id):
        acct = TenantBillingAccount.query.filter_by(organization_id=org_a.id).first()
        assert acct.monthly_rent == Decimal("3999.00")
        assert acct.feature_usage_charge == Decimal("450.00")
        assert acct.monthly_quota_units == 25000
        assert acct.billing_mode == "plan"
        assert acct.payment_due_day == 7

    # Contract PDF downloadable on both Agency Admin & Platform Admin
    pdf_a = client_a.get(f"/admin/platform-connect/contracts/{pending_c_id}/pdf")
    assert pdf_a.status_code == 200
    assert pdf_a.mimetype == "application/pdf"

    pdf_p = client_platform.get(f"/platform/contracts/{pending_c_id}/pdf")
    assert pdf_p.status_code == 200
    assert pdf_p.mimetype == "application/pdf"

    # Agency A replies on thread -> visible to Platform Admin
    reply_a = client_a.post(
        f"/admin/platform-connect/threads/{thread_a_id}/reply",
        data={"body": "Signed and accepted! Looking forward to go-live."},
        follow_redirects=True,
    )
    assert reply_a.status_code == 200
    assert b"Signed and accepted! Looking forward to go-live." in reply_a.data

    org_page = client_platform.get(f"/platform/organizations/{org_a.id}")
    assert org_page.status_code == 200
    assert b"Signed and accepted! Looking forward to go-live." in org_page.data
    assert b"Agency Director A" in org_page.data

    # Check Admin Billing cross-link shows active contract banner
    bill_page = client_a.get("/admin/billing")
    assert bill_page.status_code == 200
    assert b"Contract &amp; Discuss Billing" in bill_page.data or b"Contract & Discuss Billing" in bill_page.data

    # 4. Cross-Tenant Isolation: Agency B Admin gets 404 on every Org A contract/thread endpoint
    with client_b.session_transaction() as sess:
        sess["_user_id"] = str(admin_b_id)

    assert client_b.post(
        f"/admin/platform-connect/contracts/{pending_c_id}/accept",
        data={"confirm_acceptance": "on"},
    ).status_code == 404
    assert client_b.get(f"/admin/platform-connect/contracts/{pending_c_id}/pdf").status_code == 404
    assert client_b.post(
        f"/admin/platform-connect/threads/{thread_a_id}/reply",
        data={"body": "Cross tenant probe"},
    ).status_code == 404
    assert client_b.post(
        f"/admin/platform-connect/threads/{thread_a_id}/status",
        data={"status": "resolved"},
    ).status_code == 404

    # 5. Dedicated Platform Admin Contracts & Connect page (/platform/contracts)
    hub_pf = client_platform.get("/platform/contracts")
    assert hub_pf.status_code == 200
    assert b"Agency Contracts &amp; Connect Hub" in hub_pf.data or b"Agency Contracts & Connect Hub" in hub_pf.data
    assert b"FY26 Enterprise Commercial Agreement" in hub_pf.data

    # Create a contract for Org B directly from /platform/contracts and open a discussion thread
    create_b_resp = client_platform.post(
        "/platform/contracts",
        data={
            "form_kind": "contract",
            "organization_id": str(org_b.id),
            "title": "Org B Hub Agreement",
            "subscription_tier": "growth",
            "billing_mode": "postpaid",
            "billing_cycle": "quarterly",
            "monthly_rent": "2499.00",
            "platform_commission_pct": "2.00",
            "initial_status": "active",
        },
        follow_redirects=True,
    )
    assert create_b_resp.status_code == 200
    assert b"Org B Hub Agreement" in create_b_resp.data

    thread_b_resp = client_platform.post(
        "/platform/contracts",
        data={
            "form_kind": "thread",
            "organization_id": str(org_b.id),
            "subject": "Org B Onboarding Check-in",
            "category": "general",
            "priority": "normal",
            "message": "Contract is active, welcome aboard!",
        },
        follow_redirects=True,
    )
    assert thread_b_resp.status_code == 200
    assert b"Org B Onboarding Check-in" in thread_b_resp.data

    # Verify /platform/contracts returns 404 on tenant hosts
    assert client_a.get("/platform/contracts").status_code == 404
    assert client_a.get("/contracts").status_code == 404


def test_staff_platform_helpdesk_escalation_and_visibility(
    app, org_a, org_b, make_user, client_a, client_b, client_platform, platform_admin
):
    from app.models.staff_profile import StaffProfile
    from app.services import contract_connect_service

    with app.app_context(), tenant_context(org_a.id):
        admin_a = make_user(org_a, role="admin", email="p29_admin_a@example.com")
        db.session.get(Organization, org_a.id).tenant_admin_user_id = admin_a.id
        admin_a_id = admin_a.id

        staff_a = make_user(org_a, role="staff", name="Rohan Lead Guide", email="p29_staff_a@example.com")
        db.session.add(StaffProfile(organization_id=org_a.id, user_id=staff_a.id, approval_status="approved"))
        staff_a_id = staff_a.id

        # Commercial billing/contract thread created by admin must stay hidden from staff
        comm_th = contract_connect_service.create_thread(
            org_a.id,
            subject="Private Commercial Rent Negotiation",
            category="contract_amendment",
            priority="normal",
            initial_message="Confidential contract clause query.",
            opened_by_role="tenant_admin",
            opened_by_name="Agency Owner",
            sender_user_id=admin_a_id,
        )
        comm_th_id = comm_th.id
        db.session.commit()

    with app.app_context(), tenant_context(org_b.id):
        staff_b = make_user(org_b, role="staff", name="Org B Staff", email="p29_staff_b@example.com")
        db.session.add(StaffProfile(organization_id=org_b.id, user_id=staff_b.id, approval_status="approved"))
        staff_b_id = staff_b.id
        db.session.commit()

    # 1. Staff opens /staff/platform-help and does NOT see commercial contract threads
    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(staff_a_id)

    help_page = client_a.get("/staff/platform-help")
    assert help_page.status_code == 200
    assert b"Ask Platform Team to Resolve a Problem" in help_page.data
    assert b"Private Commercial Rent Negotiation" not in help_page.data

    # Staff cannot post onto a commercial contract_amendment thread
    assert (
        client_a.post(
            f"/staff/platform-help/threads/{comm_th_id}/reply",
            data={"body": "Should be blocked"},
        ).status_code
        == 404
    )

    # 2. Staff submits a smaller operational issue directly to Platform
    create_resp = client_a.post(
        "/staff/platform-help/threads",
        data={
            "subject": "Trekker SMS OTP delivery delayed on Valley Trek",
            "category": "technical_issue",
            "priority": "high",
            "message": "Two trekkers waited 4 minutes for booking OTP today.",
        },
        follow_redirects=True,
    )
    assert create_resp.status_code == 200
    assert b"Trekker SMS OTP delivery delayed on Valley Trek" in create_resp.data

    with app.app_context(), tenant_context(org_a.id):
        staff_thread = AgencyDiscussionThread.query.filter_by(
            organization_id=org_a.id,
            subject="Trekker SMS OTP delivery delayed on Valley Trek",
        ).first()
        assert staff_thread is not None
        assert staff_thread.opened_by_role == "staff"
        assert staff_thread.status == "awaiting_platform"
        staff_th_id = staff_thread.id

    # 3. Platform Admin sees the Staff-raised issue on both /platform/organizations/<id> and /platform/contracts, and replies
    with client_platform.session_transaction() as sess:
        sess["platform_admin_id"] = str(platform_admin.id)

    pf_org = client_platform.get(f"/platform/organizations/{org_a.id}")
    assert pf_org.status_code == 200
    assert b"Trekker SMS OTP delivery delayed on Valley Trek" in pf_org.data
    assert b"Agency Staff" in pf_org.data

    pf_contracts = client_platform.get("/platform/contracts")
    assert pf_contracts.status_code == 200
    assert b"Trekker SMS OTP delivery delayed on Valley Trek" in pf_contracts.data

    # Platform posts a public resolution reply AND an internal note (staff/admin must NOT see internal note)
    assert (
        client_platform.post(
            f"/platform/organizations/{org_a.id}/connect/threads/{staff_th_id}/reply",
            data={"body": "Internal trace note: Twilio queue OK.", "is_internal_note": "on"},
            follow_redirects=True,
        ).status_code
        == 200
    )
    assert (
        client_platform.post(
            f"/platform/organizations/{org_a.id}/connect/threads/{staff_th_id}/reply",
            data={"body": "DLT template route refreshed for your org; OTP delivery is now instant."},
            follow_redirects=True,
        ).status_code
        == 200
    )

    # 4. Agency Admin sees ALL staff-raised issues in /admin/platform-connect (All & Staff Raised filter)
    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(admin_a_id)

    adm_all = client_a.get("/admin/platform-connect")
    assert adm_all.status_code == 200
    assert b"Trekker SMS OTP delivery delayed on Valley Trek" in adm_all.data
    assert b"Private Commercial Rent Negotiation" in adm_all.data
    assert b"DLT template route refreshed for your org" in adm_all.data
    assert b"Internal trace note: Twilio queue OK." not in adm_all.data

    adm_staff_only = client_a.get("/admin/platform-connect?scope=staff")
    assert adm_staff_only.status_code == 200
    assert b"Trekker SMS OTP delivery delayed on Valley Trek" in adm_staff_only.data
    assert b"Private Commercial Rent Negotiation" not in adm_staff_only.data

    # 5. Staff sees Platform reply (no internal note), sends follow-up reply, and marks Resolved
    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(staff_a_id)

    staff_view = client_a.get("/staff/platform-help")
    assert staff_view.status_code == 200
    assert b"DLT template route refreshed for your org" in staff_view.data
    assert b"Internal trace note: Twilio queue OK." not in staff_view.data

    r_reply = client_a.post(
        f"/staff/platform-help/threads/{staff_th_id}/reply",
        data={"body": "Tested right now and OTP arrived in 2 seconds. Thank you!"},
        follow_redirects=True,
    )
    assert r_reply.status_code == 200
    assert b"Tested right now and OTP arrived in 2 seconds." in r_reply.data

    r_res = client_a.post(
        f"/staff/platform-help/threads/{staff_th_id}/status",
        data={"status": "resolved"},
        follow_redirects=True,
    )
    assert r_res.status_code == 200

    # 6. Cross-tenant isolation: Org B staff returns 404 on Org A staff thread
    with client_b.session_transaction() as sess:
        sess["_user_id"] = str(staff_b_id)
    assert (
        client_b.post(
            f"/staff/platform-help/threads/{staff_th_id}/reply",
            data={"body": "Cross-tenant staff probe"},
        ).status_code
        == 404
    )
    # Platform host barrier on /staff/platform-help returns 404
    assert client_platform.get("/staff/platform-help").status_code == 404


def test_contract_variable_pdf_signing_link_view_download_and_signed_archive(
    app, org_a, org_b, make_user, client_a, client_b, client_platform, platform_admin, tmp_path, monkeypatch
):
    from io import BytesIO

    monkeypatch.chdir(tmp_path)
    with app.app_context(), tenant_context(org_a.id):
        admin_a = make_user(org_a, role="admin", email="sign_admin_a@example.com")
        db.session.get(Organization, org_a.id).tenant_admin_user_id = admin_a.id
        admin_a_id = admin_a.id
        db.session.commit()
    with app.app_context(), tenant_context(org_b.id):
        admin_b = make_user(org_b, role="admin", email="sign_admin_b@example.com")
        db.session.get(Organization, org_b.id).tenant_admin_user_id = admin_b.id
        admin_b_id = admin_b.id
        db.session.commit()

    with client_platform.session_transaction() as sess:
        sess["platform_admin_id"] = str(platform_admin.id)

    # 1. Platform Admin creates contract with only agency-varying fields + signing link (clauses pre-written with variables)
    create_resp = client_platform.post(
        "/platform/contracts",
        data={
            "form_kind": "contract",
            "organization_id": str(org_a.id),
            "title": "Prewritten Variable Contract",
            "subscription_tier": "enterprise",
            "billing_mode": "plan",
            "billing_cycle": "monthly",
            "monthly_rent": "4999.00",
            "platform_commission_pct": "2.75",
            "agency_legal_name": "Org A Alpine Adventures Pvt. Ltd.",
            "agency_address": "101 Glacier Avenue, Manali, HP",
            "agency_signatory_title": "Founder & CEO",
            "signing_link_url": "https://sign.example.com/sign/org-a-2026",
            "initial_status": "pending_acceptance",
        },
        follow_redirects=True,
    )
    assert create_resp.status_code == 200
    assert b"Org A Alpine Adventures Pvt. Ltd." in create_resp.data

    with app.app_context(), tenant_context(org_a.id):
        c_a = AgencyContract.query.filter_by(organization_id=org_a.id, title="Prewritten Variable Contract").first()
        assert c_a is not None
        assert c_a.signing_link_url == "https://sign.example.com/sign/org-a-2026"
        assert "Org A Alpine Adventures Pvt. Ltd." in (c_a.commercial_terms or "") or "{{ agency_legal_name }}" in (c_a.commercial_terms or "")
        c_a_id = c_a.id

    # 2. Agency Admin views & downloads generated PDF, sees external signing link & rendered clauses, uploads signed PDF
    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(admin_a_id)

    hub = client_a.get("/admin/platform-connect")
    assert hub.status_code == 200
    assert b"https://sign.example.com/sign/org-a-2026" in hub.data
    assert b"Org A Alpine Adventures Pvt. Ltd." in hub.data
    assert b"101 Glacier Avenue, Manali, HP" in hub.data
    assert b"View Contract PDF" in hub.data

    view_adm = client_a.get(f"/admin/platform-connect/contracts/{c_a_id}/pdf?inline=1")
    assert view_adm.status_code == 200
    assert view_adm.headers["Content-Disposition"].startswith("inline;")

    dl_adm = client_a.get(f"/admin/platform-connect/contracts/{c_a_id}/pdf")
    assert dl_adm.status_code == 200
    assert dl_adm.headers["Content-Disposition"].startswith("attachment;")

    acc_resp = client_a.post(
        f"/admin/platform-connect/contracts/{c_a_id}/accept",
        data={
            "confirm_acceptance": "on",
            "accepted_by_name": "Vikram Singh",
            "agency_signatory_title": "Managing Director",
            "signed_pdf": (BytesIO(b"%PDF-1.4\n%Agency Executed Copy\n"), "executed_org_a.pdf"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert acc_resp.status_code == 200
    assert b"View Signed PDF" in acc_resp.data

    # 3. Both Agency Admin and Platform Admin can view AND download the uploaded signed PDF
    assert client_a.get(f"/admin/platform-connect/contracts/{c_a_id}/pdf?kind=signed&inline=1").headers[
        "Content-Disposition"
    ].startswith("inline;")
    assert client_a.get(f"/admin/platform-connect/contracts/{c_a_id}/pdf?kind=signed").data.startswith(b"%PDF-1.4")

    assert client_platform.get(f"/platform/contracts/{c_a_id}/pdf?kind=signed&inline=1").headers[
        "Content-Disposition"
    ].startswith("inline;")
    assert client_platform.get(f"/platform/contracts/{c_a_id}/pdf?kind=signed").data.startswith(b"%PDF-1.4")

    # 4. Cross-tenant isolation: Org B Admin gets 404 viewing/downloading/uploading Org A's signed PDF
    with client_b.session_transaction() as sess:
        sess["_user_id"] = str(admin_b_id)
    assert client_b.get(f"/admin/platform-connect/contracts/{c_a_id}/pdf?kind=signed").status_code == 404
    assert (
        client_b.post(
            f"/admin/platform-connect/contracts/{c_a_id}/signed-pdf",
            data={"signed_pdf": (BytesIO(b"%PDF-1.4\n%Fake\n"), "fake.pdf")},
            content_type="multipart/form-data",
        ).status_code
        == 404
    )


def test_word_draft_editing_base_contract_selection_and_docx_download(
    app, make_user, client_platform, client_a, client_b, platform_admin, org_a, org_b, tmp_path, monkeypatch
):
    from app.models.agency_platform import AgencyContract
    from app.tenancy import tenant_context

    monkeypatch.chdir(tmp_path)
    with app.app_context(), tenant_context(org_a.id):
        admin_a = make_user(org_a, role="admin", email="docx_admin_a@example.com")
        db.session.get(Organization, org_a.id).tenant_admin_user_id = admin_a.id
        admin_a_id = admin_a.id
        db.session.commit()
    with app.app_context(), tenant_context(org_b.id):
        admin_b = make_user(org_b, role="admin", email="docx_admin_b@example.com")
        db.session.get(Organization, org_b.id).tenant_admin_user_id = admin_b.id
        admin_b_id = admin_b.id
        db.session.commit()

    with client_platform.session_transaction() as sess:
        sess["platform_admin_id"] = str(platform_admin.id)

    # 1. Create Org A contract (XYZ) & Org B contract (ABX)
    client_platform.post(
        "/platform/contracts",
        data={
            "form_kind": "contract",
            "organization_id": str(org_a.id),
            "title": "Org A XYZ Template",
            "agency_legal_name": "Alpha Co",
            "monthly_rent": "4000.00",
            "commercial_terms": "XYZ CLAUSE: {{ agency_legal_name }} monthly fee {{ monthly_rent }}.",
            "initial_status": "active",
        },
        follow_redirects=True,
    )
    with app.app_context(), tenant_context(org_a.id):
        c_xyz = AgencyContract.query.filter_by(organization_id=org_a.id, title="Org A XYZ Template").first()
        assert c_xyz is not None
        c_xyz_id = c_xyz.id

    # 2. Preview tailored clauses for Org B using Org A's contract as base
    preview_resp = client_platform.post(
        "/platform/contracts/preview-clauses",
        data={
            "organization_id": str(org_b.id),
            "base_contract_id": str(c_xyz_id),
            "agency_legal_name": "Beta Mountain Co",
            "monthly_rent": "5250.00",
        },
    )
    assert preview_resp.status_code == 200
    pj = preview_resp.get_json()
    assert pj["ok"] is True
    assert "XYZ CLAUSE: Beta Mountain Co monthly fee 5250.00." in pj["rendered_text"]

    # 3. Save as editable Word Draft inheriting from base_contract_id
    client_platform.post(
        "/platform/contracts",
        data={
            "form_kind": "contract",
            "organization_id": str(org_b.id),
            "base_contract_id": str(c_xyz_id),
            "title": "Org B Draft From XYZ",
            "agency_legal_name": "Beta Mountain Co",
            "monthly_rent": "5250.00",
            "initial_status": "draft",
        },
        follow_redirects=True,
    )
    with app.app_context(), tenant_context(org_b.id):
        draft_b = AgencyContract.query.filter_by(organization_id=org_b.id, title="Org B Draft From XYZ").first()
        assert draft_b is not None
        assert draft_b.status == "draft"
        draft_b_id = draft_b.id

    # 4. Open Word Editor, download .docx, then edit clauses & Convert to PDF & Send
    ed_get = client_platform.get(f"/platform/contracts/{draft_b_id}/edit")
    assert ed_get.status_code == 200
    assert b"XYZ CLAUSE:" in ed_get.data

    docx_plat = client_platform.get(f"/platform/contracts/{draft_b_id}/docx")
    assert docx_plat.status_code == 200
    assert docx_plat.data.startswith(b"PK")

    ed_post = client_platform.post(
        f"/platform/contracts/{draft_b_id}/edit",
        data={
            "title": "Org B Draft From XYZ",
            "subscription_tier": "enterprise",
            "billing_mode": "plan",
            "billing_cycle": "monthly",
            "monthly_rent": "5400.00",
            "agency_legal_name": "Beta Mountain Holdings Pvt Ltd",
            "commercial_terms": "FINAL WORD CLAUSE: {{ agency_legal_name }} locked at INR {{ monthly_rent }}.",
            "workflow_action": "convert_and_send",
        },
        follow_redirects=True,
    )
    assert ed_post.status_code == 200
    assert b"FINAL WORD CLAUSE:" in ed_post.data

    # 5. Agency B Admin can download .docx and PDF, while Org A Admin gets 404 & host barrier holds
    with client_b.session_transaction() as sess:
        sess["_user_id"] = str(admin_b_id)
    docx_b = client_b.get(f"/admin/platform-connect/contracts/{draft_b_id}/docx")
    assert docx_b.status_code == 200
    assert docx_b.data.startswith(b"PK")

    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(admin_a_id)
    assert client_a.get(f"/admin/platform-connect/contracts/{draft_b_id}/docx").status_code == 404
    assert client_a.get(f"/platform/contracts/{draft_b_id}/edit").status_code == 404
    assert client_a.get(f"/platform/contracts/{draft_b_id}/docx").status_code == 404

    # 6. Extract Word (.docx), upload Word contract into Master Base, & clone active contract as new draft
    from io import BytesIO
    from app.services import contract_connect_service as ccs

    with app.app_context(), tenant_context(org_b.id):
        sample_docx_bytes = ccs.render_master_template_docx()

    ext_resp = client_platform.post(
        "/platform/contracts/extract-docx",
        data={"clauses_docx": (BytesIO(sample_docx_bytes), "base_clauses.docx")},
        content_type="multipart/form-data",
    )
    assert ext_resp.status_code == 200
    assert ext_resp.get_json()["ok"] is True

    master_dl = client_platform.get("/platform/contracts/master-template/docx")
    assert master_dl.status_code == 200
    assert master_dl.data.startswith(b"PK")

    master_up = client_platform.post(
        "/platform/contracts",
        data={
            "form_kind": "master_template",
            "master_action": "save",
            "master_clauses_docx": (BytesIO(sample_docx_bytes), "master_override.docx"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert master_up.status_code == 200

    row_word_up = client_platform.post(
        f"/platform/organizations/{org_b.id}/contracts/{draft_b_id}/action",
        data={
            "action": "upload_word",
            "next": "contracts",
            "clauses_docx": (BytesIO(sample_docx_bytes), "contract_word.docx"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert row_word_up.status_code == 200

    uploaded_dl = client_platform.get(f"/platform/contracts/{draft_b_id}/docx?kind=uploaded")
    assert uploaded_dl.status_code == 200
    assert uploaded_dl.data == sample_docx_bytes

    clone_resp = client_platform.post(
        f"/platform/contracts/{c_xyz_id}/edit",
        data={
            "title": "Org A Amended Draft",
            "subscription_tier": "enterprise",
            "billing_mode": "plan",
            "billing_cycle": "monthly",
            "monthly_rent": "4200.00",
            "commercial_terms": "AMENDED CLAUSE: {{ agency_legal_name }} pays INR {{ monthly_rent }}.",
            "workflow_action": "clone_draft",
        },
        follow_redirects=True,
    )
    assert clone_resp.status_code == 200
    assert b"AMENDED CLAUSE:" in clone_resp.data


def test_platform_connect_side_drawer_and_standalone_chat(
    app, client_platform, client_a, platform_admin, org_a, make_user
):
    with app.app_context(), tenant_context(org_a.id):
        adm = make_user(org_a, role="admin", email="drawer_adm@example.com")
        adm_id = adm.id
        db.session.commit()

    with client_platform.session_transaction() as sess:
        sess["platform_admin_id"] = str(platform_admin.id)

    # 1. Global side drawer present on dashboard & sidebar includes Agency Connect Chat link
    dash = client_platform.get("/platform/dashboard")
    assert dash.status_code == 200
    assert b"pfConnectSideDrawer" in dash.data
    assert b"Agency Side Chat" in dash.data
    assert b"/platform/connect" in dash.data

    # 2. Dedicated /platform/connect page & ?embed=1 side-panel frame both render cleanly
    standalone = client_platform.get("/platform/connect")
    assert standalone.status_code == 200
    assert b"Agency Connect &amp; Issue Chat" in standalone.data

    embed = client_platform.get("/platform/connect?embed=1")
    assert embed.status_code == 200
    assert b"Agency Connect &amp; Issue Resolution Chat" in embed.data
    assert b'name="next" value="connect_embed"' in embed.data

    # 3. Starting thread from embed drawer redirects back inside ?embed=1 preserving thread_id
    th_post = client_platform.post(
        "/platform/connect?embed=1",
        data={
            "organization_id": str(org_a.id),
            "subject": "Side Drawer Issue Check",
            "category": "technical_issue",
            "priority": "urgent",
            "message": "Investigating from side panel",
            "next": "connect_embed",
            "embed": "1",
        },
        follow_redirects=False,
    )
    assert th_post.status_code == 302
    assert "/platform/connect" in th_post.headers["Location"]
    assert "embed=1" in th_post.headers["Location"]
    assert "thread_id=" in th_post.headers["Location"]

    # 4. Tenant host barrier returns 404 on /platform/connect
    with client_a.session_transaction() as sess:
        sess["_user_id"] = str(adm_id)
    assert client_a.get("/platform/connect").status_code == 404
