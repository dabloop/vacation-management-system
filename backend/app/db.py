"""Database engine, session factory and the FastAPI session dependency."""

from collections.abc import Iterator

from sqlalchemy import MetaData, create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings

# One engine per process. It owns a connection pool, so requests reuse
# connections instead of opening a new TCP connection each time.
# pool_pre_ping checks a connection is alive before handing it out.
engine = create_engine(get_settings().database_url, pool_pre_ping=True)

# A Session is one unit of work (it wraps one transaction at a time).
# expire_on_commit=False lets us read ORM objects after commit (e.g. to
# serialize them into a response) without triggering another SELECT.
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


class Base(DeclarativeBase):
    """Base class for all ORM models. Base.metadata is what Alembic diffs against."""

    # Deterministic constraint names (e.g. ck_vacation_requests_end_after_start).
    # Without this, Postgres auto-generates names and later migrations that
    # need to drop/alter a constraint can't reliably refer to it.
    metadata = MetaData(
        naming_convention={
            "ix": "ix_%(column_0_label)s",
            "uq": "uq_%(table_name)s_%(column_0_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
            "pk": "pk_%(table_name)s",
        }
    )


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one session per request, always closed afterwards.

    `yield` makes this a generator dependency: FastAPI runs the code before
    `yield`, injects the session into the endpoint, and runs the `finally`
    block once the response is done (like try/finally around the handler).
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
