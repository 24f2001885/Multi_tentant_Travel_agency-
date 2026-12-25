"""P24 itinerary view styles, archive toggle, and custom agency PDF upload

Revision ID: q0r1s2t3u4v5
Revises: p9q0r1s2t3u4
Create Date: 2026-12-25 11:45:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "q0r1s2t3u4v5"
down_revision = "p9q0r1s2t3u4"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "itinerary_templates",
        sa.Column("layout_style", sa.String(length=64), nullable=False, server_default="accordion"),
    )
    op.add_column(
        "itinerary_templates",
        sa.Column("style_notes", sa.Text(), nullable=True),
    )
    op.add_column(
        "itinerary_templates",
        sa.Column("is_archived", sa.Boolean(), nullable=False, server_default=sa.false()),
    )

    op.add_column(
        "custom_template_requests",
        sa.Column("preferred_layout", sa.String(length=64), nullable=False, server_default="custom_pdf"),
    )
    op.add_column(
        "custom_template_requests",
        sa.Column("reference_pdf_path", sa.String(length=300), nullable=True),
    )
    op.add_column(
        "custom_template_requests",
        sa.Column("delivered_layout_style", sa.String(length=64), nullable=True),
    )


def downgrade():
    op.drop_column("custom_template_requests", "delivered_layout_style")
    op.drop_column("custom_template_requests", "reference_pdf_path")
    op.drop_column("custom_template_requests", "preferred_layout")

    op.drop_column("itinerary_templates", "is_archived")
    op.drop_column("itinerary_templates", "style_notes")
    op.drop_column("itinerary_templates", "layout_style")
