"""P32 departure attendance windows, booking attendance status, and booked trek comments

Revision ID: y8z9a0b1c2d3
Revises: x7y8z9a0b1c2
Create Date: 2026-12-29 00:45:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "y8z9a0b1c2d3"
down_revision = "x7y8z9a0b1c2"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("trek_departures") as batch_op:
        batch_op.add_column(
            sa.Column(
                "attendance_window_enabled",
                sa.Boolean(),
                nullable=False,
                server_default=sa.false(),
            )
        )
        batch_op.add_column(sa.Column("attendance_window_start", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("attendance_window_end", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("attendance_permitted_by_user_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("attendance_permitted_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.create_foreign_key(
            "fk_trek_departures_att_permitted_by",
            "users",
            ["attendance_permitted_by_user_id"],
            ["id"],
            ondelete="SET NULL",
        )

    with op.batch_alter_table("bookings") as batch_op:
        batch_op.add_column(
            sa.Column(
                "attendance_status",
                sa.String(length=20),
                nullable=False,
                server_default="pending",
            )
        )
        batch_op.add_column(sa.Column("attendance_marked_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("attendance_marked_by_user_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("attendance_note", sa.String(length=255), nullable=True))
        batch_op.create_foreign_key(
            "fk_bookings_att_marked_by",
            "users",
            ["attendance_marked_by_user_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_check_constraint(
            "check_valid_attendance_status",
            "attendance_status IN ('pending', 'present', 'absent')",
        )

    op.create_table(
        "trek_comments",
        sa.Column("id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("organization_id", sa.Uuid(as_uuid=True), nullable=False),
        sa.Column("trek_id", sa.Integer(), nullable=False),
        sa.Column("departure_id", sa.Uuid(as_uuid=True), nullable=True),
        sa.Column("booking_id", sa.Integer(), nullable=True),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["booking_id"], ["bookings.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["departure_id"], ["trek_departures.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["organization_id"], ["organizations.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["trek_id"], ["treks.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_trek_comments_organization_id", "trek_comments", ["organization_id"], unique=False)
    op.create_index("ix_trek_comments_trek_id", "trek_comments", ["trek_id"], unique=False)
    op.create_index("ix_trek_comments_departure_id", "trek_comments", ["departure_id"], unique=False)
    op.create_index("ix_trek_comments_user_id", "trek_comments", ["user_id"], unique=False)
    op.create_index("ix_trek_comments_trek_created", "trek_comments", ["trek_id", "created_at"], unique=False)


def downgrade():
    op.drop_index("ix_trek_comments_trek_created", table_name="trek_comments")
    op.drop_index("ix_trek_comments_user_id", table_name="trek_comments")
    op.drop_index("ix_trek_comments_departure_id", table_name="trek_comments")
    op.drop_index("ix_trek_comments_trek_id", table_name="trek_comments")
    op.drop_index("ix_trek_comments_organization_id", table_name="trek_comments")
    op.drop_table("trek_comments")

    with op.batch_alter_table("bookings") as batch_op:
        batch_op.drop_constraint("check_valid_attendance_status", type_="check")
        batch_op.drop_constraint("fk_bookings_att_marked_by", type_="foreignkey")
        batch_op.drop_column("attendance_note")
        batch_op.drop_column("attendance_marked_by_user_id")
        batch_op.drop_column("attendance_marked_at")
        batch_op.drop_column("attendance_status")

    with op.batch_alter_table("trek_departures") as batch_op:
        batch_op.drop_constraint("fk_trek_departures_att_permitted_by", type_="foreignkey")
        batch_op.drop_column("attendance_permitted_at")
        batch_op.drop_column("attendance_permitted_by_user_id")
        batch_op.drop_column("attendance_window_end")
        batch_op.drop_column("attendance_window_start")
        batch_op.drop_column("attendance_window_enabled")
