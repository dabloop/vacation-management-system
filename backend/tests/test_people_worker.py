"""People deduction worker: leases, retries, fencing, crash recovery, shutdown."""

import logging
import random
import signal
import threading
import time
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import func, select, text, update
from sqlalchemy.exc import IntegrityError, OperationalError

from app import people_worker as worker
from app.db import SessionLocal
from app.models import PeopleDeduction, WorkerHeartbeat
from app.people_client import (
    PeopleClient,
    PeopleConfigurationError,
    PeoplePermanentError,
    PeopleUnavailableError,
)
from app.people_mock import app as people_app
from app.people_models import EmployeeBalance, ProcessedDeduction


class StubClient:
    """Records calls; raises `error` when set."""

    def __init__(self, error: Exception | None = None):
        self.error, self.calls = error, []

    def deduct_days(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error


class MockPeopleTransport(httpx.AsyncBaseTransport):
    """Runs the real mock app in-process. Can lose the response AFTER it deducted."""

    def __init__(self):
        self.lose_responses = 0
        self._app = httpx.ASGITransport(app=people_app)

    async def handle_async_request(self, request):
        response = await self._app.handle_async_request(request)
        if self.lose_responses:
            self.lose_responses -= 1
            raise httpx.ReadError("connection lost", request=request)
        return response


def _row(deduction_id: int) -> PeopleDeduction:
    with SessionLocal() as s:
        return s.get(PeopleDeduction, deduction_id)


def _set(deduction_id: int, **values) -> None:
    with SessionLocal.begin() as s:
        s.execute(update(PeopleDeduction).where(PeopleDeduction.id == deduction_id).values(**values))


def _expire_lease(deduction_id: int) -> None:
    _set(deduction_id, locked_until=func.now() - timedelta(seconds=1))


def _make_due(deduction_id: int) -> None:
    _set(deduction_id, next_attempt_at=func.now())


def _seconds_until_retry(deduction_id: int) -> float:
    with SessionLocal() as s:
        wait = func.extract("epoch", PeopleDeduction.next_attempt_at - func.now())
        return float(s.scalar(select(wait).where(PeopleDeduction.id == deduction_id)))


# ---- Claiming ---------------------------------------------------------------

def test_nothing_to_claim():
    assert worker.claim_next_deduction() is None


def test_claim_takes_a_lease(make_deduction):
    row = make_deduction()
    job = worker.claim_next_deduction(lease_seconds=60)
    assert (job.id, job.days, job.attempts) == (row.id, 3, 1)
    assert job.idempotency_key == row.idempotency_key
    stored = _row(row.id)
    assert stored.status == "processing" and stored.locked_by == job.lease_token
    assert worker.claim_next_deduction() is None  # leased: invisible to others


def test_a_job_scheduled_for_later_is_not_claimed(make_deduction):
    make_deduction(next_attempt_at=func.now() + timedelta(minutes=5))
    assert worker.claim_next_deduction() is None


def test_concurrent_workers_never_claim_the_same_job(make_deduction):
    ids = [make_deduction().id for _ in range(12)]
    claimed, barrier = [], threading.Barrier(4)

    def claim_all():
        barrier.wait()
        while job := worker.claim_next_deduction():
            claimed.append(job.id)

    threads = [threading.Thread(target=claim_all) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    # SKIP LOCKED may let a worker stop early, but nothing is claimed twice or missed.
    assert sorted(claimed) == sorted(ids)


# ---- Outcomes ---------------------------------------------------------------

def test_success_completes_releases_the_lease_and_stamps_the_real_finish_time(make_deduction):
    row = make_deduction()
    finished = []

    class Slow(StubClient):
        def deduct_days(self, **kwargs):
            time.sleep(0.1)
            with SessionLocal() as s:
                finished.append(s.scalar(select(func.clock_timestamp())))

    assert worker.process_deduction(worker.claim_next_deduction(), Slow()) == "completed"
    stored = _row(row.id)
    assert stored.status == "completed" and stored.processed_at >= finished[0]
    assert (stored.locked_by, stored.locked_until, stored.last_error) == (None, None, None)


@pytest.mark.parametrize(
    "error, code",
    [
        (PeopleUnavailableError("http_503", "down"), "http_503"),
        (PeopleConfigurationError("http_401", "bad token"), "http_401"),
        (RuntimeError("bug"), "internal_error"),
    ],
)
def test_recoverable_errors_schedule_a_retry_and_release_the_lease(make_deduction, caplog, error, code):
    row = make_deduction()
    caplog.set_level(logging.INFO)
    assert worker.process_deduction(worker.claim_next_deduction(), StubClient(error)) == "retry"
    stored = _row(row.id)
    assert (stored.status, stored.last_error_code) == ("pending", code)
    assert (stored.locked_by, stored.locked_until, stored.processed_at) == (None, None, None)
    assert 25 < _seconds_until_retry(row.id) <= 60
    assert "event=retry_scheduled" in caplog.text and f"error_code={code}" in caplog.text


def test_business_rejection_fails_visibly_and_is_not_retried(make_deduction, caplog):
    row = make_deduction()
    error = PeoplePermanentError("insufficient_balance", "rejected")
    assert worker.process_deduction(worker.claim_next_deduction(), StubClient(error)) == "failed"
    stored = _row(row.id)
    assert (stored.status, stored.last_error_code) == ("failed", "insufficient_balance")
    assert (stored.locked_by, stored.locked_until) == (None, None)
    assert stored.processed_at is not None
    assert "event=permanent_failure" in caplog.text
    assert worker.claim_next_deduction() is None


def test_people_outage_then_recovery(make_deduction):
    row, client = make_deduction(), StubClient(PeopleUnavailableError("http_503", "down"))
    for _ in range(3):
        worker.process_deduction(worker.claim_next_deduction(), client)
        _make_due(row.id)
    client.error = None
    assert worker.process_deduction(worker.claim_next_deduction(), client) == "completed"
    assert _row(row.id).attempts == 4
    assert {c["idempotency_key"] for c in client.calls} == {row.idempotency_key}


# ---- Crashes, leases, fencing ------------------------------------------------

def test_a_crashed_workers_job_is_reclaimed(make_deduction, caplog):
    caplog.set_level(logging.INFO)
    row = make_deduction()
    crashed = worker.claim_next_deduction()
    _expire_lease(row.id)
    job = worker.claim_next_deduction()
    assert job.id == crashed.id and job.lease_token != crashed.lease_token
    assert job.idempotency_key == crashed.idempotency_key
    assert "event=lease_reclaimed" in caplog.text


@pytest.mark.parametrize("error", [None, PeoplePermanentError("insufficient_balance", "x")])
def test_a_stale_worker_cannot_overwrite_the_new_owner(make_deduction, caplog, error):
    row = make_deduction()
    stale = worker.claim_next_deduction()
    _expire_lease(row.id)
    current = worker.claim_next_deduction()
    assert worker.process_deduction(stale, StubClient(error)) == "stale"
    assert "event=stale_update_rejected" in caplog.text
    stored = _row(row.id)
    assert stored.status == "processing" and stored.locked_by == current.lease_token


def test_database_failure_after_remote_success_is_recovered(make_deduction, monkeypatch):
    row, client = make_deduction(), StubClient()
    job = worker.claim_next_deduction()

    def broken():
        raise OperationalError("UPDATE", {}, Exception("db down"))

    with monkeypatch.context() as m:
        m.setattr(worker, "SessionLocal", broken)
        with pytest.raises(OperationalError):
            worker.process_deduction(job, client)
    assert _row(row.id).status == "processing"  # lease still held, nothing lost
    _expire_lease(row.id)
    assert worker.process_deduction(worker.claim_next_deduction(), client) == "completed"
    assert len(client.calls) == 2
    assert len({c["idempotency_key"] for c in client.calls}) == 1


def test_database_rejects_processing_without_a_lease(make_deduction):
    row = make_deduction()
    with pytest.raises(IntegrityError, match="lease_matches_status"), SessionLocal.begin() as s:
        s.execute(text("UPDATE people_deductions SET status='processing' WHERE id=:i"), {"i": row.id})


# ---- With the real mock service ----------------------------------------------

def test_lost_response_after_remote_success_deducts_once(make_deduction, people_db):
    row, transport = make_deduction(days=4), MockPeopleTransport()
    transport.lose_responses = 2
    client = PeopleClient("http://people.test", transport=transport)
    outcomes = []
    for _ in range(3):
        outcomes.append(worker.process_deduction(worker.claim_next_deduction(), client))
        _make_due(row.id)
    assert outcomes == ["retry", "retry", "completed"]
    with people_db() as s:
        assert s.get(EmployeeBalance, row.employee_id).remaining_days == 26
        assert s.scalar(select(func.count()).select_from(ProcessedDeduction)) == 1


def test_insufficient_balance_fails_without_deducting(make_deduction, people_db):
    row = make_deduction(days=31)
    client = PeopleClient("http://people.test", transport=MockPeopleTransport())
    assert worker.process_deduction(worker.claim_next_deduction(), client) == "failed"
    assert _row(row.id).last_error_code == "insufficient_balance"
    with people_db() as s:
        assert s.scalar(select(func.count()).select_from(ProcessedDeduction)) == 0


# ---- Backoff ----------------------------------------------------------------

@pytest.mark.parametrize(
    "attempts, ceiling", [(1, 60), (2, 120), (3, 240), (6, 1920), (7, 3600), (10_000, 3600)]
)
def test_backoff_bounds(attempts, ceiling):
    rng = random.Random(1)
    delays = [worker.retry_delay_seconds(attempts, rng) for _ in range(300)]
    assert min(delays) >= ceiling / 2 and max(delays) <= ceiling
    # Still spread out at the cap: clamping AFTER jitter would pile retries up there.
    assert len(set(delays)) == 300


# ---- Main loop ---------------------------------------------------------------

def test_shutdown_mid_job_finishes_it_and_claims_no_more(make_deduction, db):
    first, second, stop = make_deduction(), make_deduction(), threading.Event()

    class StopDuringCall(StubClient):
        def deduct_days(self, **kwargs):
            stop.set()  # what the SIGTERM handler does

    worker.run(StopDuringCall(), stop, poll_seconds=0.01)
    assert sorted([_row(first.id).status, _row(second.id).status]) == ["completed", "pending"]
    assert db.get(WorkerHeartbeat, worker.WORKER_NAME).last_seen_at is not None


def test_sigterm_handler_requests_shutdown():
    previous, stop = signal.getsignal(signal.SIGTERM), threading.Event()
    try:
        worker.install_signal_handlers(stop)
        signal.raise_signal(signal.SIGTERM)
        assert stop.wait(1)
    finally:
        signal.signal(signal.SIGTERM, previous)
        signal.signal(signal.SIGINT, signal.default_int_handler)


def test_run_survives_database_errors(make_deduction, monkeypatch, caplog):
    row, stop, real, calls = make_deduction(), threading.Event(), worker.claim_next_deduction, []

    def flaky(**kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise OperationalError("SELECT", {}, Exception("db down"))
        if len(calls) == 3:
            stop.set()
        return real(**kwargs)

    monkeypatch.setattr(worker, "claim_next_deduction", flaky)
    worker.run(StubClient(), stop, poll_seconds=0.01)
    assert _row(row.id).status == "completed"
    assert "event=worker_error" in caplog.text
