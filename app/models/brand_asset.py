"""
Tenant Brand Assets, Per-Use Asset Configuration, Watermark Controls,
and Background PDF Render Jobs (Milestone P21).
"""

from datetime import datetime, timezone
import uuid

from app.extensions import db
from app.tenancy.scoping import TenantScopedMixin


BRAND_ASSET_KINDS = (
    "primary_logo",
    "monochrome_logo",
    "favicon",
    "watermark",
    "email_header",
    "pdf_header",
)

WATERMARK_POSITIONS = ("centered", "tiled", "corner")


class BrandAsset(TenantScopedMixin, db.Model):
    __tablename__ = "brand_assets"

    id = db.Column(db.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    kind = db.Column(db.String(32), nullable=False, index=True)
    filename = db.Column(db.String(255), nullable=False)
    storage_path = db.Column(db.String(500), nullable=False)
    mime_type = db.Column(db.String(80), nullable=False)
    byte_size = db.Column(db.Integer, nullable=False, default=0)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        db.CheckConstraint(
            "kind IN ('primary_logo', 'monochrome_logo', 'favicon', 'watermark', 'email_header', 'pdf_header')",
            name="ck_brand_assets_kind",
        ),
    )


class TenantBrandConfig(TenantScopedMixin, db.Model):
    __tablename__ = "tenant_brand_configs"

    id = db.Column(db.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    navbar_asset_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("brand_assets.id", ondelete="SET NULL"),
        nullable=True,
    )
    email_asset_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("brand_assets.id", ondelete="SET NULL"),
        nullable=True,
    )
    invoice_asset_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("brand_assets.id", ondelete="SET NULL"),
        nullable=True,
    )
    itinerary_asset_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("brand_assets.id", ondelete="SET NULL"),
        nullable=True,
    )
    watermark_asset_id = db.Column(
        db.Uuid(as_uuid=True),
        db.ForeignKey("brand_assets.id", ondelete="SET NULL"),
        nullable=True,
    )
    watermark_enabled = db.Column(db.Boolean, nullable=False, default=False)
    watermark_opacity = db.Column(db.Float, nullable=False, default=0.12)
    watermark_position = db.Column(db.String(20), nullable=False, default="centered")
    apply_watermark_to_invoices = db.Column(db.Boolean, nullable=False, default=False)
    updated_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    __table_args__ = (
        db.CheckConstraint(
            "watermark_position IN ('centered', 'tiled', 'corner')",
            name="ck_brand_config_watermark_pos",
        ),
    )


class PdfRenderJob(TenantScopedMixin, db.Model):
    __tablename__ = "pdf_render_jobs"

    id = db.Column(db.Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    job_type = db.Column(db.String(32), nullable=False)  # itinerary | invoice
    entity_id = db.Column(db.String(64), nullable=False)
    status = db.Column(db.String(24), nullable=False, default="queued")
    output_path = db.Column(db.String(500), nullable=True)
    error_message = db.Column(db.Text, nullable=True)
    created_at = db.Column(
        db.DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    completed_at = db.Column(db.DateTime(timezone=True), nullable=True)

    __table_args__ = (
        db.CheckConstraint("job_type IN ('itinerary', 'invoice')", name="ck_pdf_jobs_type"),
        db.CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed')",
            name="ck_pdf_jobs_status",
        ),
    )
