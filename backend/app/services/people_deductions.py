"""Operator actions on People deductions: inspect, requeue, reconcile history.

Nothing here talks to People. It only changes outbox rows; the worker delivers.
"""

import logging
from datetime import datetime
from typing import Any

from sqlalchemy import Select, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload, selectinload

from app.errors import ConflictError, NotFoundError
from app.models import (
    DeductionStatus,
    PeopleDeduction,
    PeopleDeductionRequeue,
    PeopleReconciliation,
    ReconciliationResolution,
    RequestStatus,
    User,
    VacationRequest,
    WorkerHeartbeat,
)
from app.observability import log_event
from app.people_client import BUSINESS_REJECTION_CODES
from app.people_worker import WORKER_NAME

log = logging.getLogger("people_ops")


# ---- Inspect ----------------------------------------------------------------

def list_deductions(
    db: Session, status: DeductionStatus | None = None, limit: int = 100
) -> list[PeopleDeduction]:
    stmt = (
        select(PeopleDeduction)
        .options(joinedload(PeopleDeduction.employee), joinedload(PeopleDeduction.vacation_request))
        .order_by(PeopleDeduction.id.desc())
        .limit(limit)
    )
    if status is not None:
        stmt = stmt.where(PeopleDeduction.status == status)
    return list(db.scalars(stmt))


def get_deduction(db: Session, deduction_id: int) -> PeopleDeduction:
    row = db.scalar(
        select(PeopleDeduction)
        .where(PeopleDeduction.id == deduction_id)
        .options(
            joinedload(PeopleDeduction.employee),
            joinedload(PeopleDeduction.vacation_request),
            selectinload(PeopleDeduction.requeues).joinedload(PeopleDeductionRequeue.operator),
        )
    )
    if row is None:
        raise NotFoundError(f"Deduction {deduction_id} not found")
    return row


def _age_seconds(column):
    return func.extract("epoch", func.now() - column)


def summary(db: Session) -> dict[str, Any]:
    counts = dict(
        db.execute(select(PeopleDeduction.status, func.count()).group_by(PeopleDeduction.status)).all()
    )
    waiting = db.execute(
        select(
            _age_seconds(func.min(PeopleDeduction.created_at)),
            func.count().filter(PeopleDeduction.attempts > 0),
            func.coalesce(func.max(PeopleDeduction.attempts), 0),
        ).where(PeopleDeduction.status == DeductionStatus.PENDING)
    ).one()
    last_seen = db.scalar(
        select(_age_seconds(WorkerHeartbeat.last_seen_at)).where(WorkerHeartbeat.worker_name == WORKER_NAME)
    )
    return {
        **{status.value: counts.get(status, 0) for status in DeductionStatus},
        "oldest_pending_age_seconds": waiting[0],
        "retrying": waiting[1],
        "max_attempts": waiting[2],
        "worker_last_seen_seconds_ago": last_seen,
    }


# ---- Requeue ----------------------------------------------------------------

def requeue(
    db: Session,
    deduction_id: int,
    operator: User,
    reason: str,
    acknowledge_business_rejection: bool = False,
) -> PeopleDeduction:
    """Send a failed job back to the worker, with an audit record.

    The idempotency key never changes. If an earlier attempt did go through
    after all, People recognizes the key and the days aren't deducted twice.
    """
    # Row lock: a second operator waits here, then sees status 'pending'.
    row = db.scalar(select(PeopleDeduction).where(PeopleDeduction.id == deduction_id).with_for_update())
    if row is None:
        raise NotFoundError(f"Deduction {deduction_id} not found")
    if row.status != DeductionStatus.FAILED:
        raise ConflictError(f"Only failed deductions can be requeued (this one is {row.status.value})")
    # No code = failed before codes were recorded: assume it was a real rejection.
    confirmed = row.last_error_code is None or row.last_error_code in BUSINESS_REJECTION_CODES
    if confirmed and not acknowledge_business_rejection:
        raise ConflictError(
            f"People rejected this deduction ({row.last_error_code or 'reason not recorded'}). Fix the cause in People first, "
            "then confirm the requeue explicitly"
        )

    previous_code = row.last_error_code
    db.add(
        PeopleDeductionRequeue(
            deduction_id=row.id,
            operator_id=operator.id,
            reason=reason,
            previous_error_code=row.last_error_code,
            previous_error=row.last_error,
            previous_attempts=row.attempts,
        )
    )
    row.status = DeductionStatus.PENDING
    row.attempts = 0  # restart the backoff; the old count is in the audit record
    row.next_attempt_at = func.now()
    row.processed_at = None
    row.last_error_code = row.last_error = None
    db.commit()
    log_event(
        log, logging.WARNING, "manual_requeue",
        deduction_id=deduction_id, operator_id=operator.id, previous_error_code=previous_code,
    )
    db.expire_all()
    return get_deduction(db, deduction_id)


# ---- Historical reconciliation ----------------------------------------------

def _unaccounted_requests() -> Select[tuple[VacationRequest]]:
    """Approved requests with neither an outbox entry nor a recorded resolution."""
    return (
        select(VacationRequest)
        .outerjoin(PeopleDeduction, PeopleDeduction.vacation_request_id == VacationRequest.id)
        .outerjoin(PeopleReconciliation, PeopleReconciliation.vacation_request_id == VacationRequest.id)
        .where(
            VacationRequest.status == RequestStatus.APPROVED,
            PeopleDeduction.id.is_(None),
            PeopleReconciliation.id.is_(None),
        )
        .order_by(VacationRequest.id)
    )


def reconciliation_report(db: Session) -> dict[str, Any]:
    """Read-only, so it can run any number of times. Ids and dates only: no names or notes."""
    rows = list(db.scalars(_unaccounted_requests()))
    generated_at: datetime = db.scalar(select(func.now()))
    return {
        "generated_at": generated_at,
        "total_requests": len(rows),
        "total_days": sum(r.days for r in rows),
        "requests": [
            {
                "vacation_request_id": r.id,
                "employee_id": r.employee_id,
                "start_date": r.start_date,
                "end_date": r.end_date,
                "days": r.days,
                "decided_at": r.decided_at,
            }
            for r in rows
        ],
    }


def resolve_reconciliation(
    db: Session,
    vacation_request_id: int,
    operator: User,
    resolution: ReconciliationResolution,
    evidence: str,
) -> PeopleReconciliation:
    """Record what an operator VERIFIED in People about one old request.

    This is the only way an old request gets an outbox entry: one at a time,
    by a named person, with evidence that People hasn't counted the days yet.
    """
    request = db.get(VacationRequest, vacation_request_id)
    if request is None:
        raise NotFoundError(f"Vacation request {vacation_request_id} not found")
    if db.scalar(_unaccounted_requests().where(VacationRequest.id == vacation_request_id)) is None:
        raise ConflictError("This request doesn't need reconciliation, or was already resolved")

    record = PeopleReconciliation(
        vacation_request_id=request.id,
        operator_id=operator.id,
        resolution=resolution,
        evidence=evidence,
    )
    db.add(record)
    if resolution == ReconciliationResolution.NOT_ACCOUNTED:
        db.add(
            PeopleDeduction(
                vacation_request_id=request.id, employee_id=request.employee_id, days=request.days
            )
        )
    try:
        db.commit()
    except IntegrityError:  # two operators at once: UNIQUE(vacation_request_id) lets one win
        db.rollback()
        raise ConflictError("This request was already resolved") from None
    log_event(
        log, logging.WARNING, "reconciliation_resolved",
        vacation_request_id=vacation_request_id, operator_id=operator.id, resolution=resolution.value,
    )
    return record
