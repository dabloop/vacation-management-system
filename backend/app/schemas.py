"""Pydantic schemas: the API contract (what comes in and goes out over HTTP).

They're deliberately separate from the ORM models, so the API shape can differ
from the table shape (e.g. we never expose password_hash, and we add
employee_name / days computed fields).
"""

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator, model_validator

from app.models import RequestStatus, Role

NOTES_MAX_LENGTH = 500


class LoginIn(BaseModel):
    email: str = Field(min_length=3, max_length=255)
    password: str = Field(min_length=1, max_length=128)

    @field_validator("email")
    @classmethod
    def normalize_email(cls, v: str) -> str:
        return v.strip().lower()


class UserOut(BaseModel):
    # from_attributes=True lets Pydantic read from ORM objects (user.full_name),
    # not just dicts.
    model_config = ConfigDict(from_attributes=True)

    id: int
    full_name: str
    email: str
    role: Role


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class VacationRequestCreate(BaseModel):
    start_date: date
    end_date: date
    notes: str | None = Field(default=None, max_length=NOTES_MAX_LENGTH)

    @field_validator("notes")
    @classmethod
    def blank_notes_to_none(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        return v or None

    # Pure input-shape check: belongs here (422 before any DB work).
    # Rules that depend on "today" or on existing data live in the service.
    @model_validator(mode="after")
    def end_not_before_start(self) -> "VacationRequestCreate":
        if self.end_date < self.start_date:
            raise ValueError("end_date must be on or after start_date")
        return self


class VacationRequestOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    employee_id: int
    employee_name: str
    start_date: date
    end_date: date
    notes: str | None
    status: RequestStatus
    decided_by_name: str | None
    decided_at: datetime | None
    created_at: datetime

    @computed_field  # type: ignore[prop-decorator]
    @property
    def days(self) -> int:
        """Calendar days, inclusive of both ends (weekends/holidays not excluded)."""
        return (self.end_date - self.start_date).days + 1


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    vacation_request_id: int
    message: str
    created_at: datetime
    read_at: datetime | None
