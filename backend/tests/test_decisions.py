"""Approve / reject workflow, including concurrent decisions."""

import threading
from datetime import date, timedelta

import pytest
from sqlalchemy.exc import IntegrityError

from app import people_worker
from app.db import SessionLocal
from app.errors import ConflictError
from app.messaging import REQUEST_DECIDED_QUEUE
from app.models import PeopleDeduction, RequestStatus, Role, VacationRequest
from app.people_client import PeoplePermanentError
from app.services import vacation_requests as service


@pytest.fixture
def pending_request(db, employee) -> VacationRequest:
    start = date.today() + timedelta(days=10)
    req = VacationRequest(employee_id=employee.id, start_date=start, end_date=start + timedelta(days=2))
    db.add(req)
    db.commit()
    return req


@pytest.mark.parametrize(("action", "expected"), [("approve", "approved"), ("reject", "rejected")])
def test_decision_updates_status_and_audit_fields(client, manager, auth_headers, pending_request, action, expected):
    res = client.post(f"/requests/{pending_request.id}/{action}", headers=auth_headers(manager))
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == expected
    assert body["decided_by_name"] == manager.full_name
    assert body["decided_at"] is not None


def test_decision_publishes_event(client, manager, employee, auth_headers, pending_request, publisher):
    client.post(f"/requests/{pending_request.id}/approve", headers=auth_headers(manager))
    assert len(publisher.events) == 1
    queue, event = publisher.events[0]
    assert queue == REQUEST_DECIDED_QUEUE
    assert event["type"] == "request.decided"
    assert event["request_id"] == pending_request.id
    assert event["employee_id"] == employee.id
    assert event["status"] == "approved"
    assert event["decided_by"] == manager.full_name


@pytest.mark.parametrize("second_action", ["approve", "reject"])
def test_already_decided_request_is_409(client, manager, auth_headers, pending_request, publisher, second_action):
    h = auth_headers(manager)
    client.post(f"/requests/{pending_request.id}/approve", headers=h)
    res = client.post(f"/requests/{pending_request.id}/{second_action}", headers=h)
    assert res.status_code == 409
    assert "already approved" in res.json()["detail"]
    assert len(publisher.events) == 1  # no event for the failed decision


def test_unknown_request_is_404(client, manager, auth_headers):
    assert client.post("/requests/999999/approve", headers=auth_headers(manager)).status_code == 404


def test_broker_down_does_not_fail_the_decision(client, manager, auth_headers, pending_request):
    """DB is the source of truth: a publish failure is logged, the approval stands."""
    from app.main import app
    from app.messaging import get_publisher

    class BrokenPublisher:
        def publish(self, queue, event):
            raise ConnectionError("RabbitMQ is down")

    app.dependency_overrides[get_publisher] = lambda: BrokenPublisher()
    res = client.post(f"/requests/{pending_request.id}/approve", headers=auth_headers(manager))
    assert res.status_code == 200
    assert res.json()["status"] == "approved"


def test_concurrent_decisions_exactly_one_wins(make_user, pending_request):
    """Two managers decide the same request at the same moment, each in its own
    DB connection/transaction. Exactly one must succeed; the other gets a
    ConflictError, and the final row reflects the winner only.

    Repeated several times because races are probabilistic.
    """
    managers = [make_user(Role.MANAGER), make_user(Role.MANAGER)]
    decisions = [RequestStatus.APPROVED, RequestStatus.REJECTED]

    for round_no in range(10):
        if round_no:  # reset to pending for the next round
            with SessionLocal() as s:
                s.query(PeopleDeduction).filter_by(
                    vacation_request_id=pending_request.id
                ).delete()

                s.query(VacationRequest).filter_by(id=pending_request.id).update(
                    {"status": RequestStatus.PENDING, "decided_by_id": None, "decided_at": None}
                )
                s.commit()

        barrier = threading.Barrier(2)  # release both threads at the same instant
        results: list[str] = [""] * 2

        def worker(i: int) -> None:
            with SessionLocal() as session:
                barrier.wait()
                try:
                    service.decide(session, pending_request.id, managers[i], decisions[i])
                    results[i] = "won"
                except ConflictError:
                    results[i] = "conflict"

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert sorted(results) == ["conflict", "won"], f"round {round_no}: {results}"
        winner = results.index("won")
        with SessionLocal() as s:
            final = s.get(VacationRequest, pending_request.id)
            
            assert final.status == decisions[winner]
            assert final.decided_by_id == managers[winner].id
            # Exactly one outbox entry, and only if "approve" won.
            outbox = s.query(PeopleDeduction).filter_by(vacation_request_id=pending_request.id).count()
            assert outbox == (1 if final.status == RequestStatus.APPROVED else 0)



def test_approval_creates_people_deduction(
    client, manager, employee, auth_headers, pending_request, db
):
    res = client.post(
        f"/requests/{pending_request.id}/approve",
        headers=auth_headers(manager),
    )

    assert res.status_code == 200

    deduction = db.query(PeopleDeduction).filter_by(
        vacation_request_id=pending_request.id
    ).one()

    assert deduction.employee_id == employee.id
    assert deduction.days == 3
    assert deduction.status == "pending"
    assert deduction.attempts == 0


def test_rejection_creates_no_deduction(client, manager, auth_headers, pending_request, db):
    res = client.post(f"/requests/{pending_request.id}/reject", headers=auth_headers(manager))
    assert res.status_code == 200
    assert db.query(PeopleDeduction).count() == 0


def test_approval_rolls_back_if_the_outbox_insert_fails(manager, pending_request, db):
    """Approval and outbox entry share one transaction: both or neither."""
    # A row that is already there makes the insert hit the UNIQUE constraint.
    db.add(PeopleDeduction(vacation_request_id=pending_request.id, employee_id=pending_request.employee_id, days=1))
    db.commit()
    with SessionLocal() as s, pytest.raises(IntegrityError):
        service.decide(s, pending_request.id, manager, RequestStatus.APPROVED)
    with SessionLocal() as s:
        assert s.get(VacationRequest, pending_request.id).status == RequestStatus.PENDING


def test_people_rejection_never_changes_the_approval(client, manager, auth_headers, pending_request):
    class Rejecting:
        def deduct_days(self, **_):
            raise PeoplePermanentError("insufficient_balance", "rejected")

    client.post(f"/requests/{pending_request.id}/approve", headers=auth_headers(manager))
    assert people_worker.process_deduction(people_worker.claim_next_deduction(), Rejecting()) == "failed"
    with SessionLocal() as s:
        assert s.get(VacationRequest, pending_request.id).status == RequestStatus.APPROVED
