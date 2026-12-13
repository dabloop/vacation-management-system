"""Creating and listing vacation requests: validation and business rules."""

from datetime import date, timedelta

import pytest

from app.errors import RuleViolationError
from app.models import RequestStatus
from app.schemas import VacationRequestCreate
from app.services import vacation_requests as service


def d(offset: int) -> str:
    return (date.today() + timedelta(days=offset)).isoformat()


@pytest.fixture
def submit(client, employee, auth_headers):
    headers = auth_headers(employee)

    def _submit(start: str, end: str, notes: str | None = None):
        return client.post("/requests", json={"start_date": start, "end_date": end, "notes": notes}, headers=headers)

    return _submit


def test_create_request_is_pending(submit, employee):
    res = submit(d(10), d(14), "Beach")
    assert res.status_code == 201
    body = res.json()
    assert body["status"] == "pending"
    assert body["employee_name"] == employee.full_name
    assert body["days"] == 5  # inclusive of both ends
    assert body["notes"] == "Beach"
    assert body["decided_at"] is None and body["decided_by_name"] is None


def test_single_day_request(submit):
    res = submit(d(3), d(3))
    assert res.status_code == 201
    assert res.json()["days"] == 1


def test_start_today_is_allowed(submit):
    assert submit(d(0), d(1)).status_code == 201


def test_start_in_past_is_rejected(submit):
    res = submit(d(-1), d(2))
    assert res.status_code == 422
    assert "past" in res.json()["detail"]


def test_end_before_start_is_rejected(submit):
    assert submit(d(5), d(4)).status_code == 422


def test_invalid_date_format_is_rejected(submit):
    assert submit("2026-13-45", d(4)).status_code == 422


def test_notes_too_long_is_rejected(submit):
    assert submit(d(1), d(2), "x" * 501).status_code == 422


def test_blank_notes_become_null(submit):
    assert submit(d(1), d(2), "   ").json()["notes"] is None


@pytest.mark.parametrize(
    ("start", "end"),
    [
        (8, 12),   # overlaps the start
        (12, 18),  # overlaps the end
        (11, 13),  # fully inside
        (5, 20),   # fully covers
        (10, 15),  # identical
        (15, 15),  # touches last day (inclusive ranges)
    ],
)
def test_overlapping_active_request_is_rejected(submit, start, end):
    assert submit(d(10), d(15)).status_code == 201
    res = submit(d(start), d(end))
    assert res.status_code == 409


def test_adjacent_request_is_allowed(submit):
    assert submit(d(10), d(15)).status_code == 201
    assert submit(d(16), d(18)).status_code == 201  # starts the day after
    assert submit(d(7), d(9)).status_code == 201    # ends the day before


def test_overlap_with_rejected_request_is_allowed(submit, client, manager, auth_headers):
    first = submit(d(10), d(15)).json()
    client.post(f"/requests/{first['id']}/reject", headers=auth_headers(manager))
    assert submit(d(10), d(15)).status_code == 201


def test_overlap_check_is_per_employee(client, make_user, auth_headers):
    from app.models import Role

    a, b = make_user(Role.EMPLOYEE), make_user(Role.EMPLOYEE)
    body = {"start_date": d(10), "end_date": d(15)}
    assert client.post("/requests", json=body, headers=auth_headers(a)).status_code == 201
    assert client.post("/requests", json=body, headers=auth_headers(b)).status_code == 201


def test_my_requests_newest_start_first(submit, client, employee, auth_headers):
    submit(d(5), d(5))
    submit(d(30), d(31))
    submit(d(10), d(12))
    starts = [r["start_date"] for r in client.get("/requests/mine", headers=auth_headers(employee)).json()]
    assert starts == [d(30), d(10), d(5)]


def test_manager_lists_all_and_filters_by_status(client, make_user, manager, auth_headers):
    from app.models import Role

    e1, e2 = make_user(Role.EMPLOYEE), make_user(Role.EMPLOYEE)
    r1 = client.post("/requests", json={"start_date": d(1), "end_date": d(2)}, headers=auth_headers(e1)).json()
    client.post("/requests", json={"start_date": d(3), "end_date": d(4)}, headers=auth_headers(e2))
    client.post(f"/requests/{r1['id']}/approve", headers=auth_headers(manager))

    mh = auth_headers(manager)
    assert len(client.get("/requests", headers=mh).json()) == 2
    pending = client.get("/requests?status=pending", headers=mh).json()
    assert [r["employee_id"] for r in pending] == [e2.id]
    assert client.get("/requests?status=bogus", headers=mh).status_code == 422


def test_service_uses_injected_today(db, employee):
    """The rule is testable without freezing the clock: `today` is a parameter."""
    data = VacationRequestCreate(start_date=date(2030, 1, 1), end_date=date(2030, 1, 2))
    with pytest.raises(RuleViolationError):
        service.create_request(db, employee, data, today=date(2030, 1, 2))
    req = service.create_request(db, employee, data, today=date(2030, 1, 1))
    assert req.status == RequestStatus.PENDING
