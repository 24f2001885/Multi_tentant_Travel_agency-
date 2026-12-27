"""
Tenant Branding Asset Management, SVG XSS Sanitization, EXIF Stripping,
Watermark Resolution, and Background PDF Render Jobs (Milestone P21).
"""

from datetime import datetime, timezone
from io import BytesIO
import os
import re
from typing import Any, Dict, Optional
import uuid
from xml.etree.ElementTree import register_namespace  # nosec B405

from defusedxml import DefusedXmlException
import defusedxml.ElementTree as DefusedET

from flask import current_app
from PIL import Image
from werkzeug.utils import secure_filename

from app.extensions import db
from app.models.brand_asset import (
    BRAND_ASSET_KINDS,
    WATERMARK_POSITIONS,
    BrandAsset,
    PdfRenderJob,
    TenantBrandConfig,
)


MAX_BRAND_ASSET_BYTES = 2 * 1024 * 1024  # 2 MB
ALLOWED_RASTER_EXTS = {"png", "jpg", "jpeg", "webp"}

_UNSAFE_SVG_TAGS = frozenset(
    {
        "script",
        "foreignobject",
        "iframe",
        "object",
        "embed",
        "applet",
        "meta",
        "link",
        "base",
    }
)
_DOCTYPE_OR_ENTITY_RE = re.compile(r"<!\s*(DOCTYPE|ENTITY)\b", re.IGNORECASE)
_JS_URI_RE = re.compile(r"^\s*(javascript|vbscript|data:text/html)\s*:", re.IGNORECASE)


def sanitize_svg_bytes(raw_bytes: bytes) -> bytes:
    """
    Validates & sanitizes an uploaded SVG against XXE/DOCTYPE entities,
    <script>/<foreignObject> elements, inline event handlers (on*), and javascript: URIs.
    """
    text = raw_bytes.decode("utf-8", errors="strict")
    if _DOCTYPE_OR_ENTITY_RE.search(text):
        raise ValueError("SVG DOCTYPE and ENTITY declarations are forbidden.")

    try:
        root = DefusedET.fromstring(text)
    except (DefusedET.ParseError, DefusedXmlException) as exc:
        raise ValueError(f"Malformed SVG markup: {exc}") from exc

    local_root_tag = root.tag.split("}")[-1].lower()
    if local_root_tag != "svg":
        raise ValueError("Uploaded file root element is not <svg>.")

    def _clean_element(elem: Any) -> None:
        # Remove unsafe child tags recursively
        to_remove = []
        for child in list(elem):
            child_tag = child.tag.split("}")[-1].lower()
            if child_tag in _UNSAFE_SVG_TAGS:
                to_remove.append(child)
            else:
                _clean_element(child)
        for child in to_remove:
            elem.remove(child)

        # Strip event handlers (on*) and unsafe hrefs
        bad_attrs = []
        for k, v in elem.attrib.items():
            attr_name = k.split("}")[-1].lower()
            if attr_name.startswith("on"):
                bad_attrs.append(k)
            elif attr_name in ("href", "xlink:href") and _JS_URI_RE.match(v or ""):
                bad_attrs.append(k)
            elif "javascript:" in (v or "").lower():
                bad_attrs.append(k)
        for k in bad_attrs:
            del elem.attrib[k]

    _clean_element(root)
    register_namespace("", "http://www.w3.org/2000/svg")
    register_namespace("xlink", "http://www.w3.org/1999/xlink")
    return DefusedET.tostring(root, encoding="utf-8", xml_declaration=False)


def _strip_exif_raster(raw_bytes: bytes, ext: str) -> bytes:
    """Decodes raster image via Pillow and re-saves without EXIF metadata."""
    buf = BytesIO(raw_bytes)
    img = Image.open(buf)
    img.verify()

    buf.seek(0)
    clean_img = Image.open(buf)
    if ext in ("jpg", "jpeg") and clean_img.mode in ("RGBA", "P"):
        clean_img = clean_img.convert("RGB")
    out = BytesIO()
    fmt = "PNG" if ext == "png" else ("WEBP" if ext == "webp" else "JPEG")
    clean_img.save(out, format=fmt)
    return out.getvalue()


def save_brand_asset(
    *,
    org_id: uuid.UUID,
    kind: str,
    file_storage_or_bytes: Any,
    filename: Optional[str] = None,
) -> BrandAsset:
    """Validates, sanitizes (SVG / EXIF strip), stores, and persists a BrandAsset."""
    k = (kind or "").strip().lower()
    if k not in BRAND_ASSET_KINDS:
        raise ValueError(f"Unsupported brand asset kind: {kind}")

    if hasattr(file_storage_or_bytes, "read"):
        raw = file_storage_or_bytes.read()
        raw_name = filename or getattr(file_storage_or_bytes, "filename", "") or "asset.png"
    else:
        raw = bytes(file_storage_or_bytes)
        raw_name = filename or "asset.png"

    from app.services import platform_config_service

    max_mb = max(1, platform_config_service.get_setting_int("max_brand_asset_mb", 2, org_id=org_id))
    max_bytes = max_mb * 1024 * 1024
    if not raw:
        raise ValueError("Uploaded file is empty.")
    if len(raw) > max_bytes:
        raise ValueError(f"Brand asset exceeds {max_mb} MB size limit.")

    safe_name = secure_filename(raw_name) or "brand_asset.png"
    ext = safe_name.rsplit(".", 1)[-1].lower() if "." in safe_name else ""

    if ext == "svg":
        processed = sanitize_svg_bytes(raw)
        mime_type = "image/svg+xml"
    elif ext in ALLOWED_RASTER_EXTS:
        processed = _strip_exif_raster(raw, ext)
        mime_type = f"image/{'jpeg' if ext in ('jpg', 'jpeg') else ext}"
    else:
        raise ValueError("Unsupported file format. Allowed: png, jpg, jpeg, webp, svg.")

    brand_dir = os.path.join(current_app.instance_path, "brand_assets", str(org_id))
    os.makedirs(brand_dir, exist_ok=True)
    disk_name = f"{uuid.uuid4().hex}_{safe_name}"
    disk_path = os.path.join(brand_dir, disk_name)
    with open(disk_path, "wb") as f:
        f.write(processed)

    asset = BrandAsset(
        organization_id=org_id,
        kind=k,
        filename=safe_name,
        storage_path=disk_path,
        mime_type=mime_type,
        byte_size=len(processed),
        is_active=True,
    )
    db.session.add(asset)
    db.session.flush()
    return asset


def get_or_create_brand_config(org_id: uuid.UUID) -> TenantBrandConfig:
    cfg = TenantBrandConfig.query.filter_by(organization_id=org_id).first()
    if cfg is None:
        cfg = TenantBrandConfig(
            organization_id=org_id,
            watermark_enabled=False,
            watermark_opacity=0.12,
            watermark_position="centered",
            apply_watermark_to_invoices=False,
        )
        db.session.add(cfg)
        db.session.flush()
    return cfg


def update_brand_config(
    *,
    org_id: uuid.UUID,
    navbar_asset_id: Optional[uuid.UUID] = None,
    email_asset_id: Optional[uuid.UUID] = None,
    invoice_asset_id: Optional[uuid.UUID] = None,
    itinerary_asset_id: Optional[uuid.UUID] = None,
    watermark_asset_id: Optional[uuid.UUID] = None,
    watermark_enabled: bool = False,
    watermark_opacity: float = 0.12,
    watermark_position: str = "centered",
    apply_watermark_to_invoices: bool = False,
) -> TenantBrandConfig:
    pos = (watermark_position or "centered").strip().lower()
    if pos not in WATERMARK_POSITIONS:
        raise ValueError(f"Unsupported watermark position: {watermark_position}")
    opacity = max(0.03, min(0.85, float(watermark_opacity)))

    # Validate every selected asset belongs strictly to org_id
    for aid in (navbar_asset_id, email_asset_id, invoice_asset_id, itinerary_asset_id, watermark_asset_id):
        if aid is not None:
            owned = BrandAsset.query.filter_by(id=aid, organization_id=org_id, is_active=True).first()
            if owned is None:
                raise ValueError("Selected brand asset does not belong to this organization.")

    cfg = get_or_create_brand_config(org_id)
    cfg.navbar_asset_id = navbar_asset_id
    cfg.email_asset_id = email_asset_id
    cfg.invoice_asset_id = invoice_asset_id
    cfg.itinerary_asset_id = itinerary_asset_id
    cfg.watermark_asset_id = watermark_asset_id
    cfg.watermark_enabled = bool(watermark_enabled)
    cfg.watermark_opacity = opacity
    cfg.watermark_position = pos
    cfg.apply_watermark_to_invoices = bool(apply_watermark_to_invoices)
    db.session.flush()
    return cfg


def get_pdf_brand_context(org_id: uuid.UUID) -> Dict[str, Any]:
    """Resolves logo file:// URIs and watermark flags for itinerary/invoice PDF templates."""
    cfg = get_or_create_brand_config(org_id)

    def _uri(aid: Optional[uuid.UUID]) -> Optional[str]:
        if aid is None:
            return None
        row = BrandAsset.query.filter_by(id=aid, organization_id=org_id).first()
        if row and row.storage_path and os.path.exists(row.storage_path):
            return "file:///" + row.storage_path.replace("\\", "/")
        return None

    return {
        "brand_config": cfg,
        "itinerary_logo_uri": _uri(cfg.itinerary_asset_id),
        "invoice_logo_uri": _uri(cfg.invoice_asset_id),
        "watermark_uri": _uri(cfg.watermark_asset_id),
    }


def enqueue_pdf_render_job(org_id: uuid.UUID, job_type: str, entity_id: Any) -> PdfRenderJob:
    jt = (job_type or "").strip().lower()
    if jt not in ("itinerary", "invoice"):
        raise ValueError(f"Unsupported PDF job_type: {job_type}")
    job = PdfRenderJob(
        organization_id=org_id,
        job_type=jt,
        entity_id=str(entity_id),
        status="queued",
    )
    db.session.add(job)
    db.session.flush()
    return job


def process_pdf_render_job(job: PdfRenderJob) -> PdfRenderJob:
    """Executes a queued PdfRenderJob safely and persists output PDF path on disk."""
    job.status = "running"
    db.session.flush()
    try:
        pdf_bytes = b""
        if job.job_type == "itinerary":
            from app.models.trek import Trek
            from app.services import itinerary_service

            trek = Trek.query.filter_by(
                id=int(job.entity_id),
                organization_id=job.organization_id,
            ).first()
            if trek is None:
                raise ValueError("Target trek not found for PDF job.")
            pdf_bytes = itinerary_service.render_pdf(trek)
        elif job.job_type == "invoice":
            from app.models.invoice import Invoice
            from app.services import invoice_service

            inv = Invoice.query.filter_by(
                id=uuid.UUID(job.entity_id),
                organization_id=job.organization_id,
            ).first()
            if inv is None:
                raise ValueError("Target invoice not found for PDF job.")
            pdf_bytes = invoice_service.get_invoice_pdf_bytes(inv) or b"%PDF-1.4\n"

        out_dir = os.path.join(current_app.instance_path, "rendered_pdfs", str(job.organization_id))
        os.makedirs(out_dir, exist_ok=True)
        out_path = os.path.join(out_dir, f"{job.job_type}_{job.id}.pdf")
        with open(out_path, "wb") as f:
            f.write(pdf_bytes)

        job.output_path = out_path
        job.status = "completed"
        job.completed_at = datetime.now(timezone.utc)
        job.error_message = None
    except Exception as exc:
        job.status = "failed"
        job.error_message = str(exc)
        job.completed_at = datetime.now(timezone.utc)
    db.session.flush()
    return job
