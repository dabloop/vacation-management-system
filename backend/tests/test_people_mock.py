"""The People mock is also the executable version of the contract we assume."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select
from sqlalchemy.exc import IntegrityError

from app.people_mock import app
from app.people_models import EmployeeBalance, ProcessedDeduction

BODY = {"employee_id": 1, "vacation_request_id": 10, "days": 5}


@pytest.fixture
def people(people_db):
    with TestClient(app) as client:
        yield client
        client.post("/admin/availability", json={"available": True})


def _post(people, key="k1", **overrides):
    return people.post("/deductions", json={**BODY, **overrides}, headers={"Idempotency-Key": key})


def test_repeated_key_deducts_once(people):
    assert _post(people).json()["duplicate"] is False
    again = _post(people).json()
    assert again["duplicate"] is True and again["remaining_days"] == 25
    assert people.get("/balances/1").json()["remaining_days"] == 25


def test_reused_key_with_other_data_conflicts(people):
    _post(people)
    res = _post(people, days=6)
    assert res.status_code == 409 and res.json()["detail"]["code"] == "idempotency_conflict"


def test_same_request_under_a_new_key_is_not_deducted_twice(people):
    _post(people)
    res = _post(people, key="k2")
    assert res.status_code == 409 and res.json()["detail"]["code"] == "already_deducted"
    assert people.get("/balances/1").json()["remaining_days"] == 25


def test_a_rejection_is_not_remembered_under_the_key(people, people_db):
    """Otherwise a requeue with the same key could never succeed after a top-up."""
    assert _post(people, days=31).json()["detail"]["code"] == "insufficient_balance"
    with people_db.begin() as s:
        s.merge(EmployeeBalance(employee_id=1, remaining_days=40))
    assert _post(people, days=31).status_code == 200


def test_key_and_balance_are_written_atomically(people, people_db):
    """Fail the second write (the key) at flush time: the first (balance) must roll back."""

    def crash(*_args):
        raise RuntimeError("crash between the two writes")

    event.listen(ProcessedDeduction, "before_insert", crash)
    try:
        with pytest.raises(RuntimeError, match="between"):
            _post(people)
    finally:
        event.remove(ProcessedDeduction, "before_insert", crash)
    with people_db() as s:
        assert s.scalar(select(func.count()).select_from(EmployeeBalance)) == 0
    assert _post(people).json()["remaining_days"] == 25


def test_balance_can_never_go_negative(people_db):
    with pytest.raises(IntegrityError), people_db.begin() as s:
        s.add(EmployeeBalance(employee_id=1, remaining_days=-1))


def test_unavailable_returns_503(people):
    people.post("/admin/availability", json={"available": False})
    assert _post(people).status_code == 503


def test_mock_refuses_to_start_in_production(people_db, monkeypatch):
    monkeypatch.setenv("ENVIRONMENT", "production")
    with pytest.raises(RuntimeError, match="local development only"), TestClient(app):
        pass
