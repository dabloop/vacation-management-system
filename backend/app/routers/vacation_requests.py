"""HTTP layer for vacation requests: parse input, check role, call the service,
shape the output. Business rules live in app/services/vacation_requests.py.
"""

from fastapi import APIRouter, BackgroundTasks, Depends, Query, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import require_employee, require_manager
from app.messaging import (
    REQUEST_DECIDED_QUEUE,
    EventPublisher,
    get_publisher,
    publish_safely,
    request_decided_event,
)
from app.models import RequestStatus, User, VacationRequest
from app.schemas import VacationRequestCreate, VacationRequestOut
from app.services import vacation_requests as service

router = APIRouter(prefix="/requests", tags=["vacation requests"])


# ---- Employee ---------------------------------------------------------------

@router.post("", response_model=VacationRequestOut, status_code=status.HTTP_201_CREATED)
def create_request(
    body: VacationRequestCreate,
    user: User = Depends(require_employee),
    db: Session = Depends(get_db),
) -> VacationRequest:
    # employee_id comes from the token, never from the body: an employee
    # can't file a request on someone else's behalf.
    return service.create_request(db, user, body)


@router.get("/mine", response_model=list[VacationRequestOut])
def my_requests(
    user: User = Depends(require_employee), db: Session = Depends(get_db)
) -> list[VacationRequest]:
    return service.list_for_employee(db, user.id)


# ---- Manager ----------------------------------------------------------------

@router.get("", response_model=list[VacationRequestOut])
def all_requests(
    status_filter: RequestStatus | None = Query(default=None, alias="status"),
    _: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> list[VacationRequest]:
    return service.list_all(db, status_filter)


def _decide(
    request_id: int,
    new_status: RequestStatus,
    manager: User,
    db: Session,
    background: BackgroundTasks,
    publisher: EventPublisher,
) -> VacationRequest:
    req = service.decide(db, request_id, manager, new_status)
    # Publish only after the DB commit succeeded, and after the response is
    # sent, so a slow or down broker never slows down or fails the approval.
    background.add_task(publish_safely, publisher, REQUEST_DECIDED_QUEUE, request_decided_event(req))
    return req


# Dedicated action endpoints instead of PATCH {"status": ...}: a decision is a
# state transition with its own rules (only from pending), audit fields and
# side effects (event). Clients can't set arbitrary statuses this way.
@router.post("/{request_id}/approve", response_model=VacationRequestOut)
def approve(
    request_id: int,
    background: BackgroundTasks,
    manager: User = Depends(require_manager),
    db: Session = Depends(get_db),
    publisher: EventPublisher = Depends(get_publisher),
) -> VacationRequest:
    return _decide(request_id, RequestStatus.APPROVED, manager, db, background, publisher)


@router.post("/{request_id}/reject", response_model=VacationRequestOut)
def reject(
    request_id: int,
    background: BackgroundTasks,
    manager: User = Depends(require_manager),
    db: Session = Depends(get_db),
    publisher: EventPublisher = Depends(get_publisher),
) -> VacationRequest:
    return _decide(request_id, RequestStatus.REJECTED, manager, db, background, publisher)
