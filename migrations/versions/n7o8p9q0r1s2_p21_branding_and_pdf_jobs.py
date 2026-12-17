"""P21 brand_assets, tenant_brand_configs, and pdf_render_jobs tables

Revision ID: n7o8p9q0r1s2
Revises: m6n7o8p9q0r1
Create Date: 2026-12-17 06:46:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "n7o8p9q0r1s2"
down_revision = "m6n7o8p9q0r1"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "brand_assets",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.String(length=32), nullable=False),
        sa.Column("filename", sa.String(length=255), nullable=False),
        sa.Column("storage_path", sa.String(length=500), nullable=False),
        sa.Column("mime_type", sa.String(length=80), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "kind IN ('primary_logo', 'monochrome_logo', 'favicon', 'watermark', 'email_header', 'pdf_header')",
            name="ck_brand_assets_kind",
        ),
    )

    op.create_table(
        "tenant_brand_configs",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("navbar_asset_id", sa.Uuid(as_uuid=True), sa.ForeignKey("brand_assets.id", ondelete="SET NULL"), nullable=True),
        sa.Column("email_asset_id", sa.Uuid(as_uuid=True), sa.ForeignKey("brand_assets.id", ondelete="SET NULL"), nullable=True),
        sa.Column("invoice_asset_id", sa.Uuid(as_uuid=True), sa.ForeignKey("brand_assets.id", ondelete="SET NULL"), nullable=True),
        sa.Column("itinerary_asset_id", sa.Uuid(as_uuid=True), sa.ForeignKey("brand_assets.id", ondelete="SET NULL"), nullable=True),
        sa.Column("watermark_asset_id", sa.Uuid(as_uuid=True), sa.ForeignKey("brand_assets.id", ondelete="SET NULL"), nullable=True),
        sa.Column("watermark_enabled", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("watermark_opacity", sa.Float(), nullable=False, server_default="0.12"),
        sa.Column("watermark_position", sa.String(length=20), nullable=False, server_default="centered"),
        sa.Column("apply_watermark_to_invoices", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "watermark_position IN ('centered', 'tiled', 'corner')",
            name="ck_brand_config_watermark_pos",
        ),
    )

    op.create_table(
        "pdf_render_jobs",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("job_type", sa.String(length=32), nullable=False),
        sa.Column("entity_id", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="queued"),
        sa.Column("output_path", sa.String(length=500), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("job_type IN ('itinerary', 'invoice')", name="ck_pdf_jobs_type"),
        sa.CheckConstraint("status IN ('queued', 'running', 'completed', 'failed')", name="ck_pdf_jobs_status"),
    )


def downgrade():
    op.drop_table("pdf_render_jobs")
    op.drop_table("tenant_brand_configs")
    op.drop_table("brand_assets")
