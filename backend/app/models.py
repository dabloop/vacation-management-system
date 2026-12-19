"""ORM models: the Python view of the database tables.

Validation lives in two layers on purpose:
- Pydantic schemas (API layer) give friendly 422 errors to clients.
- DB constraints (here) guarantee integrity no matter which code path writes
  (a bug, a script, a manual SQL fix). The DB is the last line of defense.
"""

import enum
from datetime import date, datetime
from uuid import uuid4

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
    text,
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

    @property
    def days(self) -> int:
        """Calendar days, inclusive of both ends (weekends/holidays not excluded)."""
        return (self.end_date - self.start_date).days + 1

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


class DeductionStatus(str, enum.Enum):
    PENDING = "pending"  # waiting for next_attempt_at
    PROCESSING = "processing"  # a worker holds the lease
    COMPLETED = "completed"  # People confirmed it
    FAILED = "failed"  # People rejected it; an operator must act


class PeopleDeduction(Base):
    """Transactional outbox: "People must deduct these days".

    Inserted in the same transaction as the approval, so neither can exist
    without the other. app/people_worker.py delivers the rows.
    """

    __tablename__ = "people_deductions"

    id: Mapped[int] = mapped_column(primary_key=True)

    # RESTRICT, not CASCADE: this is a record of changes made in another system.
    # Deleting a user or request must not silently erase it.
    vacation_request_id: Mapped[int] = mapped_column(
        ForeignKey("vacation_requests.id", ondelete="RESTRICT"), unique=True
    )
    employee_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)
    days: Mapped[int]

    # Created once with the row and sent on EVERY attempt, including after a
    # manual requeue. People uses it to recognize a repeated request.
    idempotency_key: Mapped[str] = mapped_column(
        String(64), unique=True, default=lambda: str(uuid4())
    )

    status: Mapped[DeductionStatus] = mapped_column(
        _enum_column(DeductionStatus, "valid_deduction_status"),
        default=DeductionStatus.PENDING,
        server_default=DeductionStatus.PENDING.value,
    )
    attempts: Mapped[int] = mapped_column(default=0, server_default="0")
    last_error_code: Mapped[str | None] = mapped_column(String(50))
    last_error: Mapped[str | None] = mapped_column(Text)
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    # When the job reached 'completed' or 'failed'.
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    # The lease: who is working on this row, and until when others stay away.
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    locked_by: Mapped[str | None] = mapped_column(String(36))

    employee: Mapped[User] = relationship()
    vacation_request: Mapped[VacationRequest] = relationship()
    requeues: Mapped[list["PeopleDeductionRequeue"]] = relationship(
        order_by="PeopleDeductionRequeue.id", viewonly=True
    )

    @property
    def employee_name(self) -> str:
        return self.employee.full_name

    @property
    def start_date(self) -> date:
        return self.vacation_request.start_date

    @property
    def end_date(self) -> date:
        return self.vacation_request.end_date

    __table_args__ = (
        CheckConstraint("days > 0", name="positive_deduction_days"),
        CheckConstraint("attempts >= 0", name="nonnegative_deduction_attempts"),
        # 'processing' without a lease could never be reclaimed: a stranded job.
        CheckConstraint(
            "(status = 'processing') = (locked_until IS NOT NULL) AND (status = 'processing') = (locked_by IS NOT NULL)",
            name="lease_matches_status",
        ),
        CheckConstraint(
            "status <> 'completed' OR processed_at IS NOT NULL", name="completed_has_processed_at"
        ),
        # Partial indexes: only open jobs, so they stay small as history grows.
        Index(
            "ix_people_deductions_due",
            "next_attempt_at",
            "id",
            postgresql_where=text("status = 'pending'"),
        ),
        Index(
            "ix_people_deductions_leases",
            "locked_until",
            postgresql_where=text("status = 'processing'"),
        ),
    )


class PeopleDeductionRequeue(Base):
    """Audit record: an operator sent a failed deduction back to the worker."""

    __tablename__ = "people_deduction_requeues"

    id: Mapped[int] = mapped_column(primary_key=True)
    deduction_id: Mapped[int] = mapped_column(
        ForeignKey("people_deductions.id", ondelete="RESTRICT"), index=True
    )
    operator_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    reason: Mapped[str] = mapped_column(Text)
    previous_error_code: Mapped[str | None] = mapped_column(String(50))
    previous_error: Mapped[str | None] = mapped_column(Text)
    previous_attempts: Mapped[int]
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    operator: Mapped[User] = relationship()

    @property
    def operator_name(self) -> str:
        return self.operator.full_name

    __table_args__ = (CheckConstraint("trim(reason) <> ''", name="reason_not_blank"),)


class ReconciliationResolution(str, enum.Enum):
    ALREADY_ACCOUNTED = "already_accounted"  # People has these days: nothing to do
    NOT_ACCOUNTED = "not_accounted"  # People doesn't: an outbox entry was created


class PeopleReconciliation(Base):
    """What an operator verified about a vacation approved before the outbox existed."""

    __tablename__ = "people_reconciliations"

    id: Mapped[int] = mapped_column(primary_key=True)
    vacation_request_id: Mapped[int] = mapped_column(
        ForeignKey("vacation_requests.id", ondelete="RESTRICT"), unique=True
    )
    operator_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    resolution: Mapped[ReconciliationResolution] = mapped_column(
        _enum_column(ReconciliationResolution, "reconciliation_resolution")
    )
    evidence: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    __table_args__ = (CheckConstraint("trim(evidence) <> ''", name="evidence_not_blank"),)


class WorkerHeartbeat(Base):
    """Last sign of life per background worker, whichever instance it came from."""

    __tablename__ = "worker_heartbeats"

    worker_name: Mapped[str] = mapped_column(String(50), primary_key=True)
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
