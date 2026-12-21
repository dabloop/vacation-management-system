"""The hardening migration must keep existing outbox rows and their remote identity."""

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import text

from app.db import Base, engine
from tests.conftest import BACKEND_DIR

BEFORE_HARDENING = "8ae2bc65d559"


def test_upgrade_preserves_rows_and_repairs_invalid_leases():
    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    command.downgrade(cfg, BEFORE_HARDENING)
    try:
        with engine.begin() as c:
            c.execute(text(
                "INSERT INTO users (id, full_name, email, password_hash, role)"
                " VALUES (900, 'M', 'm@t', 'x', 'employee')"
            ))
            c.execute(text(
                "INSERT INTO vacation_requests (id, employee_id, start_date, end_date, status, decided_at)"
                " SELECT i, 900, '2030-01-01', '2030-01-02', 'approved', now() FROM generate_series(901, 906) i"
            ))
            c.execute(text("""
                INSERT INTO people_deductions
                  (vacation_request_id, employee_id, days, status, attempts, locked_until, locked_by, processed_at)
                VALUES
                  (901, 900, 2, 'completed',  1, NULL,  NULL,        '2026-12-19'),
                  (902, 900, 2, 'pending',    3, NULL,  'left-over', NULL),
                  (903, 900, 2, 'processing', 1, NULL,  NULL,        NULL),
                  (904, 900, 2, 'processing', 1, now(), 'tok',       NULL),
                  (905, 900, 2, 'failed',     1, NULL,  NULL,        NULL),
                  (906, 900, 2, 'completed',  1, NULL,  NULL,        NULL)
            """))
    finally:
        command.upgrade(cfg, "head")

    with engine.connect() as c:
        rows = {r.vacation_request_id: r for r in c.execute(text("SELECT * FROM people_deductions"))}
    # These may already have reached People under the old key format. A fresh
    # UUID here would turn the next retry into a second deduction.
    assert {i: r.idempotency_key for i, r in rows.items()} == {
        i: f"vacation-deduction-{i}" for i in range(901, 907)
    }
    assert {i: r.status for i, r in rows.items()} == {
        901: "completed",
        902: "pending",
        903: "pending",
        904: "processing",
        905: "failed",
        906: "completed",
    }
    assert rows[902].locked_by is None and rows[904].locked_by == "tok"
    assert rows[906].processed_at is not None


def test_models_match_the_migrated_schema():
    with engine.connect() as c:
        assert compare_metadata(MigrationContext.configure(c), Base.metadata) == []
