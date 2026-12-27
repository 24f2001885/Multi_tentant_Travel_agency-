"""P30 template variants (m1/m1.1/m1.2) and tenant-approval gate

Revision ID: w6x7y8z9a0b1
Revises: v5w6x7y8z9a0
Create Date: 2026-12-26 19:00:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "w6x7y8z9a0b1"
down_revision = "v5w6x7y8z9a0"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("message_templates", sa.Column("variant_label", sa.String(length=48), nullable=True))

    with op.batch_alter_table("message_template_requests") as batch_op:
        batch_op.add_column(sa.Column("variant_label", sa.String(length=48), nullable=True))
        batch_op.add_column(
            sa.Column(
                "requested_by_role",
                sa.String(length=24),
                nullable=False,
                server_default="tenant_admin",
            )
        )
        batch_op.add_column(
            sa.Column(
                "tenant_approved_by_user_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="SET NULL"),
                nullable=True,
            )
        )
        batch_op.add_column(sa.Column("tenant_approved_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.drop_constraint("ck_message_template_requests_status", type_="check")
        batch_op.create_check_constraint(
            "ck_message_template_requests_status",
            "status IN ('pending', 'awaiting_tenant_approval', 'approved', 'rejected')",
        )


def downgrade():
    with op.batch_alter_table("message_template_requests") as batch_op:
        batch_op.drop_constraint("ck_message_template_requests_status", type_="check")
        batch_op.create_check_constraint(
            "ck_message_template_requests_status",
            "status IN ('pending', 'approved', 'rejected')",
        )
        batch_op.drop_column("tenant_approved_at")
        batch_op.drop_column("tenant_approved_by_user_id")
        batch_op.drop_column("requested_by_role")
        batch_op.drop_column("variant_label")

    op.drop_column("message_templates", "variant_label")
