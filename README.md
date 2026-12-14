# Time Off: Employee Vacation Management

Employees request vacation; managers approve or reject requests and see who is away on a calendar.

**Stack:** React + TypeScript + Material UI · FastAPI (Python 3.12) · PostgreSQL 17 · RabbitMQ 4 · Docker Compose

## Quick start (everything in Docker)

```bash
docker compose up --build
```

Then open **http://localhost:3000**.

| Account | Email | Password |
|---|---|---|
| Manager | `manager@company.test` | `password123` |
| Employee | `noa@company.test` (also `daniel@`, `yael@`, `omer@`, `tamar@`) | `password123` |

Other URLs: API docs (Swagger) http://localhost:8000/docs · RabbitMQ UI http://localhost:15672 (`vacation` / `vacation`).

To reset all data: `docker compose down -v && docker compose up --build`.

## Production deployment

Cloudflare Pages (frontend) + Render (API, worker, PostgreSQL 17) + CloudAMQP (RabbitMQ).
Step-by-step guide, every setting and variable: **[DEPLOYMENT.md](DEPLOYMENT.md)**. Blueprints: `render.yaml` (free demo) and `render.production.yaml` (separate services, paid).
`docker-compose.yml` is for local development only.

## Local development (hot reload)

```bash
# 1. Infrastructure only
docker compose up -d postgres rabbitmq

# 2. Backend (terminal 1)
cd backend
python -m venv .venv
.venv\Scripts\activate            # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env            # macOS/Linux: cp
alembic upgrade head
python -m app.seed
uvicorn app.main:app --reload     # http://localhost:8000/docs

# 3. Worker (terminal 2, same venv)
python -m app.worker

# 4. Frontend (terminal 3)
cd frontend
npm install
npm run dev                        # http://localhost:5173
```

If the full Docker stack is running, stop its `api`/`web`/`worker` first (`docker compose stop api web worker`) to free the ports.

### Tests

```bash
cd backend
pytest          # 73 tests, against a real Postgres "vacation_test" DB (created automatically)
```

## Architecture

```
 Browser ──▶ web (nginx: static React build, proxies /api) ──▶ api (FastAPI) ──▶ PostgreSQL
                                                                  │
                                                                  └─ publish "request.decided" ─▶ RabbitMQ ─▶ worker
                                                                                                             (notification row + fake email log)
```

A **modular monolith** plus one background worker: one API codebase with clear layers, and one process for async work. No microservices: the domain is small, and splitting it would add network calls and deployment complexity for no benefit.

### Backend layers (`backend/app`)

| Layer | Files | Responsibility |
|---|---|---|
| HTTP | `routers/*.py` | Parse input, check role, call the service, shape output |
| Auth | `deps.py`, `security.py` | JWT → current user (401), role check (403), argon2 password hashing |
| Business rules | `services/vacation_requests.py` | Past dates, overlaps, concurrent approvals, calendar query. No HTTP. |
| Contract | `schemas.py` | Pydantic request/response models (input validation → 422) |
| Data | `models.py`, `alembic/` | SQLAlchemy models, DB constraints, migrations |
| Messaging | `messaging.py`, `worker.py` | Publish events after commit; consume and create notifications |

### Data model

- `users`: role is `employee` or `manager` (CHECK constraint), unique email, argon2 password hash.
- `vacation_requests`: `start_date`/`end_date` are `DATE` (inclusive), `status` (`pending`/`approved`/`rejected`), `decided_by_id`, `decided_at`. CHECK constraints: `end_date >= start_date`; a decided request must have `decided_at`. Indexes for "my requests", the status filter and the calendar range query.
- `notifications`: written by the worker; `vacation_request_id` is UNIQUE so redelivered messages can't create duplicates.

### API

| Method | Path | Role | Notes |
|---|---|---|---|
| POST | `/auth/login` | public | Returns JWT + user |
| GET | `/auth/me` | any | Current user |
| POST | `/requests` | employee | Create (status `pending`) |
| GET | `/requests/mine` | employee | Own requests |
| GET | `/requests?status=` | manager | All requests, optional filter |
| POST | `/requests/{id}/approve` | manager | 409 if no longer pending |
| POST | `/requests/{id}/reject` | manager | 409 if no longer pending |
| GET | `/calendar?from=&to=` | manager | Approved requests overlapping the range |
| GET | `/notifications` | any | Own notifications |
| POST | `/notifications/read-all` | any | Mark as read |

### Business rules

- A request's start date can't be in the past; its end date can't be before its start date.
- An employee can't have two **pending/approved** requests that overlap (a rejected request frees the dates).
- Only `pending` requests can be decided. The decision is one atomic conditional `UPDATE … WHERE status = 'pending'`, so two managers deciding at once can't both win: one gets `409 Conflict`. A test runs this race with real threads.
- Managers can't submit requests (roles are deliberately simple).
- The calendar shows **approved** requests only; overlap rule: `start_date <= :to AND end_date >= :from`.

### Messaging and failure modes

After a decision is **committed**, the API publishes `request.decided` to a durable RabbitMQ queue (as a background task after the response). The worker consumes it with manual acks, stores a notification and logs a fake email.

- **Worker down:** messages wait in the durable queue and are processed when it comes back.
- **Duplicate delivery:** handled by the UNIQUE constraint + `ON CONFLICT DO NOTHING` (idempotent consumer).
- **Broker down at publish time:** the decision still succeeds (the DB is the source of truth); the error is logged and that notification is lost. The production fix is the **transactional outbox** pattern (see below).

## Assignment scope

**Required by the assignment:** employee submits requests and sees their status; manager sees all requests, approves/rejects, and views a calendar for a chosen date range; React/TS/MUI, Python, Postgres, RabbitMQ; local environment; this README.

**Engineering additions (not required):** JWT authentication with role-based authorization, the notification worker and in-app notifications, overlap and concurrency protection, DB-level constraints, migrations, automated tests, full Docker Compose, responsive UI.

## Known limitations and next steps

- **Transactional outbox** instead of publish-after-commit, so no event is ever lost.
- **Overlap check race:** two simultaneous submissions by the same employee could both pass. A Postgres `EXCLUDE USING gist` constraint on a `daterange` would enforce it in the DB.
- **No pagination** on the request lists (fine for a team; needed for a company).
- **Token revocation:** JWTs are valid until they expire (60 min). Refresh tokens or a denylist would fix that.
- Day counts are calendar days; there's no holiday calendar or vacation balance.
- Single team: no manager↔employee hierarchy (any manager sees every request).
