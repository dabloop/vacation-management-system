"""People deduction worker: delivers outbox rows (people_deductions) to People.

Run: python -m app.people_worker     Any number of copies can run in parallel.

One job, step by step:
1. Claim: one short transaction marks the row 'processing' and gives it a lease
   (locked_until) and a random token (locked_by). SKIP LOCKED lets parallel
   workers pass over each other's rows instead of waiting.
2. Call People with NO transaction open, so a slow service never holds locks.
3. Record the outcome, only if we still own the lease (locked_by = our token).

If a worker dies between 1 and 3, the lease expires and another worker takes the
job again with the same idempotency key. Delivery is therefore at-least-once;
the single EFFECT comes from People deduplicating on that key.

All timestamps come from the database clock, so workers on machines with
different clocks agree on when a lease or a retry is due.
"""

import logging
import random
import signal
import sys
import threading
import time
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Protocol
from uuid import uuid4

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.config import get_settings
from app.db import SessionLocal
from app.models import DeductionStatus, PeopleDeduction, WorkerHeartbeat
from app.observability import log_event
from app.people_client import (
    PeopleClient,
    PeopleConfigurationError,
    PeopleError,
    PeoplePermanentError,
)

log = logging.getLogger("people_worker")

WORKER_NAME = "people-worker"
DEFAULT_LEASE_SECONDS = 60
POLL_SECONDS = 2.0
HEARTBEAT_SECONDS = 15.0
BACKOFF_BASE_SECONDS = 60
BACKOFF_MAX_SECONDS = 3600


class DeductionClient(Protocol):
    def deduct_days(
        self, employee_id: int, vacation_request_id: int, days: int, idempotency_key: str
    ) -> None: ...


@dataclass(frozen=True)
class DeductionJob:
    """Plain copy of the claimed row, usable after its transaction ended."""

    id: int
    employee_id: int
    vacation_request_id: int
    days: int
    idempotency_key: str
    attempts: int
    lease_token: str


def claim_next_deduction(lease_seconds: float = DEFAULT_LEASE_SECONDS) -> DeductionJob | None:
    statement = (
        select(PeopleDeduction)
        .where(
            or_(
                and_(
                    PeopleDeduction.status == DeductionStatus.PENDING,
                    PeopleDeduction.next_attempt_at <= func.now(),
                ),
                # The worker that held this lease crashed or hung.
                and_(
                    PeopleDeduction.status == DeductionStatus.PROCESSING,
                    PeopleDeduction.locked_until <= func.now(),
                ),
            )
        )
        .order_by(PeopleDeduction.next_attempt_at, PeopleDeduction.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    with SessionLocal() as db:
        row = db.scalar(statement)
        if row is None:
            return None

        reclaimed = row.status == DeductionStatus.PROCESSING
        token = str(uuid4())
        row.status = DeductionStatus.PROCESSING
        row.locked_by = token
        row.locked_until = func.now() + timedelta(seconds=lease_seconds)
        row.attempts += 1
        job = DeductionJob(
            id=row.id,
            employee_id=row.employee_id,
            vacation_request_id=row.vacation_request_id,
            days=row.days,
            idempotency_key=row.idempotency_key,
            attempts=row.attempts,
            lease_token=token,
        )
        db.commit()

    if reclaimed:
        _log(logging.WARNING, "lease_reclaimed", job)
    _log(logging.INFO, "deduction_claimed", job)
    return job


def retry_delay_seconds(attempts: int, rng: random.Random | None = None) -> float:
    """Exponential backoff with "equal jitter": between half and all of the ceiling.

    The ceiling is capped BEFORE adding jitter. Capping afterwards would make
    half of all long-waiting jobs retry after exactly one hour, in one burst.
    """
    exponent = min(attempts - 1, 10)  # 60 * 2**10 is already over the cap
    ceiling = min(BACKOFF_BASE_SECONDS * 2**exponent, BACKOFF_MAX_SECONDS)
    return (rng or random).uniform(ceiling / 2, ceiling)


def process_deduction(job: DeductionJob, client: DeductionClient) -> str:
    """Returns the outcome: "completed", "retry", "failed" or "stale"."""
    try:
        client.deduct_days(
            employee_id=job.employee_id,
            vacation_request_id=job.vacation_request_id,
            days=job.days,
            idempotency_key=job.idempotency_key,
        )
    except PeoplePermanentError as exc:
        saved = _finish(
            job,
            status=DeductionStatus.FAILED,
            processed_at=func.now(),
            last_error_code=exc.code,
            last_error=str(exc),
        )
        if saved:
            _log(logging.ERROR, "permanent_failure", job, error_code=exc.code)
        return "failed" if saved else "stale"
    except Exception as exc:
        if isinstance(exc, PeopleError):
            code, message = exc.code, str(exc)
        else:  # a bug on our side: keep the job, keep the traceback
            code, message = "internal_error", f"Unexpected {type(exc).__name__}"
            log.exception("Unexpected error while calling People")
        delay = retry_delay_seconds(job.attempts)
        saved = _finish(
            job,
            status=DeductionStatus.PENDING,
            next_attempt_at=func.now() + timedelta(seconds=delay),
            last_error_code=code,
            last_error=message,
        )
        if saved:
            level = logging.ERROR if isinstance(exc, PeopleConfigurationError) else logging.WARNING
            _log(level, "retry_scheduled", job, error_code=code, retry_in_seconds=round(delay))
        return "retry" if saved else "stale"

    saved = _finish(
        job,
        status=DeductionStatus.COMPLETED,
        processed_at=func.now(),
        last_error_code=None,
        last_error=None,
    )
    if saved:
        _log(logging.INFO, "deduction_completed", job)
    return "completed" if saved else "stale"


def _finish(job: DeductionJob, **values: Any) -> bool:
    """Save the outcome and release the lease. False if we no longer own it.

    Runs in a new transaction after the remote call, so now() is the finish time.
    """
    with SessionLocal() as db:
        result = db.execute(
            update(PeopleDeduction)
            .where(
                PeopleDeduction.id == job.id,
                PeopleDeduction.status == DeductionStatus.PROCESSING,
                PeopleDeduction.locked_by == job.lease_token,
            )
            .values(locked_until=None, locked_by=None, **values)
        )
        db.commit()
    if result.rowcount == 0:
        _log(logging.WARNING, "stale_update_rejected", job, attempted_status=values["status"].value)
        return False
    return True


def _log(level: int, event: str, job: DeductionJob, **fields: Any) -> None:
    log_event(
        log,
        level,
        event,
        deduction_id=job.id,
        vacation_request_id=job.vacation_request_id,
        attempt=job.attempts,
        **fields,
    )


def record_heartbeat() -> None:
    """Lets /ops/people-deductions/summary show whether any worker is alive."""
    with SessionLocal() as db:
        db.execute(
            pg_insert(WorkerHeartbeat)
            .values(worker_name=WORKER_NAME, last_seen_at=func.now())
            .on_conflict_do_update(
                index_elements=["worker_name"], set_={"last_seen_at": func.now()}
            )
        )
        db.commit()


def run(
    client: DeductionClient,
    stop: threading.Event,
    *,
    lease_seconds: float = DEFAULT_LEASE_SECONDS,
    poll_seconds: float = POLL_SECONDS,
) -> None:
    """Process jobs until `stop` is set. A job already started is finished first."""
    next_heartbeat = 0.0
    while not stop.is_set():
        try:
            if time.monotonic() >= next_heartbeat:
                record_heartbeat()
                next_heartbeat = time.monotonic() + HEARTBEAT_SECONDS
            job = claim_next_deduction(lease_seconds=lease_seconds)
            if job is not None:
                process_deduction(job, client)
                continue
        except Exception as exc:
            # Usually the database is down. A job claimed before the error keeps
            # its lease and is reclaimed after it expires.
            log_event(log, logging.ERROR, "worker_error", error=type(exc).__name__)
            log.debug("Worker error details", exc_info=True)
        stop.wait(poll_seconds)  # like sleep, but SIGTERM wakes it immediately


def install_signal_handlers(stop: threading.Event) -> None:
    for signum in (signal.SIGTERM, signal.SIGINT):
        signal.signal(signum, lambda *_: stop.set())


def main() -> None:
    settings = get_settings()
    logging.basicConfig(
        level=settings.log_level.upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    logging.getLogger("httpx").setLevel(logging.WARNING)
    try:
        settings.validate_for_people_worker()
    except RuntimeError as exc:
        log.critical("People worker cannot start. %s", exc)
        sys.exit(1)

    token = settings.people_api_token.get_secret_value() if settings.people_api_token else None
    client = PeopleClient(settings.people_api_url, token=token, timeout=settings.people_timeout_seconds)
    stop = threading.Event()
    install_signal_handlers(stop)
    log_event(log, logging.INFO, "worker_started", environment=settings.environment, authenticated=bool(token))
    run(client, stop, lease_seconds=settings.people_lease_seconds)
    log_event(log, logging.INFO, "worker_stopped")


if __name__ == "__main__":
    main()
