"""Test setup: a real Postgres test database (not SQLite, not mocks).

Why real Postgres: the important behavior (CHECK constraints, conditional
UPDATE under concurrency, ON CONFLICT) is Postgres behavior. SQLite would
pass tests that fail in production.
"""

import os
from pathlib import Path

# Must be set BEFORE importing anything from app: app.db builds the engine at import.
BASE_URL = os.environ.get("TEST_DATABASE_SERVER_URL", "postgresql+psycopg://vacation:vacation@localhost:5432")
TEST_DB = "vacation_test"
os.environ["DATABASE_URL"] = f"{BASE_URL}/{TEST_DB}"
os.environ["ENVIRONMENT"] = "development"
os.environ.setdefault("JWT_SECRET", "test-only-jwt-secret-" + "x" * 32)

from collections.abc import Iterator  # noqa: E402
from typing import Any  # noqa: E402

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.db import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.messaging import get_publisher  # noqa: E402
from app.models import Role, User  # noqa: E402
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
        conn.execute(text("TRUNCATE notifications, vacation_requests, users RESTART IDENTITY CASCADE"))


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
