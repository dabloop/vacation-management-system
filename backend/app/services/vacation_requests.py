"""Business rules for vacation requests. No HTTP here: plain functions that
take a Session, so they're easy to test and reuse (e.g. from a CLI or worker).
"""

from datetime import date

from sqlalchemy import Select, func, select, update
from sqlalchemy.orm import Session, joinedload

from app.errors import ConflictError, NotFoundError, RuleViolationError
from app.models import PeopleDeduction, RequestStatus, User, VacationRequest
from app.schemas import VacationRequestCreate

# Statuses that "occupy" days. A rejected request frees the dates again.
ACTIVE_STATUSES = (RequestStatus.PENDING, RequestStatus.APPROVED)

MAX_CALENDAR_RANGE_DAYS = 366


def _base_query() -> Select[tuple[VacationRequest]]:
    # joinedload = fetch employee + decider in the same SQL query (LEFT JOINs)
    # instead of 1 query per row later (the N+1 problem).
    return select(VacationRequest).options(
        joinedload(VacationRequest.employee),
        joinedload(VacationRequest.decided_by),
    )


def get_request(db: Session, request_id: int) -> VacationRequest:
    req = db.scalar(_base_query().where(VacationRequest.id == request_id))
    if req is None:
        raise NotFoundError(f"Vacation request {request_id} not found")
    return req


def overlaps(start_col, end_col, range_start: date, range_end: date):
    """Two inclusive ranges [a,b] and [c,d] overlap iff a <= d AND b >= c.

    Easier to reason about via the opposite: they DON'T overlap iff one ends
    before the other starts (b < c OR a > d). Negate that and you get the above.
    """
    return (start_col <= range_end) & (end_col >= range_start)


def create_request(
    db: Session, employee: User, data: VacationRequestCreate, today: date | None = None
) -> VacationRequest:
    # `today` is injectable so tests don't depend on the real clock.
    today = today or date.today()
    if data.start_date < today:
        raise RuleViolationError("Start date cannot be in the past")

    clash = db.scalar(
        select(VacationRequest.id)
        .where(
            VacationRequest.employee_id == employee.id,
            VacationRequest.status.in_(ACTIVE_STATUSES),
            overlaps(VacationRequest.start_date, VacationRequest.end_date, data.start_date, data.end_date),
        )
        .limit(1)
    )
    if clash is not None:
        # Known limitation: two simultaneous submissions could both pass this
        # check (check-then-insert race). A Postgres EXCLUDE constraint on a
        # daterange would close it at the DB level. Acceptable here: it's one
        # employee racing themselves, and a manager would see both requests.
        raise ConflictError("You already have a pending or approved request overlapping these dates")

    req = VacationRequest(
        employee_id=employee.id,
        start_date=data.start_date,
        end_date=data.end_date,
        notes=data.notes,
    )
    db.add(req)
    db.commit()
    return get_request(db, req.id)


def list_for_employee(db: Session, employee_id: int) -> list[VacationRequest]:
    stmt = (
        _base_query()
        .where(VacationRequest.employee_id == employee_id)
        .order_by(VacationRequest.start_date.desc(), VacationRequest.id.desc())
    )
    return list(db.scalars(stmt))


def list_all(db: Session, status: RequestStatus | None = None) -> list[VacationRequest]:
    stmt = _base_query().order_by(VacationRequest.created_at.desc(), VacationRequest.id.desc())
    if status is not None:
        stmt = stmt.where(VacationRequest.status == status)
    return list(db.scalars(stmt))


def decide(
    db: Session, request_id: int, manager: User, new_status: RequestStatus
) -> VacationRequest:
    """Approve or reject a pending request, safely under concurrency.

    The naive version (SELECT, check status in Python, UPDATE) has a race: two
    managers both read 'pending', both pass the check, last write wins, and the
    employee may get two contradicting notifications.

    Instead we make the check part of the write: one atomic, conditional UPDATE.
    Postgres row-locks the row while updating it; the second transaction waits,
    then re-evaluates `status = 'pending'` against the committed row, which is
    now false, so it updates 0 rows. Exactly one decision wins; no explicit
    locks, no SELECT FOR UPDATE needed.
    """
    if new_status not in (RequestStatus.APPROVED, RequestStatus.REJECTED):
        raise RuleViolationError("A decision must be 'approved' or 'rejected'")

    decided_id = db.execute(
        update(VacationRequest)
        .where(VacationRequest.id == request_id, VacationRequest.status == RequestStatus.PENDING)
        .values(status=new_status, decided_by_id=manager.id, decided_at=func.now())
        .returning(VacationRequest.id)
        .execution_options(synchronize_session=False)
    ).scalar_one_or_none()

    if decided_id is None:
        db.rollback()
        existing = get_request(db, request_id)  # raises 404 if it doesn't exist
        raise ConflictError(f"This request was already {existing.status.value}")

    if new_status == RequestStatus.APPROVED:
        # Transactional outbox: the approval and the "deduct these days" job are
        # committed together, so a crash can't leave one without the other.
        # The People worker delivers the job later, with retries.
        request = db.get(VacationRequest, request_id)
        db.add(
            PeopleDeduction(
                vacation_request_id=request.id,
                employee_id=request.employee_id,
                days=request.days,
            )
        )

    db.commit()
    db.expire_all()  # make sure we re-read the updated row, not a stale cached object
    return get_request(db, request_id)


def calendar(db: Session, range_start: date, range_end: date) -> list[VacationRequest]:
    """Approved vacations that touch [range_start, range_end] (inclusive)."""
    if range_end < range_start:
        raise RuleViolationError("'to' must be on or after 'from'")
    if (range_end - range_start).days + 1 > MAX_CALENDAR_RANGE_DAYS:
        raise RuleViolationError(f"Date range is limited to {MAX_CALENDAR_RANGE_DAYS} days")

    stmt = (
        _base_query()
        .where(
            VacationRequest.status == RequestStatus.APPROVED,
            overlaps(VacationRequest.start_date, VacationRequest.end_date, range_start, range_end),
        )
        .order_by(VacationRequest.start_date, VacationRequest.id)
    )
    return list(db.scalars(stmt))
