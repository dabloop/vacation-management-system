"""Operator recovery, operational summary and historical reconciliation."""

import json
import threading
from datetime import date, timedelta
from uuid import UUID

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError

from app import people_worker, reconcile_people
from app.db import SessionLocal
from app.errors import ConflictError
from app.models import (
    PeopleDeduction,
    PeopleDeductionRequeue,
    PeopleReconciliation,
    RequestStatus,
    Role,
    VacationRequest,
)
from app.services import people_deductions as service

BASE = "/ops/people-deductions"


@pytest.fixture
def mh(auth_headers, manager):
    return auth_headers(manager)


@pytest.fixture
def failed(make_deduction):
    return make_deduction(
        status="failed",
        attempts=4,
        last_error_code="rejected_http_422",
        last_error="rejected",
        processed_at=func.now(),
    )


def _count(model) -> int:
    with SessionLocal() as s:
        return s.scalar(select(func.count()).select_from(model))


@pytest.fixture
def historical(db, employee) -> VacationRequest:
    """Approved before the outbox existed: no PeopleDeduction row."""
    start = date.today() - timedelta(days=20)
    req = VacationRequest(
        employee_id=employee.id,
        start_date=start,
        end_date=start + timedelta(days=4),
        notes="private medical note",
        status=RequestStatus.APPROVED,
        decided_at=func.now(),
    )
    db.add(req)
    db.commit()
    return req


# ---- Access -----------------------------------------------------------------

@pytest.mark.parametrize(
    "method, path",
    [
        ("GET", BASE),
        ("GET", f"{BASE}/summary"),
        ("GET", f"{BASE}/1"),
        ("POST", f"{BASE}/1/requeue"),
        ("GET", f"{BASE}/reconciliation"),
        ("POST", f"{BASE}/reconciliation/1"),
    ],
)
def test_operators_only(client, auth_headers, employee, method, path):
    assert client.request(method, path).status_code == 401
    assert client.request(method, path, headers=auth_headers(employee)).status_code == 403


# ---- Inspect ----------------------------------------------------------------

def test_list_failed_jobs(client, mh, failed, make_deduction):
    make_deduction()
    body = client.get(f"{BASE}?status=failed", headers=mh).json()
    assert [d["id"] for d in body] == [failed.id]
    assert body[0]["last_error_code"] == "rejected_http_422"
    assert body[0]["employee_name"] == "Eve Employee"
    assert len(client.get(BASE, headers=mh).json()) == 2
    assert client.get(f"{BASE}?status=nope", headers=mh).status_code == 422


def test_summary(client, mh, failed, make_deduction):
    make_deduction(attempts=2, created_at=func.now() - timedelta(hours=1))
    make_deduction()
    people_worker.record_heartbeat()
    body = client.get(f"{BASE}/summary", headers=mh).json()
    assert (body["pending"], body["processing"], body["completed"], body["failed"]) == (2, 0, 0, 1)
    assert 3590 < body["oldest_pending_age_seconds"] < 3700
    assert (body["retrying"], body["max_attempts"]) == (1, 2)
    assert body["worker_last_seen_seconds_ago"] < 30


def test_summary_when_the_worker_never_ran(client, mh):
    body = client.get(f"{BASE}/summary", headers=mh).json()
    assert body["worker_last_seen_seconds_ago"] is None
    assert body["oldest_pending_age_seconds"] is None


# ---- Requeue ----------------------------------------------------------------

def test_requeue_keeps_the_key_and_writes_an_audit_record(client, mh, failed, manager, db):
    res = client.post(f"{BASE}/{failed.id}/requeue", json={"reason": " People fixed it "}, headers=mh)
    assert res.status_code == 200, res.text
    assert (res.json()["status"], res.json()["attempts"]) == ("pending", 0)

    with SessionLocal() as s:
        row = s.get(PeopleDeduction, failed.id)
    assert row.idempotency_key == failed.idempotency_key and row.processed_at is None
    audit = db.scalars(select(PeopleDeductionRequeue)).one()
    assert (audit.operator_id, audit.reason) == (manager.id, "People fixed it")
    assert (audit.previous_error_code, audit.previous_attempts) == ("rejected_http_422", 4)
    assert audit.created_at is not None
    assert people_worker.claim_next_deduction().idempotency_key == failed.idempotency_key

    history = client.get(f"{BASE}/{failed.id}", headers=mh).json()["requeues"]
    assert [(h["operator_name"], h["reason"]) for h in history] == [("Max Manager", "People fixed it")]


@pytest.mark.parametrize("status", ["pending", "completed"])
def test_only_failed_jobs_can_be_requeued(client, mh, make_deduction, status):
    row = make_deduction(status=status, processed_at=func.now() if status == "completed" else None)
    res = client.post(f"{BASE}/{row.id}/requeue", json={"reason": "again"}, headers=mh)
    assert res.status_code == 409 and _count(PeopleDeductionRequeue) == 0


def test_requeue_needs_a_reason_and_an_existing_job(client, mh, failed):
    assert client.post(f"{BASE}/{failed.id}/requeue", json={"reason": "  "}, headers=mh).status_code == 422
    assert client.post(f"{BASE}/999/requeue", json={"reason": "x"}, headers=mh).status_code == 404


@pytest.mark.parametrize("code", ["insufficient_balance", None])  # None: failed before codes existed
def test_confirmed_business_rejection_needs_explicit_acknowledgement(client, mh, make_deduction, code):
    row = make_deduction(status="failed", last_error_code=code)
    url = f"{BASE}/{row.id}/requeue"
    assert client.post(url, json={"reason": "try"}, headers=mh).status_code == 409
    body = {"reason": "HR added days", "acknowledge_business_rejection": True}
    assert client.post(url, json=body, headers=mh).status_code == 200


def test_concurrent_requeues_write_one_audit_record(failed, make_user):
    operators = [make_user(Role.MANAGER) for _ in range(4)]
    results, barrier = [], threading.Barrier(4)

    def go(operator):
        with SessionLocal() as s:
            barrier.wait()
            try:
                service.requeue(s, failed.id, operator, "race")
                results.append("won")
            except ConflictError:
                results.append("lost")

    threads = [threading.Thread(target=go, args=(o,)) for o in operators]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(results) == ["lost", "lost", "lost", "won"]
    assert _count(PeopleDeductionRequeue) == 1


# ---- Integrity --------------------------------------------------------------

@pytest.mark.parametrize(
    "table, column", [("users", "employee_id"), ("vacation_requests", "vacation_request_id")]
)
def test_deleting_the_source_cannot_erase_a_deduction(failed, table, column):
    with pytest.raises(IntegrityError), SessionLocal.begin() as s:
        s.execute(text(f"DELETE FROM {table} WHERE id = :i"), {"i": getattr(failed, column)})
    assert _count(PeopleDeduction) == 1


def test_idempotency_key_is_a_unique_uuid(make_deduction):
    a, b = make_deduction(), make_deduction()
    assert UUID(a.idempotency_key) != UUID(b.idempotency_key)


# ---- Reconciliation ---------------------------------------------------------

def test_report_lists_only_unresolved_history_and_changes_nothing(client, mh, historical, make_deduction):
    make_deduction()
    first = client.get(f"{BASE}/reconciliation", headers=mh).json()
    assert [(r["vacation_request_id"], r["days"]) for r in first["requests"]] == [(historical.id, 5)]
    assert (first["total_requests"], first["total_days"]) == (1, 5)
    assert client.get(f"{BASE}/reconciliation", headers=mh).json()["requests"] == first["requests"]
    assert _count(PeopleDeduction) == 1


def test_cli_report_is_read_only_and_omits_personal_data(historical, capsys):
    reconcile_people.main()
    out = capsys.readouterr().out
    assert json.loads(out)["requests"][0]["vacation_request_id"] == historical.id
    assert "Eve" not in out and "medical" not in out
    assert _count(PeopleDeduction) == 0


def test_already_accounted_resolution_never_deducts(client, mh, historical, manager, db):
    url = f"{BASE}/reconciliation/{historical.id}"
    body = {"resolution": "already_accounted", "evidence": "People export 2026-12"}
    assert client.post(url, json=body, headers=mh).status_code == 201
    record = db.scalars(select(PeopleReconciliation)).one()
    assert (record.operator_id, record.evidence) == (manager.id, "People export 2026-12")
    assert client.get(f"{BASE}/reconciliation", headers=mh).json()["total_requests"] == 0
    flip = {"resolution": "not_accounted", "evidence": "changed my mind"}
    assert client.post(url, json=flip, headers=mh).status_code == 409
    assert _count(PeopleDeduction) == 0


def test_not_accounted_resolution_queues_exactly_one_deduction(client, mh, historical, db):
    url = f"{BASE}/reconciliation/{historical.id}"
    body = {"resolution": "not_accounted", "evidence": "Balance unchanged in People"}
    assert client.post(url, json=body, headers=mh).status_code == 201
    assert client.post(url, json=body, headers=mh).status_code == 409
    row = db.scalars(select(PeopleDeduction)).one()
    assert (row.vacation_request_id, row.days, row.status) == (historical.id, 5, "pending")


def test_only_unaccounted_approved_requests_can_be_resolved(client, mh, failed):
    url, body = f"{BASE}/reconciliation", {"resolution": "not_accounted", "evidence": "x"}
    assert client.post(f"{url}/{failed.vacation_request_id}", json=body, headers=mh).status_code == 409
    assert client.post(f"{url}/999", json=body, headers=mh).status_code == 404
    blank = {**body, "evidence": " "}
    assert client.post(f"{url}/{failed.vacation_request_id}", json=blank, headers=mh).status_code == 422
