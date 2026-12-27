"""P29 allow staff sender_role on agency_discussion_messages

Revision ID: v5w6x7y8z9a0
Revises: u4v5w6x7y8z9
Create Date: 2026-12-26 18:45:00.000000
"""

from alembic import op


revision = "v5w6x7y8z9a0"
down_revision = "u4v5w6x7y8z9"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("agency_discussion_messages") as batch_op:
        batch_op.drop_constraint("ck_agency_msg_sender_role", type_="check")
        batch_op.create_check_constraint(
            "ck_agency_msg_sender_role",
            "sender_role IN ('platform_admin', 'tenant_admin', 'staff', 'system')",
        )


def downgrade():
    with op.batch_alter_table("agency_discussion_messages") as batch_op:
        batch_op.drop_constraint("ck_agency_msg_sender_role", type_="check")
        batch_op.create_check_constraint(
            "ck_agency_msg_sender_role",
            "sender_role IN ('platform_admin', 'tenant_admin', 'system')",
        )
