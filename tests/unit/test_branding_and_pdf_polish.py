"""Unit tests for P21 BrandAssets, SVG sanitization, EXIF stripping, PDF polish, and async PDF jobs."""

from io import BytesIO
import sys
import types

from PIL import Image
import pytest

from app.extensions import db
from app.services import branding_service, itinerary_service
from app.tenancy.scoping import tenant_context


def test_svg_sanitization_strips_script_and_event_handlers():
    malicious_svg = (
        b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)">'
        b'<script>fetch("https://evil.example")</script>'
        b'<foreignObject><div>xss</div></foreignObject>'
        b'<a href="javascript:alert(2)"><circle cx="20" cy="20" r="10" onclick="evil()"/></a>'
        b'</svg>'
    )
    cleaned = branding_service.sanitize_svg_bytes(malicious_svg).decode("utf-8")
    assert "<script" not in cleaned.lower()
    assert "foreignobject" not in cleaned.lower()
    assert "onload" not in cleaned.lower()
    assert "onclick" not in cleaned.lower()
    assert "javascript:" not in cleaned.lower()
    assert "<circle" in cleaned

    with pytest.raises(ValueError):
        branding_service.sanitize_svg_bytes(b'<!DOCTYPE svg [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><svg/>')


def test_raster_exif_strip_and_watermark_pdf_polish(app, org_a, make_trek):
    img_buf = BytesIO()
    img = Image.new("RGB", (32, 32), color=(15, 80, 180))
    exif = Image.Exif()
    exif[0x010E] = "Sensitive Camera GPS Note"
    img.save(img_buf, format="JPEG", exif=exif)
    raw_jpg = img_buf.getvalue()

    with app.app_context(), tenant_context(org_a.id):
        logo = branding_service.save_brand_asset(
            org_id=org_a.id,
            kind="primary_logo",
            file_storage_or_bytes=raw_jpg,
            filename="logo.jpg",
        )
        assert logo.mime_type == "image/jpeg"
        with open(logo.storage_path, "rb") as saved:
            stripped = Image.open(BytesIO(saved.read()))
            assert 0x010E not in stripped.getexif()

        branding_service.update_brand_config(
            org_id=org_a.id,
            itinerary_asset_id=logo.id,
            watermark_asset_id=logo.id,
            watermark_enabled=True,
            watermark_opacity=0.22,
            watermark_position="tiled",
            apply_watermark_to_invoices=True,
        )
        trek = make_trek(org_a, status="open", name="Polished Summit")
        db.session.commit()

        # Render PDF HTML and verify cover page, page counters, logo URI, and watermark CSS
        fake_weasy = types.ModuleType("weasyprint")

        class _FakeHTML:
            def __init__(self, string=""):
                self._s = string

            def write_pdf(self):
                return self._s.encode("utf-8")

        fake_weasy.HTML = _FakeHTML
        old_mod = sys.modules.get("weasyprint")
        sys.modules["weasyprint"] = fake_weasy
        try:
            pdf_bytes = itinerary_service.render_pdf(trek)
            html_str = pdf_bytes.decode("utf-8")
            assert "cover-page" in html_str
            assert "counter(page)" in html_str
            assert "pdf-watermark" in html_str
            assert "opacity: 0.22" in html_str

            # Async PDF job lifecycle
            job = branding_service.enqueue_pdf_render_job(org_a.id, "itinerary", trek.id)
            assert job.status == "queued"
            branding_service.process_pdf_render_job(job)
            db.session.commit()
            assert job.status == "completed"
            assert job.output_path is not None
        finally:
            if old_mod is None:
                sys.modules.pop("weasyprint", None)
            else:
                sys.modules["weasyprint"] = old_mod
