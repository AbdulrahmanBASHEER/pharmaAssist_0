import base64
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from typing import Annotated
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg import Connection

from .config import get_settings
from .db import get_db

# scrypt parameters (RFC 7914 interactive-login profile)
_N, _R, _P, _DKLEN = 2**14, 8, 1, 32

bearer = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=_DKLEN)
    encode = lambda b: base64.b64encode(b).decode()  # noqa: E731
    return f"scrypt${_N}${_R}${_P}${encode(salt)}${encode(digest)}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        expected = base64.b64decode(digest)
        actual = hashlib.scrypt(
            password.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r), p=int(p),
            dklen=len(expected),
        )
        return hmac.compare_digest(actual, expected)
    except (ValueError, TypeError):
        return False


def create_access_token(user_id: UUID, token_version: int = 0) -> tuple[str, int]:
    settings = get_settings()
    lifetime = settings.access_token_minutes * 60
    now = datetime.now(timezone.utc)
    payload = {"sub": str(user_id), "ver": token_version, "iat": now, "exp": now + timedelta(seconds=lifetime)}
    token = jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)
    return token, lifetime


def _invalid_token() -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token",
                         headers={"WWW-Authenticate": "Bearer"})


def _decode(token: str) -> tuple[UUID, int]:
    settings = get_settings()
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[settings.jwt_algorithm],
                             options={"require": ["sub", "iat", "exp"]})
        return UUID(payload["sub"]), int(payload.get("ver", 0))
    except (jwt.PyJWTError, KeyError, ValueError, TypeError) as exc:
        raise _invalid_token() from exc


def _load_user(conn: Connection, user_id: UUID) -> dict | None:
    return conn.execute(
        """SELECT u.user_id, u.email, u.display_name, u.language, u.save_history,
                  u.notify_label_changes, u.notify_feedback_replies, u.created_at, u.token_version,
                  s.staff_role
           FROM app.users AS u
           LEFT JOIN pharma.staff_members AS s ON s.actor_id = u.user_id::text AND s.active
           WHERE u.user_id = %s""",
        (user_id,),
    ).fetchone()


def optional_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    conn: Annotated[Connection, Depends(get_db, scope="function")],
) -> dict | None:
    """The signed-in user, or None for a guest. A bad token is an error, not a guest."""
    if credentials is None:
        return None
    user_id, version = _decode(credentials.credentials)
    user = _load_user(conn, user_id)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Account not found",
                            headers={"WWW-Authenticate": "Bearer"})
    if user.pop("token_version") != version:
        raise _invalid_token()  # signed in before the password was changed or reset
    return user


def current_user(user: Annotated[dict | None, Depends(optional_user)]) -> dict:
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in to use this feature",
                            headers={"WWW-Authenticate": "Bearer"})
    return user


def require_staff(*roles: str):
    def checker(user: Annotated[dict, Depends(current_user)]) -> dict:
        if user["staff_role"] not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "This action needs a staff role: " + ", ".join(roles))
        return user

    return checker


OptionalUser = Annotated[dict | None, Depends(optional_user)]
CurrentUser = Annotated[dict, Depends(current_user)]
Db = Annotated[Connection, Depends(get_db, scope="function")]      # "function": saved before the reply goes out, not after
