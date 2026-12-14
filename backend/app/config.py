"""Typed application settings, read from environment variables (or backend/.env).

pydantic-settings validates types at startup, so a missing or malformed
setting fails fast instead of crashing later in the middle of a request.

Two environments:
- development (default): local defaults for Postgres/RabbitMQ on localhost so
  `uvicorn app.main:app --reload` works after `cp .env.example .env`.
- production: every connection string and secret must come from the
  environment, and weak or placeholder values are rejected at startup.
"""

import re
from functools import lru_cache
from typing import Literal

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Values that must never be used as a production JWT secret: placeholders from
# the docs/compose file and a secret that was once committed to the repository.
_KNOWN_INSECURE_SECRETS = frozenset(
    {
        "change-me-in-real-deployments",
        "local-dev-only-insecure-jwt-secret-do-not-use-in-production",
        "wshK392A43tiF54QqdpQMn6wy8NCEaWZsAwrZ0892HRooRLs5yhUByztKMdsMb",
    }
)
MIN_JWT_SECRET_LENGTH = 32
MIN_DEMO_PASSWORD_LENGTH = 8


def normalize_database_url(url: str) -> str:
    """Managed Postgres providers hand out postgres:// or postgresql:// URLs.

    SQLAlchemy would pick the psycopg2 driver for those (not installed); this
    app uses psycopg 3, so force the `postgresql+psycopg://` dialect.
    """
    return re.sub(r"^postgres(ql)?://", "postgresql+psycopg://", url.strip())


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    environment: Literal["development", "production"] = "development"
    log_level: str = "INFO"

    database_url: str = "postgresql+psycopg://vacation:vacation@localhost:5432/vacation"
    rabbitmq_url: str = "amqp://vacation:vacation@localhost:5672/"

    # No default on purpose: the API refuses to start without one (see
    # validate_for_api). The worker doesn't sign tokens, so it doesn't need it.
    jwt_secret: str = ""
    jwt_expire_minutes: int = 60

    cors_origins: str = "http://localhost:5173"  # comma-separated, exact origins
    # Optional regex for extra origins, e.g. Cloudflare Pages preview deployments:
    # ^https://[a-z0-9-]+\.my-project\.pages\.dev$
    cors_origin_regex: str | None = None

    # Demo data (python -m app.seed). In production it only runs when
    # SEED_DEMO_DATA=true, and then DEMO_PASSWORD is mandatory.
    seed_demo_data: bool | None = None
    demo_password: str | None = None
    # One-off switch: on the next seed run, set every demo account's password
    # to DEMO_PASSWORD (for a forgotten/changed demo password). Turn off afterwards.
    demo_reset_passwords: bool = False

    @field_validator("database_url")
    @classmethod
    def _normalize_db_url(cls, v: str) -> str:
        return normalize_database_url(v)

    @field_validator("cors_origin_regex")
    @classmethod
    def _blank_regex_to_none(cls, v: str | None) -> str | None:
        return v.strip() or None if v else None

    @model_validator(mode="after")
    def _production_requirements(self) -> "Settings":
        if not self.is_production:
            return self
        missing = [
            name.upper()
            for name in ("database_url", "rabbitmq_url")
            if name not in self.model_fields_set
        ]
        if missing:
            raise ValueError(f"In production these must be set explicitly: {', '.join(missing)}")
        if "localhost" in self.database_url or "localhost" in self.rabbitmq_url:
            raise ValueError("DATABASE_URL / RABBITMQ_URL point at localhost in production")
        return self

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.cors_origins.split(",") if o.strip()]

    @property
    def should_seed_demo_data(self) -> bool:
        if self.seed_demo_data is None:
            return not self.is_production
        return self.seed_demo_data

    def validate_for_api(self) -> None:
        """Checks only the API process needs. Raises RuntimeError with a clear message."""
        problems: list[str] = []
        secret = self.jwt_secret
        if not secret:
            problems.append(
                "JWT_SECRET is not set. Generate one with: "
                'python -c "import secrets; print(secrets.token_urlsafe(48))"'
            )
        elif self.is_production:
            if len(secret) < MIN_JWT_SECRET_LENGTH:
                problems.append(f"JWT_SECRET must be at least {MIN_JWT_SECRET_LENGTH} characters in production")
            if secret in _KNOWN_INSECURE_SECRETS:
                problems.append("JWT_SECRET is a known placeholder/leaked value; generate a new one")

        if self.is_production:
            origins = self.cors_origin_list
            if "cors_origins" not in self.model_fields_set or not origins:
                problems.append("CORS_ORIGINS must list the frontend origin(s) in production")
            if "*" in origins:
                problems.append("CORS_ORIGINS must not be '*' in production")
            for origin in origins:
                if not origin.startswith("https://"):
                    problems.append(f"CORS origin {origin!r} must use https:// in production")

        if problems:
            raise RuntimeError("Invalid configuration:\n- " + "\n- ".join(problems))

    def demo_password_or_raise(self) -> str:
        if self.demo_password:
            if self.is_production and len(self.demo_password) < MIN_DEMO_PASSWORD_LENGTH:
                raise RuntimeError(f"DEMO_PASSWORD must be at least {MIN_DEMO_PASSWORD_LENGTH} characters in production")
            return self.demo_password
        if self.is_production:
            raise RuntimeError("SEED_DEMO_DATA=true in production requires DEMO_PASSWORD")
        return "password123"  # local development only


@lru_cache
def get_settings() -> Settings:
    return Settings()
