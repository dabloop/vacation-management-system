"""Mock People service: LOCAL DEVELOPMENT AND TESTS ONLY.

It stands in for the company's real People system, which owns vacation balances,
and shows the contract the worker relies on (docs/PEOPLE_INTEGRATION.md):
- same Idempotency-Key + same data: return the first result, deduct nothing;
- same key + different data: 409 idempotency_conflict;
- a rejection isn't stored under the key, so the same key can succeed later.

It has no authentication, so it refuses to start with ENVIRONMENT=production.
"""

import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from threading import Lock
from typing import Any

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.people_database import SessionLocal, engine
from app.people_models import EmployeeBalance, PeopleBase, ProcessedDeduction

INITIAL_BALANCE = 30


@asynccontextmanager
async def _lifespan(_: FastAPI) -> AsyncIterator[None]:
    if os.getenv("ENVIRONMENT") == "production":
        raise RuntimeError("The People mock is for local development only")
    PeopleBase.metadata.create_all(bind=engine)
    yield


app = FastAPI(title="Mock People API", lifespan=_lifespan)

# Serializes deductions: SQLite has no SELECT ... FOR UPDATE, and the mock runs
# as a single process.
lock = Lock()

# Lets us simulate People being unavailable.
service_available = True


class DeductionRequest(BaseModel):
    employee_id: int
    vacation_request_id: int
    days: int = Field(gt=0)


class AvailabilityRequest(BaseModel):
    available: bool


def _reject(code: str, message: str) -> HTTPException:
    return HTTPException(status_code=409, detail={"code": code, "message": message})


def _result(item: ProcessedDeduction, duplicate: bool) -> dict[str, Any]:
    return {
        "employee_id": item.employee_id,
        "vacation_request_id": item.vacation_request_id,
        "days": item.days,
        "remaining_days": item.remaining_days,
        "duplicate": duplicate,
    }


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/deductions")
def create_deduction(
    request: DeductionRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
):
    if not idempotency_key:
        raise HTTPException(status_code=400, detail="Missing Idempotency-Key")

    with lock:
        if not service_available:
            raise HTTPException(status_code=503, detail="People service is temporarily unavailable")

        # One transaction: the new balance and the key are saved together or not at all.
        with SessionLocal.begin() as db:
            previous = db.get(ProcessedDeduction, idempotency_key)
            if previous:
                if (previous.employee_id, previous.vacation_request_id, previous.days) != (
                    request.employee_id,
                    request.vacation_request_id,
                    request.days,
                ):
                    raise _reject("idempotency_conflict", "Idempotency key reused with different data")
                return _result(previous, duplicate=True)

            if db.scalar(
                select(ProcessedDeduction).where(
                    ProcessedDeduction.vacation_request_id == request.vacation_request_id
                )
            ):
                raise _reject("already_deducted", "Already deducted under another idempotency key")

            balance = db.get(EmployeeBalance, request.employee_id)
            if balance is None:
                balance = EmployeeBalance(employee_id=request.employee_id, remaining_days=INITIAL_BALANCE)
                db.add(balance)
            if request.days > balance.remaining_days:
                raise _reject("insufficient_balance", "Insufficient vacation balance")

            balance.remaining_days -= request.days
            processed = ProcessedDeduction(
                idempotency_key=idempotency_key,
                remaining_days=balance.remaining_days,
                **request.model_dump(),
            )
            db.add(processed)
            return _result(processed, duplicate=False)


@app.post("/admin/availability")
def set_availability(request: AvailabilityRequest):
    global service_available
    with lock:
        service_available = request.available
    return {"available": service_available}


@app.get("/deductions")
def list_deductions():
    with SessionLocal() as db:
        return [
            {
                "employee_id": item.employee_id,
                "vacation_request_id": item.vacation_request_id,
                "days": item.days,
                "remaining_days": item.remaining_days,
            }
            for item in db.scalars(select(ProcessedDeduction))
        ]


@app.get("/balances/{employee_id}")
def get_balance(employee_id: int):
    with SessionLocal() as db:
        balance = db.get(EmployeeBalance, employee_id)
        return {
            "employee_id": employee_id,
            "remaining_days": balance.remaining_days if balance else INITIAL_BALANCE,
        }
