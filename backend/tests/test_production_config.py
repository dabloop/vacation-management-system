"""Production configuration guards, publish retries and worker reconnects."""

import pika
import pytest

from app.config import Settings, normalize_database_url
from app.messaging import publish_safely
from app import worker

PROD = {
    "environment": "production",
    "database_url": "postgresql://u:p@db.internal:5432/vacation",
    "rabbitmq_url": "amqps://u:p@broker.example.com/vhost",
    "jwt_secret": "s" * 48,
    "cors_origins": "https://timeoff.pages.dev",
}


def _settings(**overrides) -> Settings:
    return Settings(_env_file=None, **{**PROD, **overrides})


@pytest.mark.parametrize(
    "url",
    ["postgres://u:p@h:5432/d", "postgresql://u:p@h:5432/d", "postgresql+psycopg://u:p@h:5432/d"],
)
def test_database_url_is_normalized_to_psycopg3(url):
    assert normalize_database_url(url) == "postgresql+psycopg://u:p@h:5432/d"


def test_valid_production_settings_pass():
    _settings().validate_for_api()


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({"jwt_secret": ""}, "JWT_SECRET is not set"),
        ({"jwt_secret": "short"}, "at least 32"),
        ({"jwt_secret": "wshK392A43tiF54QqdpQMn6wy8NCEaWZsAwrZ0892HRooRLs5yhUByztKMdsMb"}, "leaked"),
        ({"cors_origins": "*"}, "must not be '*'"),
        ({"cors_origins": "http://timeoff.pages.dev"}, "https://"),
    ],
)
def test_insecure_production_settings_are_rejected(overrides, message):
    with pytest.raises(RuntimeError, match=message):
        _settings(**overrides).validate_for_api()


def test_production_requires_explicit_connection_strings(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("RABBITMQ_URL", raising=False)
    with pytest.raises(ValueError, match="DATABASE_URL, RABBITMQ_URL"):
        Settings(_env_file=None, environment="production", jwt_secret="s" * 48)


def test_development_requires_a_jwt_secret_too():
    with pytest.raises(RuntimeError, match="JWT_SECRET is not set"):
        Settings(_env_file=None, jwt_secret="").validate_for_api()


def test_production_seed_needs_opt_in_and_strong_password():
    assert _settings().should_seed_demo_data is False
    with pytest.raises(RuntimeError, match="requires DEMO_PASSWORD"):
        _settings(seed_demo_data=True).demo_password_or_raise()
    with pytest.raises(RuntimeError, match="at least 8"):
        _settings(seed_demo_data=True, demo_password="short").demo_password_or_raise()
    assert _settings(seed_demo_data=True, demo_password="long-enough-pw").demo_password_or_raise()


@pytest.mark.parametrize(
    "overrides, message",
    [
        ({}, "PEOPLE_API_URL is not set"),
        ({"people_api_url": "not a url"}, "valid http"),
        ({"people_api_url": "http://people.example.com"}, "https://"),
        ({"people_api_url": "https://localhost:8001"}, "local address or the mock"),
        ({"people_api_url": "https://127.0.0.1"}, "local address or the mock"),
        ({"people_api_url": "https://people-mock:8001"}, "local address or the mock"),
        ({"people_api_url": "https://u:p@people.example.com"}, "credentials"),
        ({"people_api_url": "https://p.example.com", "people_timeout_seconds": 50}, "PEOPLE_LEASE_SECONDS"),
    ],
)
def test_people_worker_rejects_bad_production_settings(overrides, message):
    with pytest.raises(RuntimeError, match=message):
        _settings(**{"people_api_url": None, **overrides}).validate_for_people_worker()


def test_people_worker_accepts_a_real_url_and_hides_the_token():
    settings = _settings(people_api_url="https://people.example.com", people_api_token="s3cret")
    settings.validate_for_people_worker()
    assert "s3cret" not in repr(settings)


def test_people_url_has_no_default_even_in_development():
    with pytest.raises(RuntimeError, match="PEOPLE_API_URL is not set"):
        Settings(_env_file=None, people_api_url="").validate_for_people_worker()
    Settings(_env_file=None, people_api_url="http://localhost:8001").validate_for_people_worker()


def test_api_starts_without_the_people_integration():
    """Approvals must keep working (and queueing) while People isn't configured."""
    _settings(people_api_url=None).validate_for_api()


class FlakyPublisher:
    def __init__(self, failures: int):
        self.failures, self.calls = failures, 0

    def publish(self, queue, event):
        self.calls += 1
        if self.calls <= self.failures:
            raise pika.exceptions.AMQPConnectionError("down")


def test_publish_retries_until_broker_is_back():
    pub, sleeps = FlakyPublisher(failures=2), []
    assert publish_safely(pub, "q", {"type": "t"}, sleep=sleeps.append) is True
    assert pub.calls == 3 and sleeps == [0.5, 2.0]


def test_publish_gives_up_without_raising():
    pub = FlakyPublisher(failures=99)
    assert publish_safely(pub, "q", {"type": "t"}, sleep=lambda _: None) is False
    assert pub.calls == 4


def test_worker_reconnects_with_exponential_backoff():
    def refuse(_params):
        raise pika.exceptions.AMQPConnectionError("refused")

    sleeps: list[float] = []
    worker.run(connect=refuse, sleep=sleeps.append, max_iterations=7)
    assert sleeps == [1, 2, 4, 8, 16, 30, 30]


def test_worker_exits_cleanly_on_sigterm():
    class Conn:
        is_open = True
        closed = False

        def channel(self):
            raise worker._Shutdown("SIGTERM")

        def close(self):
            Conn.closed = True

    sleeps: list[float] = []
    worker.run(connect=lambda _p: Conn(), sleep=sleeps.append, max_iterations=5)
    assert Conn.closed and sleeps == []


def test_seed_can_reset_demo_passwords(db, monkeypatch):
    from app import seed as seed_module
    from app.config import get_settings
    from app.models import User
    from app.security import verify_password

    monkeypatch.setenv("SEED_DEMO_DATA", "true")
    monkeypatch.setenv("DEMO_PASSWORD", "first-password")
    get_settings.cache_clear()
    try:
        seed_module.seed()
        monkeypatch.setenv("DEMO_PASSWORD", "second-password")
        get_settings.cache_clear()
        seed_module.seed()  # users exist, no reset flag: unchanged
        user = db.query(User).filter_by(email="manager@company.test").one()
        assert verify_password("first-password", user.password_hash)

        monkeypatch.setenv("DEMO_RESET_PASSWORDS", "true")
        get_settings.cache_clear()
        seed_module.seed()
        db.expire_all()
        user = db.query(User).filter_by(email="manager@company.test").one()
        assert verify_password("second-password", user.password_hash)
    finally:
        get_settings.cache_clear()
