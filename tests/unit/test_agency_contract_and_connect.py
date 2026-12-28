"""Unit tests for P27 Platform <-> Agency Contracts, Billing Alignment & Discussion Connect."""

from datetime import date, timedelta
from decimal import Decimal
import pytest

from app.extensions import db
from app.models.billing import TenantBillingAccount
from app.models.organization import Organization
from app.services import contract_connect_service
from app.tenancy.scoping import tenant_context


def test_contract_lifecycle_activation_supersedes_and_syncs_billing(app, org_a, make_user):
    with app.app_context(), tenant_context(org_a.id):
        admin_a = make_user(org_a, role="admin", email="owner_ctr@a.example.com")

        c1 = contract_connect_service.create_contract(
            org_a.id,
            title="Starter Initial Contract",
            subscription_tier="starter",
            billing_mode="postpaid",
            billing_cycle="monthly",
            monthly_rent=Decimal("999.00"),
            feature_addon_fee=Decimal("100.00"),
            monthly_quota_units=2000,
            platform_commission_pct=Decimal("3.00"),
            payment_due_day=10,
            initial_status="active",
        )
        db.session.commit()
        c1_id = c1.id

        acct = TenantBillingAccount.query.filter_by(organization_id=org_a.id).first()
        assert acct is not None
        assert acct.monthly_rent == Decimal("999.00")
        assert acct.monthly_quota_units == 2000
        assert acct.billing_mode == "postpaid"
        assert acct.payment_due_day == 10

        c2 = contract_connect_service.create_contract(
            org_a.id,
            title="Growth Annual Upgrade",
            subscription_tier="growth",
            billing_mode="plan",
            billing_cycle="annual",
            monthly_rent=Decimal("2499.00"),
            feature_addon_fee=Decimal("350.00"),
            monthly_quota_units=15000,
            platform_commission_pct=Decimal("2.00"),
            payment_due_day=15,
            initial_status="draft",
        )
        assert c2.status == "draft"
        c2 = contract_connect_service.send_contract_for_acceptance(c2.id, org_a.id)
        assert c2.status == "pending_acceptance"

        c2 = contract_connect_service.activate_contract(
            c2.id,
            org_a.id,
            accepted_by_user_id=admin_a.id,
            accepted_by_name="Owner A",
            sync_billing=True,
        )
        db.session.commit()

        db.session.expire_all()
        c1_refreshed = db.session.get(type(c1), c1_id)
        org_refreshed = db.session.get(Organization, org_a.id)
        acct_refreshed = TenantBillingAccount.query.filter_by(organization_id=org_a.id).first()

        assert c2.status == "active"
        assert c2.accepted_by_name == "Owner A"
        assert c1_refreshed.status == "superseded"
        assert org_refreshed.subscription_tier == "growth"
        assert acct_refreshed.billing_mode == "plan"
        assert acct_refreshed.monthly_rent == Decimal("2499.00")
        assert acct_refreshed.feature_usage_charge == Decimal("350.00")
        assert acct_refreshed.monthly_quota_units == 15000
        assert acct_refreshed.payment_due_day == 15


def test_contract_validation_and_pdf_render(app, org_a):
    with app.app_context(), tenant_context(org_a.id):
        with pytest.raises(ValueError, match="negative"):
            contract_connect_service.create_contract(
                org_a.id,
                title="Bad Rent",
                monthly_rent=Decimal("-10.00"),
            )

        with pytest.raises(ValueError, match="commission"):
            contract_connect_service.create_contract(
                org_a.id,
                title="Bad Commission",
                platform_commission_pct=Decimal("150.00"),
            )

        with pytest.raises(ValueError, match="end date"):
            contract_connect_service.create_contract(
                org_a.id,
                title="Bad Dates",
                start_date=date.today(),
                end_date=date.today() - timedelta(days=1),
            )

        c = contract_connect_service.create_contract(
            org_a.id,
            title="PDF Check Contract",
            initial_status="pending_acceptance",
        )
        pdf_bytes = contract_connect_service.render_contract_pdf(c, org_a)
        assert len(pdf_bytes) > 50
        assert pdf_bytes.startswith(b"%PDF")


def test_discussion_threads_internal_note_isolation_and_cross_org_refs(app, org_a, org_b, platform_admin, make_user):
    with app.app_context(), tenant_context(org_b.id):
        c_b = contract_connect_service.create_contract(
            org_b.id,
            title="Org B Agreement",
            initial_status="active",
        )
        db.session.commit()
        c_b_id = c_b.id

    with app.app_context(), tenant_context(org_a.id):
        admin_a = make_user(org_a, role="admin", email="talk_a@a.example.com")

        # Cannot link Org B contract to Org A thread
        with pytest.raises(ValueError, match="does not belong"):
            contract_connect_service.create_thread(
                org_a.id,
                subject="Cross ref attempt",
                initial_message="Hello",
                opened_by_role="tenant_admin",
                opened_by_name="Admin A",
                contract_id=c_b_id,
            )

        th = contract_connect_service.create_thread(
            org_a.id,
            subject="Need clarity on March billing rent",
            category="billing_dispute",
            priority="high",
            initial_message="Please explain the messaging line item.",
            opened_by_role="tenant_admin",
            opened_by_name=admin_a.name,
            opened_by_email=admin_a.email,
            sender_user_id=admin_a.id,
        )
        assert th.status == "awaiting_platform"

        # Internal note must NOT flip status or leak to public_messages()
        internal_msg = contract_connect_service.post_message(
            th.id,
            org_a.id,
            sender_role="platform_admin",
            sender_name=platform_admin.name,
            sender_email=platform_admin.email,
            body="INTERNAL ONLY: verify autopay webhook retries before replying.",
            sender_platform_admin_id=platform_admin.id,
            is_internal_note=True,
        )
        assert internal_msg.is_internal_note is True
        assert th.status == "awaiting_platform"

        pub_msg = contract_connect_service.post_message(
            th.id,
            org_a.id,
            sender_role="platform_admin",
            sender_name=platform_admin.name,
            sender_email=platform_admin.email,
            body="We verified your March statement and attached the updated summary.",
            sender_platform_admin_id=platform_admin.id,
            is_internal_note=False,
        )
        db.session.commit()

        assert pub_msg.is_internal_note is False
        assert th.status == "awaiting_agency"
        public_bodies = [m.body for m in th.public_messages()]
        assert len(public_bodies) == 2
        assert all("INTERNAL ONLY" not in b for b in public_bodies)


def test_prewritten_contract_clauses_variable_rendering_and_signed_pdf(app, org_a, tmp_path, monkeypatch):
    from io import BytesIO
    from werkzeug.datastructures import FileStorage

    monkeypatch.chdir(tmp_path)
    with app.app_context(), tenant_context(org_a.id):
        with pytest.raises(ValueError, match="https:// or http://"):
            contract_connect_service.create_contract(
                org_a.id,
                title="Unsafe Signing Link",
                signing_link_url="javascript:alert(1)",
            )

        c = contract_connect_service.create_contract(
            org_a.id,
            title="Variable Fields Agreement",
            monthly_rent=Decimal("3999.00"),
            platform_commission_pct=Decimal("3.25"),
            agency_legal_name="Alpha Himalaya Treks Pvt Ltd",
            agency_address="42 Mall Road, Rishikesh, UK",
            agency_signatory_title="Managing Partner",
            signing_link_url="https://sign.example.com/contract/alpha-himalaya",
            initial_status="pending_acceptance",
        )
        rendered = contract_connect_service.render_contract_clauses(c, org_a)
        assert "Alpha Himalaya Treks Pvt Ltd" in rendered
        assert "42 Mall Road, Rishikesh, UK" in rendered
        assert "3999.00" in rendered
        assert "3.25%" in rendered
        assert "{{" not in rendered

        pdf_bytes = contract_connect_service.render_contract_pdf(c, org_a)
        assert pdf_bytes.startswith(b"%PDF")
        assert len(pdf_bytes) > 200
        assert c.signing_link_url == "https://sign.example.com/contract/alpha-himalaya"

        # Reject invalid non-PDF upload
        with pytest.raises(ValueError, match="valid PDF"):
            bad_file = FileStorage(stream=BytesIO(b"not-a-pdf"), filename="signed.pdf")
            contract_connect_service.save_signed_contract_pdf(c, bad_file, uploaded_by="Admin")

        good_file = FileStorage(stream=BytesIO(b"%PDF-1.4\n%Signed Contract\n"), filename="signed.pdf")
        contract_connect_service.save_signed_contract_pdf(c, good_file, uploaded_by="Director A")
        db.session.commit()

        loaded = contract_connect_service.load_contract_pdf_bytes(c, org_a, kind="signed")
        assert loaded.startswith(b"%PDF-1.4")
        assert c.signed_pdf_uploaded_by == "Director A"


def test_contract_word_docx_roundtrip_draft_editing_and_base_contract(app, org_a, org_b, tmp_path, monkeypatch):
    from io import BytesIO
    import zipfile
    from werkzeug.datastructures import FileStorage
    from app.tenancy import tenant_bypass

    monkeypatch.chdir(tmp_path)
    with app.app_context():
        with tenant_context(org_a.id):
            c_xyz = contract_connect_service.create_contract(
                org_a.id,
                title="Agency A Custom XYZ",
                agency_legal_name="Org A Legal LLP",
                commercial_terms="CLAUSE XYZ: {{ agency_legal_name }} pays ₹{{ monthly_rent }} monthly.",
                monthly_rent=Decimal("3100.00"),
                initial_status="active",
            )
            c_xyz_id = c_xyz.id
            db.session.commit()

        with tenant_context(org_b.id):
            c_abx = contract_connect_service.create_contract(
                org_b.id,
                title="Agency B Custom ABX",
                agency_legal_name="Org B Expeditions Pvt Ltd",
                commercial_terms="CLAUSE ABX: {{ agency_legal_name }} operates under special ABXSLA.",
                monthly_rent=Decimal("6200.00"),
                initial_status="active",
            )
            assert "ABXSLA" in contract_connect_service.render_contract_clauses(c_abx, org_b)
            db.session.commit()

        with tenant_bypass():
            # Platform plane: create draft for Org B using Org A's XYZ contract as Base Contract
            draft_b = contract_connect_service.create_contract(
                org_b.id,
                title="Org B From Base XYZ",
                base_contract_id=c_xyz_id,
                agency_legal_name="Org B Inherited Legal Name",
                monthly_rent=Decimal("5500.00"),
                initial_status="draft",
            )
            rendered_preview = contract_connect_service.render_contract_clauses(draft_b, org_b)
            assert "CLAUSE XYZ" in rendered_preview
            assert "Org B Inherited Legal Name" in rendered_preview
            assert "5500.00" in rendered_preview

            # Render initial PDF then edit Word draft -> must clear pdf_path and export valid .docx
            contract_connect_service.render_contract_pdf(draft_b, org_b)
            assert draft_b.pdf_path is not None

            docx_bytes = contract_connect_service.render_contract_docx(draft_b, org_b)
            assert docx_bytes.startswith(b"PK")
            with zipfile.ZipFile(BytesIO(docx_bytes), "r") as zf:
                assert "word/document.xml" in zf.namelist()
                xml_txt = zf.read("word/document.xml").decode("utf-8")
                assert "CLAUSE XYZ" in xml_txt

            # Upload modified Word .docx back into clauses extractor
            docx_upload = FileStorage(stream=BytesIO(docx_bytes), filename="edited.docx")
            extracted = contract_connect_service.extract_docx_clauses_text(docx_upload)
            assert "TMA PLATFORM - COMMERCIAL AGENCY AGREEMENT" in extracted

            updated = contract_connect_service.update_draft_contract(
                draft_b.id,
                org_b.id,
                commercial_terms="CLAUSE XYZ-FINAL: {{ agency_legal_name }} adjusted rate ₹{{ monthly_rent }}.",
                monthly_rent=Decimal("5800.00"),
            )
            assert updated.pdf_path is None
            preview_txt = contract_connect_service.preview_contract_clauses_text(
                "PREVIEW: {{ agency_legal_name }} | ₹{{ monthly_rent }}",
                org_b,
                agency_legal_name="Preview Corp",
                monthly_rent=Decimal("7100.00"),
            )
            assert preview_txt == "PREVIEW: Preview Corp | ₹7100.00"

            # Save long (>255 chars) master base clauses without truncation & export master .docx
            long_master = (
                "1. MASTER BASE CLAUSE FOR {{ agency_legal_name }}\n"
                + ("Extended commercial covenant text. " * 15)
                + "\n2. FEE: INR {{ monthly_rent }}."
            )
            saved_master = contract_connect_service.save_master_contract_clauses_template(long_master)
            assert len(saved_master) > 255
            assert contract_connect_service.get_master_contract_clauses_template() == long_master.strip()
            master_docx = contract_connect_service.render_master_template_docx()
            assert master_docx.startswith(b"PK")

            # Archive uploaded Word contract on draft and verify kind='uploaded' retrieval
            docx_upload2 = FileStorage(stream=BytesIO(docx_bytes), filename="uploaded_contract.docx")
            contract_connect_service.save_uploaded_contract_docx(draft_b, docx_upload2, update_clauses=True)
            assert draft_b.uploaded_docx_path is not None
            archived_bytes = contract_connect_service.load_contract_docx_bytes(draft_b, org_b, kind="uploaded")
            assert archived_bytes == docx_bytes
            db.session.commit()
