"""P33 contract Word (.docx) archive path and text-length platform_settings.value

Revision ID: z9a0b1c2d3e4
Revises: y8z9a0b1c2d3
Create Date: 2026-12-29 00:45:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "z9a0b1c2d3e4"
down_revision = "y8z9a0b1c2d3"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("agency_contracts", sa.Column("uploaded_docx_path", sa.String(length=300), nullable=True))
    op.alter_column(
        "platform_settings",
        "value",
        existing_type=sa.String(length=255),
        type_=sa.Text(),
        existing_nullable=False,
    )


def downgrade():
    op.alter_column(
        "platform_settings",
        "value",
        existing_type=sa.Text(),
        type_=sa.String(length=255),
        existing_nullable=False,
    )
    op.drop_column("agency_contracts", "uploaded_docx_path")
