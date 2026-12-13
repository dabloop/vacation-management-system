"""Calendar: approved requests overlapping the chosen [from, to] range."""

from datetime import date, timedelta

import pytest

from app.models import RequestStatus, VacationRequest

BASE = date.today() + timedelta(days=100)  # far from "today" so nothing is in the past


def day(n: int) -> date:
    return BASE + timedelta(days=n)


@pytest.fixture
def add_request(db, employee, manager):
    def _add(start: int, end: int, status: RequestStatus = RequestStatus.APPROVED) -> int:
        decided = status != RequestStatus.PENDING
        req = VacationRequest(
            employee_id=employee.id,
            start_date=day(start),
            end_date=day(end),
            status=status,
            decided_by_id=manager.id if decided else None,
            decided_at=BASE if decided else None,
        )
        db.add(req)
        db.commit()
        return req.id

    return _add


@pytest.fixture
def calendar(client, manager, auth_headers):
    headers = auth_headers(manager)

    def _get(frm: int, to: int):
        return client.get(f"/calendar?from={day(frm).isoformat()}&to={day(to).isoformat()}", headers=headers)

    return _get


def test_returns_only_overlapping_approved(add_request, calendar):
    inside = add_request(12, 14)
    spans_start = add_request(5, 10)   # ends on the first day of the range
    spans_end = add_request(20, 25)    # starts on the last day of the range
    covers_all = add_request(0, 30)
    add_request(1, 9)                  # ends the day before: excluded
    add_request(21, 22)                # starts the day after: excluded
    add_request(12, 14, RequestStatus.PENDING)   # not approved: excluded
    add_request(12, 14, RequestStatus.REJECTED)  # not approved: excluded

    res = calendar(10, 20)
    assert res.status_code == 200
    assert sorted(r["id"] for r in res.json()) == sorted([inside, spans_start, spans_end, covers_all])


def test_single_day_range(add_request, calendar):
    hit = add_request(5, 5)
    assert [r["id"] for r in calendar(5, 5).json()] == [hit]


def test_sorted_by_start_date(add_request, calendar):
    late, early = add_request(15, 16), add_request(11, 12)
    assert [r["id"] for r in calendar(10, 20).json()] == [early, late]


def test_from_after_to_is_422(calendar):
    assert calendar(10, 5).status_code == 422


def test_range_too_large_is_422(calendar):
    assert calendar(0, 400).status_code == 422


def test_missing_params_is_422(client, manager, auth_headers):
    assert client.get("/calendar", headers=auth_headers(manager)).status_code == 422
