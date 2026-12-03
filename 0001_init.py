"""initial schema"""
from alembic import op
import sqlalchemy as sa

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None
TS = sa.DateTime(timezone=True)
NOW = sa.text("now()")

def upgrade():
    op.create_table("users",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("email", sa.String(255), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("password_hash", sa.String(100), nullable=False),
        sa.Column("created_at", TS, server_default=NOW, nullable=False))
    op.create_index("ix_users_email", "users", ["email"], unique=True)
    op.create_table("events",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("capacity", sa.Integer, nullable=False),
        sa.Column("created_by", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("created_at", TS, server_default=NOW, nullable=False),
        sa.CheckConstraint("capacity > 0", name="ck_event_capacity_pos"))
    op.create_table("holds",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("event_id", sa.Integer, sa.ForeignKey("events.id"), nullable=False),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("seats", sa.Integer, nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("expires_at", TS, nullable=False),
        sa.Column("created_at", TS, server_default=NOW, nullable=False),
        sa.CheckConstraint("seats > 0", name="ck_hold_seats_pos"),
        sa.CheckConstraint("status in ('active','confirmed','cancelled','expired')", name="ck_hold_status"))
    op.create_index("ix_holds_user_id", "holds", ["user_id"])
    op.create_index("ix_holds_event_status_exp", "holds", ["event_id", "status", "expires_at"])
    op.create_table("bookings",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("event_id", sa.Integer, sa.ForeignKey("events.id"), nullable=False),
        sa.Column("user_id", sa.Integer, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("hold_id", sa.Integer, sa.ForeignKey("holds.id"), nullable=False, unique=True),
        sa.Column("seats", sa.Integer, nullable=False),
        sa.Column("status", sa.String(12), nullable=False),
        sa.Column("idempotency_key", sa.String(100), nullable=False),
        sa.Column("created_at", TS, server_default=NOW, nullable=False),
        sa.CheckConstraint("seats > 0", name="ck_booking_seats_pos"),
        sa.CheckConstraint("status in ('confirmed','cancelled')", name="ck_booking_status"),
        sa.UniqueConstraint("user_id", "idempotency_key", name="uq_booking_user_idem"))
    op.create_index("ix_bookings_user_id", "bookings", ["user_id"])
    op.create_index("ix_bookings_event_status", "bookings", ["event_id", "status"])

def downgrade():
    for t in ("bookings", "holds", "events", "users"):
        op.drop_table(t)
