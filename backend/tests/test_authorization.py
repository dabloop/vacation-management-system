"""RBAC: every endpoint enforces the right role (403), not just the UI hiding buttons."""

from datetime import date, timedelta

import pytest

from app.models import Role

FUTURE = (date.today() + timedelta(days=10)).isoformat()


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/requests"),
        ("post", "/requests/1/approve"),
        ("post", "/requests/1/reject"),
        ("get", f"/calendar?from={FUTURE}&to={FUTURE}"),
    ],
)
def test_employee_cannot_use_manager_endpoints(client, employee, auth_headers, method, path):
    res = getattr(client, method)(path, headers=auth_headers(employee))
    assert res.status_code == 403


def test_manager_cannot_submit_requests(client, manager, auth_headers):
    res = client.post(
        "/requests", json={"start_date": FUTURE, "end_date": FUTURE}, headers=auth_headers(manager)
    )
    assert res.status_code == 403


def test_manager_has_no_personal_request_list(client, manager, auth_headers):
    assert client.get("/requests/mine", headers=auth_headers(manager)).status_code == 403


@pytest.mark.parametrize(
    ("method", "path"),
    [("get", "/requests"), ("get", "/requests/mine"), ("post", "/requests"), ("post", "/requests/1/approve")],
)
def test_anonymous_gets_401_not_403(client, method, path):
    assert getattr(client, method)(path).status_code == 401


def test_employee_sees_only_own_requests(client, make_user, auth_headers):
    alice, bob = make_user(Role.EMPLOYEE, "Alice"), make_user(Role.EMPLOYEE, "Bob")
    client.post("/requests", json={"start_date": FUTURE, "end_date": FUTURE}, headers=auth_headers(alice))
    client.post("/requests", json={"start_date": FUTURE, "end_date": FUTURE}, headers=auth_headers(bob))

    mine = client.get("/requests/mine", headers=auth_headers(alice)).json()
    assert [r["employee_name"] for r in mine] == ["Alice"]


def test_employee_cannot_spoof_employee_id(client, make_user, auth_headers):
    alice, bob = make_user(Role.EMPLOYEE, "Alice"), make_user(Role.EMPLOYEE, "Bob")
    res = client.post(
        "/requests",
        json={"start_date": FUTURE, "end_date": FUTURE, "employee_id": bob.id},
        headers=auth_headers(alice),
    )
    assert res.status_code == 201
    assert res.json()["employee_id"] == alice.id  # extra field ignored; identity comes from the token
