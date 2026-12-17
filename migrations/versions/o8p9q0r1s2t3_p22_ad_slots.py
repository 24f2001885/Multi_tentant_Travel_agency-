"""P22 ad_slots table

Revision ID: o8p9q0r1s2t3
Revises: n7o8p9q0r1s2
Create Date: 2026-12-17 06:52:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "o8p9q0r1s2t3"
down_revision = "n7o8p9q0r1s2"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "ad_slots",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("placement", sa.String(length=20), nullable=False, server_default="in_feed"),
        sa.Column("source_type", sa.String(length=24), nullable=False, server_default="house_promo"),
        sa.Column("page_scope", sa.String(length=24), nullable=False, server_default="all_content"),
        sa.Column("title", sa.String(length=160), nullable=False),
        sa.Column("body", sa.String(length=320), nullable=True),
        sa.Column("cta_label", sa.String(length=60), nullable=True),
        sa.Column("target_url", sa.String(length=500), nullable=True),
        sa.Column("image_url", sa.String(length=500), nullable=True),
        sa.Column(
            "sponsored_trek_id",
            sa.Integer(),
            sa.ForeignKey("treks.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("ad_network_unit_id", sa.String(length=128), nullable=True),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("placement IN ('header', 'sidebar', 'in_feed', 'footer')", name="ck_ad_slots_placement"),
        sa.CheckConstraint("source_type IN ('house_promo', 'sponsored_trek', 'ad_network')", name="ck_ad_slots_source"),
        sa.CheckConstraint("page_scope IN ('browse', 'trek_detail', 'all_content')", name="ck_ad_slots_page_scope"),
    )


def downgrade():
    op.drop_table("ad_slots")
