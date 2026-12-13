from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import require_manager
from app.models import User, VacationRequest
from app.schemas import VacationRequestOut
from app.services import vacation_requests as service

router = APIRouter(prefix="/calendar", tags=["calendar"])


@router.get("", response_model=list[VacationRequestOut])
def vacation_calendar(
    # `from` is a Python keyword, so the parameter is named from_date and
    # exposed as ?from=... via alias.
    from_date: date = Query(alias="from"),
    to_date: date = Query(alias="to"),
    _: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> list[VacationRequest]:
    """Approved vacations overlapping [from, to] (both inclusive)."""
    return service.calendar(db, from_date, to_date)
