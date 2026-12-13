"""Auth dependencies: who is calling (authN) and are they allowed (authZ).

401 Unauthorized = "I don't know who you are" (missing/invalid/expired token).
403 Forbidden    = "I know who you are, and you're not allowed to do this".
"""

from collections.abc import Callable

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Role, User
from app.security import decode_access_token

# Reads "Authorization: Bearer <token>". auto_error=False so *we* return a
# consistent 401 (FastAPI's default here would be 403, which is semantically wrong).
_bearer = HTTPBearer(auto_error=False)


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> User:
    if credentials is None:
        raise _unauthorized("Not authenticated")

    try:
        payload = decode_access_token(credentials.credentials)
        user_id = int(payload["sub"])
    except (jwt.InvalidTokenError, KeyError, ValueError):
        raise _unauthorized("Invalid or expired token") from None

    # The role is read from the DB, not trusted from the token, so a role
    # change or a deleted user takes effect immediately.
    user = db.get(User, user_id)
    if user is None:
        raise _unauthorized("User no longer exists")
    return user


def require_role(*roles: Role) -> Callable[..., User]:
    """Dependency factory: `Depends(require_role(Role.MANAGER))`."""

    def checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="You don't have permission to perform this action",
            )
        return user

    return checker


require_employee = require_role(Role.EMPLOYEE)
require_manager = require_role(Role.MANAGER)
