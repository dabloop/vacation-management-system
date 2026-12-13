"""Notification worker logic (the message handler), without a live broker."""

from datetime import date, timedelta

from sqlalchemy import func, select

from app.models import Notification, VacationRequest
from app.worker import handle_request_decided


def _event(req: VacationRequest, status: str = "approved") -> dict:
    return {
        "type": "request.decided",
        "request_id": req.id,
        "employee_id": req.employee_id,
        "status": status,
        "start_date": req.start_date.isoformat(),
        "end_date": req.end_date.isoformat(),
        "decided_by": "Max Manager",
    }


def _request(db, employee) -> VacationRequest:
    start = date.today() + timedelta(days=5)
    req = VacationRequest(employee_id=employee.id, start_date=start, end_date=start)
    db.add(req)
    db.commit()
    return req


def test_creates_notification_for_employee(db, employee):
    req = _request(db, employee)
    assert handle_request_decided(db, _event(req)) is True

    note = db.scalar(select(Notification))
    assert note.user_id == employee.id
    assert note.vacation_request_id == req.id
    assert "approved by Max Manager" in note.message


def test_redelivered_message_is_idempotent(db, employee):
    """At-least-once delivery: the same message twice must not create two notifications."""
    req = _request(db, employee)
    assert handle_request_decided(db, _event(req)) is True
    assert handle_request_decided(db, _event(req)) is False
    assert db.scalar(select(func.count()).select_from(Notification)) == 1


def test_notifications_endpoint_returns_own_and_marks_read(client, db, employee, manager, auth_headers):
    req = _request(db, employee)
    handle_request_decided(db, _event(req))

    eh = auth_headers(employee)
    notes = client.get("/notifications", headers=eh).json()
    assert len(notes) == 1 and notes[0]["read_at"] is None
    assert client.get("/notifications", headers=auth_headers(manager)).json() == []

    assert client.post("/notifications/read-all", headers=eh).status_code == 204
    assert client.get("/notifications", headers=eh).json()[0]["read_at"] is not None
