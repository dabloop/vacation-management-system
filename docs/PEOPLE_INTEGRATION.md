# People integration: deducting approved vacation days

When a manager approves a vacation, the days must be deducted from the employee's balance in **People**, the company system that owns balances. This document covers how that works, the contract it assumes, and how to operate it.

> **Status: the real People API is not connected.** Its URL, credentials and contract were not available. Everything here was built and tested against a local mock (`backend/app/people_mock.py`) that implements the *assumed* contract below. Check that contract with the People team before production.

## Flow

```
manager approves ──▶ ONE Postgres transaction:
                       vacation_requests.status = approved
                       people_deductions row    = pending   (the "outbox")
                                 │
                     people_worker claims it (lease) ──POST /deductions──▶ People
                                 │                    Idempotency-Key
        completed ◀── confirmed ─┼─ rejected ──▶ failed (an operator decides)
                                 └─ anything else ──▶ pending, retried with backoff
```

- **Outbox:** the approval and the job commit together, so a crash can't leave one without the other.
- **Lease:** a worker owns a job for `PEOPLE_LEASE_SECONDS` (60). If it dies, the lease expires and another worker takes over. A random token per claim stops a slow worker from overwriting the new owner's result.
- **Retries:** exponential backoff with jitter, from 30-60 s up to 30-60 min, with no attempt limit. A job is never dropped.

### Exactly-once needs People's help

Delivery is **at least once**: if People deducts and the response is lost, we can't know, so we send again. Each job has one `idempotency_key`, created with the row and reused on every retry and requeue. The days are deducted once **only if the real People service stores that key durably, in the same transaction as the balance change, and never expires it while a job may still be retried.** Without that guarantee this integration can double-deduct.

New rows use a UUID. Rows from the first worker version keep `vacation-deduction-<request id>`, the key they may already have been sent with.

## Assumed contract

`POST {PEOPLE_API_URL}/deductions`, headers `Idempotency-Key` and, if `PEOPLE_API_TOKEN` is set, `Authorization: Bearer …`

```json
{"employee_id": 3, "vacation_request_id": 12, "days": 5}
```

| Response | Meaning | What the worker does |
|---|---|---|
| 2xx whose JSON repeats the three request fields | deducted (now or earlier, same key) | `completed` |
| 2xx without that confirmation | unknown | retry (`unconfirmed_response`) |
| timeout, connection or protocol error, 408, 425, 429, 5xx | temporary | retry |
| 3xx, 400, 401, 403, 404, 405, other 4xx | our configuration or contract is wrong | retry, logged as ERROR |
| 409 or 422, or any 4xx with a known `code` | business rejection | `failed` |

Known codes, read from `{"code": …}` or `{"detail": {"code": …}}`: `insufficient_balance`, `employee_not_found`, `already_deducted`, `idempotency_conflict`.

To confirm with the People team:

1. Endpoint, authentication method and error format.
2. Idempotency: supported? stored durably? for how long?
3. A rejected request must **not** be remembered under its key, or a requeue could never succeed.
4. Are our `users.id` values valid People employee ids, or is a mapping needed?
5. Calendar days or working days? We send calendar days, weekends included.

## Operating it

Managers have a **Deductions** page (failed, waiting, completed, worker health, "Send again"). The API behind it is manager-only:

| Endpoint (`/ops/people-deductions`) | Purpose |
|---|---|
| `GET /summary` | counts per status, oldest pending age, retry counts, seconds since the worker was last seen |
| `GET ?status=failed` | list jobs |
| `GET /{id}` | one job with its idempotency key and requeue history |
| `POST /{id}/requeue` `{"reason", "acknowledge_business_rejection"}` | send a failed job again |
| `GET /reconciliation` | approved vacations with no job (read-only) |
| `POST /reconciliation/{request_id}` `{"resolution", "evidence"}` | record what you verified in People |

**Requeue** works only on `failed` jobs, keeps the idempotency key, and saves operator, reason, time and the previous error in `people_deduction_requeues`. A confirmed business rejection also needs `acknowledge_business_rejection: true`. Nothing is requeued automatically.

**Worth alerting on:** `failed > 0`; `worker_last_seen_seconds_ago` null or above 120; `oldest_pending_age_seconds` above a few hours.

**Logs** are `event=… key=value` lines with ids and codes only: `deduction_claimed`, `deduction_completed`, `retry_scheduled`, `permanent_failure`, `lease_reclaimed`, `stale_update_rejected`, `manual_requeue`, `reconciliation_resolved`, `worker_started`, `worker_stopped`, `worker_error`.

## Vacations approved before the outbox existed

They have no job, and we can't tell whether People already counted them. Nothing is deducted automatically.

1. `python -m app.reconcile_people > report.json` (read-only, repeatable).
2. Look up each request in People.
3. Record the finding, one request at a time, with evidence:
   - `already_accounted`: nothing is sent.
   - `not_accounted`: creates the job, and the worker deducts the days.

Each request can be resolved once, and resolved requests leave the report. The demo seed also inserts approved requests without jobs, so a fresh demo database reports 4.

## Open business decision: approved, but not enough balance

People can reject a deduction after the manager approved. Today the approval **stands**, the job is `failed`, and managers see it on the Deductions page. The alternatives need a decision by HR:

| Option | Effect | Needs |
|---|---|---|
| **Manual review** (current behavior) | a manager settles it with the employee, then sends it again | someone who watches the page |
| Allow negative balances | People accepts and the employee owes days | a change in People's rules |
| Advisory check before approval | warns the manager earlier, but the balance can still change before the deduction, so failures remain possible | a balance endpoint, which the real API may not have |

## Configuration (People worker only)

| Variable | Default | Notes |
|---|---|---|
| `PEOPLE_API_URL` | none | required. In production it must be `https://` and can't be localhost or the mock |
| `PEOPLE_API_TOKEN` | none | secret, sent as a bearer token |
| `PEOPLE_TIMEOUT_SECONDS` | 10 | deadline for one whole call |
| `PEOPLE_LEASE_SECONDS` | 60 | at least twice the timeout |

Without `PEOPLE_API_URL` the worker refuses to start. Approvals keep working and jobs wait in Postgres.

**Before connecting the real service for the first time**, review the waiting jobs: the worker starts delivering all of them immediately, including any created with demo data.
