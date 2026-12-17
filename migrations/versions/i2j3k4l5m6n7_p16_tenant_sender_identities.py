"""p16_tenant_sender_identities

Revision ID: i2j3k4l5m6n7
Revises: h1i2j3k4l5m6
Create Date: 2026-12-17 06:15:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = "i2j3k4l5m6n7"
down_revision = "h1i2j3k4l5m6"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "tenant_sender_identities",
        sa.Column("id", sa.UUID(), nullable=False),
        sa.Column("organization_id", sa.UUID(), nullable=False),
        sa.Column("channel", sa.String(length=15), nullable=False),
        sa.Column("kind", sa.String(length=30), nullable=False),
        sa.Column("value", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="pending"),
        sa.Column("default_category", sa.String(length=20), nullable=True),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("credentials_encrypted", sa.Text(), nullable=True),
        sa.Column("verification_token_hash", sa.String(length=128), nullable=True),
        sa.Column("verification_metadata", sa.JSON(), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("approved_by_platform_admin_id", sa.UUID(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("channel IN ('email', 'sms', 'whatsapp')", name="check_sender_identity_channel"),
        sa.CheckConstraint(
            "kind IN ('email_from', 'sms_number', 'whatsapp_phone_id', 'whatsapp_waba_id')",
            name="check_sender_identity_kind",
        ),
        sa.CheckConstraint("status IN ('pending', 'verified', 'revoked')", name="check_sender_identity_status"),
        sa.CheckConstraint(
            "default_category IS NULL OR default_category IN ('transactional', 'campaign', 'all')",
            name="check_sender_identity_default_category",
        ),
        sa.ForeignKeyConstraint(["approved_by_platform_admin_id"], ["platform_admins.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_tenant_sender_identities_org", "tenant_sender_identities", ["organization_id"])
    op.create_index(
        "ix_tenant_sender_identities_lookup",
        "tenant_sender_identities",
        ["organization_id", "channel", "status"],
    )


def downgrade():
    op.drop_index("ix_tenant_sender_identities_lookup", table_name="tenant_sender_identities")
    op.drop_index("ix_tenant_sender_identities_org", table_name="tenant_sender_identities")
    op.drop_table("tenant_sender_identities")
