"""Tables of the People MOCK. A separate database: not part of the app's schema."""

from sqlalchemy import CheckConstraint, Integer, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class PeopleBase(DeclarativeBase):
    pass


class EmployeeBalance(PeopleBase):
    __tablename__ = "employee_balances"

    employee_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    remaining_days: Mapped[int] = mapped_column(Integer, default=30)

    __table_args__ = (CheckConstraint("remaining_days >= 0", name="nonnegative_balance"),)


class ProcessedDeduction(PeopleBase):
    """One row per applied deduction, written in the same transaction as the balance."""

    __tablename__ = "processed_deductions"

    idempotency_key: Mapped[str] = mapped_column(String(255), primary_key=True)
    employee_id: Mapped[int] = mapped_column(Integer)
    # One vacation is deducted at most once, whatever key is used.
    vacation_request_id: Mapped[int] = mapped_column(Integer, unique=True)
    days: Mapped[int] = mapped_column(Integer)
    remaining_days: Mapped[int] = mapped_column(Integer)

    __table_args__ = (CheckConstraint("days > 0", name="positive_days"),)
