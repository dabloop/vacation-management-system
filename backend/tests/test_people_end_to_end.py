"""End to end: a manager approves over HTTP, People is down for a while, and the
deduction still lands in People exactly once.

Every other People test exercises one step. This one chains the real pieces:
API endpoint -> outbox row -> worker -> real PeopleClient -> People mock (in process).
"""

from datetime import date, timedelta

import httpx
from sqlalchemy import func, select

from app import people_mock
from app import people_worker as worker
from app.db import SessionLocal
from app.models import PeopleDeduction, VacationRequest
from app.people_client import PeopleClient
from app.people_mock import app as people_app
from app.people_models import EmployeeBalance, ProcessedDeduction


def _deduction_for(request_id: int) -> PeopleDeduction:
    with SessionLocal() as s:
        return s.scalar(select(PeopleDeduction).where(PeopleDeduction.vacation_request_id == request_id))


def _make_due(deduction_id: int) -> None:
    with SessionLocal.begin() as s:
        s.get(PeopleDeduction, deduction_id).next_attempt_at = func.now()


def test_approval_survives_people_outage_and_deducts_exactly_once(
    client, db, employee, manager, auth_headers, people_db, monkeypatch
):
    start = date.today() + timedelta(days=20)
    request = VacationRequest(employee_id=employee.id, start_date=start, end_date=start + timedelta(days=4))
    db.add(request)
    db.commit()

    res = client.post(f"/requests/{request.id}/approve", headers=auth_headers(manager))
    assert res.status_code == 200 and res.json()["status"] == "approved"

    # The approval committed the outbox job with it.
    job_row = _deduction_for(request.id)
    assert job_row.status == "pending" and job_row.days == 5

    people = PeopleClient("http://people.test", transport=httpx.ASGITransport(app=people_app))
    monkeypatch.setattr(people_mock, "service_available", False)  # People is down

    for _ in range(3):
        assert worker.process_deduction(worker.claim_next_deduction(), people) == "retry"
        stored = _deduction_for(request.id)
        assert stored.status == "pending" and stored.last_error_code is not None
        _make_due(stored.id)  # skip the backoff wait

    monkeypatch.setattr(people_mock, "service_available", True)  # People is back
    assert worker.process_deduction(worker.claim_next_deduction(), people) == "completed"
    assert worker.claim_next_deduction() is None  # nothing left to do

    done = _deduction_for(request.id)
    assert done.status == "completed" and done.attempts == 4 and done.processed_at is not None

    # A duplicate delivery with the same idempotency key (e.g. a worker that
    # crashed after People answered) must not deduct a second time.
    people.deduct_days(
        employee_id=employee.id,
        vacation_request_id=request.id,
        days=5,
        idempotency_key=done.idempotency_key,
    )
    with people_db() as s:
        assert s.get(EmployeeBalance, employee.id).remaining_days == people_mock.INITIAL_BALANCE - 5
        assert s.scalar(select(func.count()).select_from(ProcessedDeduction)) == 1
