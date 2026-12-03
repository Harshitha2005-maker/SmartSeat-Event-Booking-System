import datetime as dt
from sqlalchemy import (String, Integer, ForeignKey, CheckConstraint, UniqueConstraint,
                        Index, DateTime, func)
from sqlalchemy.orm import Mapped, mapped_column
from .core import Base

TS = DateTime(timezone=True)

class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(100))
    password_hash: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[dt.datetime] = mapped_column(TS, server_default=func.now())

class Event(Base):
    __tablename__ = "events"
    __table_args__ = (CheckConstraint("capacity > 0", name="ck_event_capacity_pos"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    capacity: Mapped[int] = mapped_column(Integer)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[dt.datetime] = mapped_column(TS, server_default=func.now())

class Hold(Base):
    __tablename__ = "holds"
    __table_args__ = (
        CheckConstraint("seats > 0", name="ck_hold_seats_pos"),
        CheckConstraint("status in ('active','confirmed','cancelled','expired')", name="ck_hold_status"),
        Index("ix_holds_event_status_exp", "event_id", "status", "expires_at"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    seats: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(12), default="active")
    expires_at: Mapped[dt.datetime] = mapped_column(TS)
    created_at: Mapped[dt.datetime] = mapped_column(TS, server_default=func.now())

class Booking(Base):
    __tablename__ = "bookings"
    __table_args__ = (
        CheckConstraint("seats > 0", name="ck_booking_seats_pos"),
        CheckConstraint("status in ('confirmed','cancelled')", name="ck_booking_status"),
        UniqueConstraint("user_id", "idempotency_key", name="uq_booking_user_idem"),
        Index("ix_bookings_event_status", "event_id", "status"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    event_id: Mapped[int] = mapped_column(ForeignKey("events.id"))
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    hold_id: Mapped[int] = mapped_column(ForeignKey("holds.id"), unique=True)  # one booking per hold
    seats: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(12), default="confirmed")
    idempotency_key: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[dt.datetime] = mapped_column(TS, server_default=func.now())
