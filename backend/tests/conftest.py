"""Test setup: a real Postgres test database (not SQLite, not mocks).

Why real Postgres: the important behavior (CHECK constraints, conditional
UPDATE under concurrency, ON CONFLICT) is Postgres behavior. SQLite would
pass tests that fail in production.
"""

import os
import tempfile
from pathlib import Path

# Must be set BEFORE importing anything from app: app.db builds the engine at import.
BASE_URL = os.environ.get("TEST_DATABASE_SERVER_URL", "postgresql+psycopg://vacation:vacation@localhost:5432")
TEST_DB = "vacation_test"
os.environ["DATABASE_URL"] = f"{BASE_URL}/{TEST_DB}"
os.environ["ENVIRONMENT"] = "development"
# The People mock keeps its balances in its own throwaway SQLite file. No test
# ever talks to a real People service: clients use in-process transports.
_PEOPLE_DIR = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["PEOPLE_DATABASE_URL"] = f"sqlite:///{Path(_PEOPLE_DIR.name).as_posix()}/people.db"
os.environ["PEOPLE_API_URL"] = os.environ["PEOPLE_API_TOKEN"] = ""
os.environ.setdefault("JWT_SECRET", "test-only-jwt-secret-" + "x" * 32)

from collections.abc import Iterator  # noqa: E402
from datetime import date, timedelta  # noqa: E402
from typing import Any  # noqa: E402

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, func, text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.db import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.messaging import get_publisher  # noqa: E402
from app.models import PeopleDeduction, RequestStatus, Role, User, VacationRequest  # noqa: E402
from app.people_database import SessionLocal as PeopleSession  # noqa: E402
from app.people_database import engine as people_engine  # noqa: E402
from app.people_models import PeopleBase  # noqa: E402
from app.security import hash_password  # noqa: E402

BACKEND_DIR = Path(__file__).resolve().parent.parent
PASSWORD = "secret-pw"
_PASSWORD_HASH = hash_password(PASSWORD)  # hash once: argon2 is intentionally slow


@pytest.fixture(scope="session", autouse=True)
def _database() -> Iterator[None]:
    """Create the test DB once and run the real migrations (tests them too)."""
    admin = create_engine(f"{BASE_URL}/postgres", isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        exists = conn.scalar(text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": TEST_DB})
        if not exists:
            conn.execute(text(f'CREATE DATABASE "{TEST_DB}"'))
    admin.dispose()

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    command.upgrade(cfg, "head")
    yield
    engine.dispose()


@pytest.fixture(autouse=True)
def _clean_tables() -> None:
    """Every test starts from empty tables."""
    with engine.begin() as conn:
        conn.execute(
            text("TRUNCATE worker_heartbeats, notifications, vacation_requests, users RESTART IDENTITY CASCADE")
        )


@pytest.fixture
def db() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session


class FakePublisher:
    """In-memory stand-in for RabbitMQ: records what would have been published."""

    def __init__(self) -> None:
        self.events: list[tuple[str, dict[str, Any]]] = []

    def publish(self, queue: str, event: dict[str, Any]) -> None:
        self.events.append((queue, event))


@pytest.fixture
def publisher() -> FakePublisher:
    return FakePublisher()


@pytest.fixture
def client(publisher: FakePublisher) -> Iterator[TestClient]:
    # dependency_overrides: FastAPI's built-in way to swap a dependency in tests.
    app.dependency_overrides[get_publisher] = lambda: publisher
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture
def make_user(db: Session):
    counter = {"n": 0}

    def _make(role: Role = Role.EMPLOYEE, name: str | None = None) -> User:
        counter["n"] += 1
        user = User(
            full_name=name or f"{role.value.title()} {counter['n']}",
            email=f"{role.value}{counter['n']}@test.local",
            password_hash=_PASSWORD_HASH,
            role=role,
        )
        db.add(user)
        db.commit()
        return user

    return _make


@pytest.fixture
def auth_headers(client: TestClient):
    def _headers(user: User) -> dict[str, str]:
        res = client.post("/auth/login", json={"email": user.email, "password": PASSWORD})
        assert res.status_code == 200, res.text
        return {"Authorization": f"Bearer {res.json()['access_token']}"}

    return _headers


@pytest.fixture
def employee(make_user) -> User:
    return make_user(Role.EMPLOYEE, "Eve Employee")


@pytest.fixture
def manager(make_user) -> User:
    return make_user(Role.MANAGER, "Max Manager")


@pytest.fixture
def make_deduction(db: Session, employee: User):
    """An approved request with its outbox entry. Keyword args override outbox columns."""
    counter = {"n": 0}

    def _make(days: int = 3, **columns: Any) -> PeopleDeduction:
        counter["n"] += 1
        start = date.today() + timedelta(days=50 * counter["n"])
        request = VacationRequest(
            employee_id=employee.id,
            start_date=start,
            end_date=start + timedelta(days=days - 1),
            status=RequestStatus.APPROVED,
            decided_at=func.now(),
        )
        db.add(request)
        db.flush()
        deduction = PeopleDeduction(
            vacation_request_id=request.id, employee_id=employee.id, days=days, **columns
        )
        db.add(deduction)
        db.commit()
        return deduction

    return _make


@pytest.fixture
def people_db():
    """Empty People mock database; yields its session factory."""
    PeopleBase.metadata.drop_all(people_engine)
    PeopleBase.metadata.create_all(people_engine)
    yield PeopleSession
    people_engine.dispose()
