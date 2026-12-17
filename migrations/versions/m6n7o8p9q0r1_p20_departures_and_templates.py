"""P20 trek_departures split, itinerary_templates marketplace, and booking/waitlist departure links

Revision ID: m6n7o8p9q0r1
Revises: l5m6n7o8p9q0
Create Date: 2026-12-17 06:36:00.000000
"""

from alembic import op
import sqlalchemy as sa


revision = "m6n7o8p9q0r1"
down_revision = "l5m6n7o8p9q0"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "trek_departures",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "trek_id",
            sa.Integer(),
            sa.ForeignKey("treks.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("batch_label", sa.String(length=120), nullable=True),
        sa.Column("start_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("end_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("total_slots", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("available_slots", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("price_override", sa.Numeric(10, 2), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="open"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('scheduled', 'open', 'closed', 'completed', 'cancelled')",
            name="ck_trek_departures_status",
        ),
    )
    op.create_index("ix_trek_departures_org", "trek_departures", ["organization_id"])
    op.create_index("ix_trek_departures_trek", "trek_departures", ["trek_id"])

    is_pg = op.get_bind().dialect.name == "postgresql"

    op.add_column(
        "bookings",
        sa.Column("departure_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.create_index("ix_bookings_departure", "bookings", ["departure_id"])
    if is_pg:
        op.create_foreign_key(
            "fk_bookings_departure_id",
            "bookings",
            "trek_departures",
            ["departure_id"],
            ["id"],
            ondelete="SET NULL",
        )
    op.execute("DROP INDEX IF EXISTS ix_unique_active_booking")
    op.execute(
        "CREATE UNIQUE INDEX ix_unique_active_booking "
        "ON bookings (user_id, trek_id, departure_id) "
        "WHERE status IN ('pending','booked','confirmed')"
    )

    op.add_column(
        "waitlist_entries",
        sa.Column("departure_id", sa.Uuid(as_uuid=True), nullable=True),
    )
    op.create_index("ix_waitlist_departure", "waitlist_entries", ["departure_id"])
    if is_pg:
        op.create_foreign_key(
            "fk_waitlist_departure_id",
            "waitlist_entries",
            "trek_departures",
            ["departure_id"],
            ["id"],
            ondelete="SET NULL",
        )

    op.create_table(
        "itinerary_templates",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("title", sa.String(length=180), nullable=False),
        sa.Column("slug", sa.String(length=120), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False, server_default="high_altitude"),
        sa.Column("difficulty", sa.String(length=32), nullable=False, server_default="moderate"),
        sa.Column("duration_days", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("days_payload", sa.JSON(), nullable=False),
        sa.Column("is_premium", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("price", sa.Numeric(10, 2), nullable=False, server_default="0.00"),
        sa.Column("is_published", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "category IN ('high_altitude', 'weekend', 'beginner', 'expedition', 'custom')",
            name="ck_itinerary_templates_category",
        ),
    )

    op.create_table(
        "template_purchases",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "template_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("itinerary_templates.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "buyer_user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("razorpay_order_id", sa.String(length=128), nullable=True, unique=True),
        sa.Column("razorpay_payment_id", sa.String(length=128), nullable=True),
        sa.Column("amount", sa.Numeric(10, 2), nullable=False, server_default="0.00"),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="initiated"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "custom_template_requests",
        sa.Column("id", sa.Uuid(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "organization_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("organizations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "requester_user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("title", sa.String(length=180), nullable=False),
        sa.Column("brief", sa.Text(), nullable=False),
        sa.Column("duration_days", sa.Integer(), nullable=False, server_default="3"),
        sa.Column("quoted_price", sa.Numeric(10, 2), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="requested"),
        sa.Column("razorpay_order_id", sa.String(length=128), nullable=True),
        sa.Column(
            "delivered_template_id",
            sa.Uuid(as_uuid=True),
            sa.ForeignKey("itinerary_templates.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade():
    is_pg = op.get_bind().dialect.name == "postgresql"
    op.drop_table("custom_template_requests")
    op.drop_table("template_purchases")
    op.drop_table("itinerary_templates")
    if is_pg:
        op.drop_constraint("fk_waitlist_departure_id", "waitlist_entries", type_="foreignkey")
    op.drop_index("ix_waitlist_departure", table_name="waitlist_entries")
    op.drop_column("waitlist_entries", "departure_id")
    op.execute("DROP INDEX IF EXISTS ix_unique_active_booking")
    op.execute(
        "CREATE UNIQUE INDEX ix_unique_active_booking "
        "ON bookings (user_id, trek_id) "
        "WHERE status IN ('pending','booked')"
    )
    if is_pg:
        op.drop_constraint("fk_bookings_departure_id", "bookings", type_="foreignkey")
    op.drop_index("ix_bookings_departure", table_name="bookings")
    op.drop_column("bookings", "departure_id")
    op.drop_index("ix_trek_departures_trek", table_name="trek_departures")
    op.drop_index("ix_trek_departures_org", table_name="trek_departures")
    op.drop_table("trek_departures")
