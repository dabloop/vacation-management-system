"""Operations endpoints for the People integration. Managers act as operators."""

from typing import Any

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import require_manager
from app.models import DeductionStatus, PeopleDeduction, PeopleReconciliation, User
from app.schemas import (
    DeductionDetailOut,
    DeductionOut,
    DeductionSummaryOut,
    ReconciliationOut,
    ReconciliationReportOut,
    RequeueIn,
    ResolveReconciliationIn,
)
from app.services import people_deductions as service

router = APIRouter(prefix="/ops/people-deductions", tags=["people operations"])


@router.get("", response_model=list[DeductionOut])
def list_deductions(
    status_filter: DeductionStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=100, ge=1, le=500),
    _: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> list[PeopleDeduction]:
    return service.list_deductions(db, status_filter, limit)


@router.get("/summary", response_model=DeductionSummaryOut)
def summary(_: User = Depends(require_manager), db: Session = Depends(get_db)) -> dict[str, Any]:
    return service.summary(db)


@router.get("/reconciliation", response_model=ReconciliationReportOut)
def reconciliation_report(
    _: User = Depends(require_manager), db: Session = Depends(get_db)
) -> dict[str, Any]:
    return service.reconciliation_report(db)


@router.post(
    "/reconciliation/{vacation_request_id}",
    response_model=ReconciliationOut,
    status_code=status.HTTP_201_CREATED,
)
def resolve_reconciliation(
    vacation_request_id: int,
    body: ResolveReconciliationIn,
    operator: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> PeopleReconciliation:
    return service.resolve_reconciliation(db, vacation_request_id, operator, body.resolution, body.evidence)


@router.get("/{deduction_id}", response_model=DeductionDetailOut)
def get_deduction(
    deduction_id: int, _: User = Depends(require_manager), db: Session = Depends(get_db)
) -> PeopleDeduction:
    return service.get_deduction(db, deduction_id)


@router.post("/{deduction_id}/requeue", response_model=DeductionOut)
def requeue(
    deduction_id: int,
    body: RequeueIn,
    operator: User = Depends(require_manager),
    db: Session = Depends(get_db),
) -> PeopleDeduction:
    return service.requeue(db, deduction_id, operator, body.reason, body.acknowledge_business_rejection)
