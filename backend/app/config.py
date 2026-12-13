"""Typed application settings, read from environment variables (or backend/.env).

pydantic-settings validates types at startup, so a missing or malformed
setting fails fast instead of crashing later in the middle of a request.
"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://vacation:vacation@localhost:5432/vacation"
    rabbitmq_url: str = "amqp://vacation:vacation@localhost:5672/"
    jwt_secret: str = "wshK392A43tiF54QqdpQMn6wy8NCEaWZsAwrZ0892HRooRLs5yhUByztKMdsMb" 
    jwt_expire_minutes: int = 60
    cors_origins: str = "http://localhost:5173"  # comma-separated

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
