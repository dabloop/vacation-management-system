"""FastAPI application entrypoint. Run with: uvicorn app.main:app --reload"""

import logging

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.errors import DomainError
from app.routers import auth, calendar, notifications, people_deductions, vacation_requests

settings = get_settings()
logging.basicConfig(
    level=settings.log_level.upper(), format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)
log = logging.getLogger("app")

# Fail fast (the process exits and the platform reports the error) instead of
# serving requests with a missing/weak JWT secret or a wrong CORS setup.
settings.validate_for_api()

app = FastAPI(title="Vacation Management API", version="1.0.0")
log.info(
    "Starting API (environment=%s, cors_origins=%s, cors_origin_regex=%s)",
    settings.environment,
    settings.cors_origin_list,
    settings.cors_origin_regex,
)

# The React dev server (localhost:5173) is a different origin than the API
# (localhost:8000), so the browser needs CORS headers to allow the calls.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_origin_regex=settings.cors_origin_regex,
    allow_credentials=False,  # we send the JWT in the Authorization header, not cookies
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(DomainError)
def handle_domain_error(_: Request, exc: DomainError) -> JSONResponse:
    """Map service-layer errors to HTTP. Same {"detail": ...} shape as FastAPI's own errors."""
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})


app.include_router(auth.router)
app.include_router(vacation_requests.router)
app.include_router(calendar.router)
app.include_router(notifications.router)
app.include_router(people_deductions.router)


@app.get("/health/live", tags=["meta"])
def health_live() -> dict[str, str]:
    """Liveness: the process is up and serving. Doesn't touch the DB, so a short
    database outage doesn't make the platform restart healthy API instances."""
    return {"status": "ok"}


@app.get("/health", tags=["meta"])
def health(db: Session = Depends(get_db)) -> dict[str, str]:
    """Readiness: process up AND the database answers (used by Docker healthchecks)."""
    db.execute(text("SELECT 1"))
    return {"status": "ok"}
