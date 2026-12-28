"""P31 agency-varying contract fields, signing link, and signed PDF archive

Revision ID: x7y8z9a0b1c2
Revises: w6x7y8z9a0b1
Create Date: 2026-12-28 23:30:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "x7y8z9a0b1c2"
down_revision = "w6x7y8z9a0b1"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("agency_contracts", sa.Column("agency_legal_name", sa.String(length=180), nullable=True))
    op.add_column("agency_contracts", sa.Column("agency_address", sa.String(length=300), nullable=True))
    op.add_column("agency_contracts", sa.Column("agency_signatory_title", sa.String(length=120), nullable=True))
    op.add_column("agency_contracts", sa.Column("signing_link_url", sa.String(length=500), nullable=True))
    op.add_column("agency_contracts", sa.Column("signed_pdf_path", sa.String(length=300), nullable=True))
    op.add_column("agency_contracts", sa.Column("signed_pdf_uploaded_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("agency_contracts", sa.Column("signed_pdf_uploaded_by", sa.String(length=120), nullable=True))


def downgrade():
    op.drop_column("agency_contracts", "signed_pdf_uploaded_by")
    op.drop_column("agency_contracts", "signed_pdf_uploaded_at")
    op.drop_column("agency_contracts", "signed_pdf_path")
    op.drop_column("agency_contracts", "signing_link_url")
    op.drop_column("agency_contracts", "agency_signatory_title")
    op.drop_column("agency_contracts", "agency_address")
    op.drop_column("agency_contracts", "agency_legal_name")
