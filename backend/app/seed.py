"""Seed demo users and sample requests. Run: python -m app.seed

Idempotent: if users already exist, it does nothing (safe to run on every deploy).
Dates are relative to today so the calendar always has something to show.

Development: always seeds, password "password123".
Production: seeds only when SEED_DEMO_DATA=true, with the password from
DEMO_PASSWORD (required, at least 8 characters). Changing DEMO_PASSWORD later
does not change existing users' passwords.
"""

import logging
from datetime import date, timedelta

from sqlalchemy import func, select, update

from app.config import get_settings
from app.db import SessionLocal
from app.models import RequestStatus, Role, User, VacationRequest
from app.security import hash_password

log = logging.getLogger("seed")

USERS = [
    ("Ronit Shapira", "manager@company.test", Role.MANAGER),
    ("Amit Katz", "manager2@company.test", Role.MANAGER),
    ("Noa Levi", "noa@company.test", Role.EMPLOYEE),
    ("Daniel Cohen", "daniel@company.test", Role.EMPLOYEE),
    ("Yael Mizrahi", "yael@company.test", Role.EMPLOYEE),
    ("Omer Peretz", "omer@company.test", Role.EMPLOYEE),
    ("Tamar Biton", "tamar@company.test", Role.EMPLOYEE),
]

# (employee email, start offset in days from today, length in days, status, notes)
REQUESTS = [
    ("noa@company.test", 3, 5, RequestStatus.APPROVED, "Family trip to the north"),
    ("noa@company.test", 30, 2, RequestStatus.PENDING, "Long weekend"),
    ("daniel@company.test", 5, 3, RequestStatus.APPROVED, None),
    ("daniel@company.test", 20, 10, RequestStatus.PENDING, "Honeymoon"),
    ("yael@company.test", 1, 1, RequestStatus.REJECTED, "Dentist appointment"),
    ("yael@company.test", 12, 4, RequestStatus.APPROVED, "Conference + vacation"),
    ("omer@company.test", 8, 2, RequestStatus.PENDING, "Moving apartments"),
    ("omer@company.test", -10, 3, RequestStatus.APPROVED, "Reserve duty recovery"),
    ("tamar@company.test", 15, 7, RequestStatus.PENDING, "Visiting family abroad"),
    ("tamar@company.test", 40, 3, RequestStatus.REJECTED, "Overlaps the product launch"),
]


def seed() -> None:
    settings = get_settings()
    if not settings.should_seed_demo_data:
        log.info("Demo data disabled (SEED_DEMO_DATA is not true), skipping seed")
        return
    demo_password = settings.demo_password_or_raise()

    with SessionLocal() as db:
        if db.scalar(select(func.count()).select_from(User)):
            if settings.demo_reset_passwords:
                result = db.execute(
                    update(User)
                    .where(User.email.in_([email for _, email, _ in USERS]))
                    .values(password_hash=hash_password(demo_password))
                )
                db.commit()
                log.warning("DEMO_RESET_PASSWORDS: reset the password of %d demo users", result.rowcount)
            else:
                log.info("Users already exist, skipping seed")
            return

        password_hash = hash_password(demo_password)  # hash once, reuse (argon2 is slow on purpose)
        users = {
            email: User(full_name=name, email=email, role=role, password_hash=password_hash)
            for name, email, role in USERS
        }
        db.add_all(users.values())
        db.flush()  # assigns ids without committing

        manager = users["manager@company.test"]
        today = date.today()
        for email, offset, length, status, notes in REQUESTS:
            start = today + timedelta(days=offset)
            decided = status != RequestStatus.PENDING
            db.add(
                VacationRequest(
                    employee_id=users[email].id,
                    start_date=start,
                    end_date=start + timedelta(days=length - 1),
                    notes=notes,
                    status=status,
                    decided_by_id=manager.id if decided else None,
                    decided_at=func.now() if decided else None,
                )
            )
        db.commit()
        # Never log the password itself.
        log.info("Seeded %d demo users and %d requests", len(USERS), len(REQUESTS))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    seed()
