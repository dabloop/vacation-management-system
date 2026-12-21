"""Database of the People MOCK (local development and tests only)."""

import os

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

DATABASE_URL = os.getenv("PEOPLE_DATABASE_URL", "sqlite:////data/people.db")

engine = create_engine(DATABASE_URL)

SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)
