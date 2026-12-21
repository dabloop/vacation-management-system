"""Password hashing and JWT helpers.

Passwords: argon2id via pwdlib. A slow, salted, memory-hard hash, so a leaked
DB can't be cheaply brute-forced. We never store or log the plain password.

JWT: a signed (HS256), NOT encrypted, token. Anyone can read the payload, but
nobody can change it without the secret. So: put an id in it, never secrets.
The token is stateless: the server doesn't store sessions, it just verifies the
signature + expiry. Trade-off: you can't "revoke" a token before it expires
(mitigation: short expiry; production would add refresh tokens or a denylist).
"""

from datetime import UTC, datetime, timedelta
from typing import Any

import jwt
from pwdlib import PasswordHash

from app.config import get_settings

ALGORITHM = "HS256"

_password_hash = PasswordHash.recommended()  # argon2id with sane defaults

# Used when the email doesn't exist, so login takes the same time whether or
# not the user exists (prevents discovering valid emails via response timing).
_DUMMY_HASH = _password_hash.hash("dummy-password-for-timing")


def hash_password(plain: str) -> str:
    return _password_hash.hash(plain)


def verify_password(plain: str, hashed: str | None) -> bool:
    if hashed is None:
        _password_hash.verify(plain, _DUMMY_HASH)
        return False
    return _password_hash.verify(plain, hashed)


def _secret() -> str:
    # Defense in depth: main.py already refuses to start without a secret,
    # but never sign or verify with an empty key (e.g. from a script).
    secret = get_settings().jwt_secret
    if not secret:
        raise RuntimeError("JWT_SECRET is not set")
    return secret


def create_access_token(user_id: int, expires_in: timedelta | None = None) -> str:
    settings = get_settings()
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),  # "subject": who the token is about (must be a string per the JWT spec)
        "iat": now,
        "exp": now + (expires_in or timedelta(minutes=settings.jwt_expire_minutes)),
    }
    return jwt.encode(payload, _secret(), algorithm=ALGORITHM)


def decode_access_token(token: str) -> dict[str, Any]:
    """Raises jwt.InvalidTokenError (bad signature, expired, malformed...)."""
    # algorithms=[...] is required: never let the token header pick the algorithm.
    return jwt.decode(token, _secret(), algorithms=[ALGORITHM])
