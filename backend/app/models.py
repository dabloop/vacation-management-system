"""ORM models: the Python view of the database tables.

Validation lives in two layers on purpose:
- Pydantic schemas (API layer) give friendly 422 errors to clients.
- DB constraints (here) guarantee integrity no matter which code path writes
  (a bug, a script, a manual SQL fix). The DB is the last line of defense.
"""

import enum
from datetime import date, datetime

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base


class Role(str, enum.Enum):
    EMPLOYEE = "employee"
    MANAGER = "manager"


class RequestStatus(str, enum.Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


def _enum_column(enum_cls: type[enum.Enum], name: str) -> Enum:
    # native_enum=False -> stored as VARCHAR + CHECK constraint instead of a
    # Postgres ENUM type. Same integrity guarantee, but adding a new value
    # later is a simple constraint change (ALTER TYPE on native enums is awkward
    # in migrations). values_callable stores "pending", not the member name "PENDING".
    return Enum(
        enum_cls,
        name=name,
        native_enum=False,
        create_constraint=True,
        length=20,
        values_callable=lambda e: [m.value for m in e],
    )


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    full_name: Mapped[str] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(255), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[Role] = mapped_column(_enum_column(Role, "user_role"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    vacation_requests: Mapped[list["VacationRequest"]] = relationship(
        back_populates="employee", foreign_keys="VacationRequest.employee_id"
    )


class VacationRequest(Base):
    __tablename__ = "vacation_requests"

    id: Mapped[int] = mapped_column(primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))

    # DATE, not TIMESTAMP: a vacation day is a calendar day, not an instant.
    # Timestamps would drag in time zones and cause off-by-one-day bugs.
    # Both ends are inclusive: 2026-12-20..2026-12-20 is a one-day vacation.
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    notes: Mapped[str | None] = mapped_column(Text)

    status: Mapped[RequestStatus] = mapped_column(
        _enum_column(RequestStatus, "request_status"),
        default=RequestStatus.PENDING,
        server_default=RequestStatus.PENDING.value,
    )
    # Audit of the decision: who decided and when (NULL while pending).
    decided_by_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    employee: Mapped[User] = relationship(
        back_populates="vacation_requests", foreign_keys=[employee_id]
    )
    decided_by: Mapped[User | None] = relationship(foreign_keys=[decided_by_id])

    # Read by VacationRequestOut. Callers must eager-load the relationships
    # (see services) so serializing doesn't fire one extra query per row (N+1).
    @property
    def employee_name(self) -> str:
        return self.employee.full_name

    @property
    def decided_by_name(self) -> str | None:
        return self.decided_by.full_name if self.decided_by else None

    __table_args__ = (
        CheckConstraint("end_date >= start_date", name="end_after_start"),
        # A decided request must record who decided; a pending one must not.
        CheckConstraint(
            "(status = 'pending') = (decided_at IS NULL)",
            name="decided_at_matches_status",
        ),
        Index("ix_vacation_requests_employee_id", "employee_id"),
        Index("ix_vacation_requests_status", "status"),
        # Supports the calendar overlap query (start_date <= :to AND end_date >= :from).
        Index("ix_vacation_requests_dates", "start_date", "end_date"),
    )


class Notification(Base):
    """Written by the RabbitMQ worker when a request is approved or rejected."""

    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    # UNIQUE: a request is decided exactly once, so it gets at most one
    # notification. This makes the worker idempotent: if RabbitMQ redelivers
    # the same message, the second insert is a no-op (ON CONFLICT DO NOTHING).
    vacation_request_id: Mapped[int] = mapped_column(
        ForeignKey("vacation_requests.id", ondelete="CASCADE"), unique=True
    )
    message: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
