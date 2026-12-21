"""Pydantic schemas: the API contract (what comes in and goes out over HTTP).

They're deliberately separate from the ORM models, so the API shape can differ
from the table shape (e.g. we never expose password_hash, and we add
employee_name / days computed fields).
"""

from datetime import date, datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

from app.models import DeductionStatus, ReconciliationResolution, RequestStatus, Role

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
    days: int


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    vacation_request_id: int
    message: str
    created_at: datetime
    read_at: datetime | None


# ---- People operations ------------------------------------------------------

# Trimmed first, so a reason made of spaces is rejected.
NonBlankText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class DeductionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    vacation_request_id: int
    employee_id: int
    employee_name: str
    start_date: date
    end_date: date
    days: int
    status: DeductionStatus
    attempts: int
    last_error_code: str | None
    last_error: str | None
    next_attempt_at: datetime
    processed_at: datetime | None
    created_at: datetime


class RequeueOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    operator_name: str
    reason: str
    previous_error_code: str | None
    previous_attempts: int
    created_at: datetime


class DeductionDetailOut(DeductionOut):
    idempotency_key: str
    requeues: list[RequeueOut]


class DeductionSummaryOut(BaseModel):
    pending: int
    processing: int
    completed: int
    failed: int
    oldest_pending_age_seconds: float | None
    retrying: int
    max_attempts: int
    worker_last_seen_seconds_ago: float | None


class RequeueIn(BaseModel):
    reason: NonBlankText
    acknowledge_business_rejection: bool = False


class UnaccountedRequestOut(BaseModel):
    vacation_request_id: int
    employee_id: int
    start_date: date
    end_date: date
    days: int
    decided_at: datetime


class ReconciliationReportOut(BaseModel):
    generated_at: datetime
    total_requests: int
    total_days: int
    requests: list[UnaccountedRequestOut]


class ResolveReconciliationIn(BaseModel):
    resolution: ReconciliationResolution
    evidence: NonBlankText


class ReconciliationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    vacation_request_id: int
    resolution: ReconciliationResolution
    evidence: str
    created_at: datetime
