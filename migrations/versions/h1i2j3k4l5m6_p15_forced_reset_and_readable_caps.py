"""p15_forced_reset_and_readable_caps

Revision ID: h1i2j3k4l5m6
Revises: g1h2i3j4k5l6
Create Date: 2026-12-17 06:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "h1i2j3k4l5m6"
down_revision = "g1h2i3j4k5l6"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("platform_admins", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("must_reset_password", sa.Boolean(), nullable=False, server_default=sa.false())
        )

    with op.batch_alter_table("capabilities", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("label", sa.String(length=120), nullable=False, server_default="")
        )
        batch_op.add_column(
            sa.Column("group", sa.String(length=50), nullable=False, server_default="General")
        )


def downgrade():
    with op.batch_alter_table("capabilities", schema=None) as batch_op:
        batch_op.drop_column("group")
        batch_op.drop_column("label")

    with op.batch_alter_table("platform_admins", schema=None) as batch_op:
        batch_op.drop_column("must_reset_password")
