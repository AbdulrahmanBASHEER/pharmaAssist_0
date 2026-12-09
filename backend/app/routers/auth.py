import hashlib
import secrets

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response, status
from psycopg.errors import UniqueViolation

from ..config import get_settings
from ..ratelimit import RateLimiter, client_key
from ..schemas import (ChangePasswordRequest, DeleteAccountRequest, ForgotPasswordRequest, LoginRequest,
                       MessageResponse, RegisterRequest, ResetPasswordRequest, TokenResponse, UpdateUserRequest,
                       User)
from ..security import CurrentUser, Db, create_access_token, hash_password, verify_password
from ..services import mailer

router = APIRouter(prefix="/api", tags=["accounts"])
auth_limiter = RateLimiter("auth", get_settings().auth_rate_per_minute)
reset_limiter = RateLimiter("reset-email", 3)
_RESET_SENT = "If an account exists for that email, a reset link is on its way."
_DUMMY_HASH = hash_password("timing-equaliser-not-a-real-password")

_USER_COLUMNS = """u.user_id, u.email, u.display_name, u.language, u.save_history, u.notify_label_changes,
                   u.notify_feedback_replies, u.created_at, u.token_version, s.staff_role"""


def _user(conn, user_id) -> dict:
    return conn.execute(
        f"""SELECT {_USER_COLUMNS} FROM app.users AS u
            LEFT JOIN pharma.staff_members AS s ON s.actor_id = u.user_id::text AND s.active
            WHERE u.user_id = %s""",
        (user_id,),
    ).fetchone()


def _token(user: dict) -> dict:
    token, lifetime = create_access_token(user["user_id"], user["token_version"])
    return {"access_token": token, "expires_in": lifetime, "user": user}


@router.post("/auth/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(body: RegisterRequest, conn: Db, request: Request):
    auth_limiter.check(client_key(request))
    try:
        user_id = conn.execute(
            """INSERT INTO app.users (email, password_hash, display_name, language)
               VALUES (%s, %s, %s, %s) RETURNING user_id""",
            (body.email.lower(), hash_password(body.password), body.display_name.strip(), body.language),
        ).fetchone()["user_id"]
    except UniqueViolation as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists") from exc
    return _token(_user(conn, user_id))


@router.post("/auth/login", response_model=TokenResponse)
def login(body: LoginRequest, conn: Db, request: Request):
    auth_limiter.check(client_key(request))
    row = conn.execute("SELECT user_id, password_hash FROM app.users WHERE email = %s",
                       (body.email.lower(),)).fetchone()
    valid = verify_password(body.password, row["password_hash"] if row else _DUMMY_HASH)
    if row is None or not valid:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Email or password is incorrect")
    return _token(_user(conn, row["user_id"]))


def _send_reset(email: str, name: str, language: str, token: str, minutes: int) -> None:
    link = f"{get_settings().app_base_url.rstrip('/')}/prototype/#reset?token={token}"
    try:
        mailer.send_password_reset(email, name, language, link, minutes)
    except mailer.MailError:
        pass  # already logged; the person can ask again


@router.post("/auth/forgot-password", response_model=MessageResponse, status_code=status.HTTP_202_ACCEPTED,
             summary="Email a password reset link")
def forgot_password(body: ForgotPasswordRequest, conn: Db, request: Request, background: BackgroundTasks):
    """Always answers the same way, so the response never shows whether an account exists. The email
    is sent after the response. Only the newest link works, for RESET_TOKEN_MINUTES."""
    auth_limiter.check(client_key(request))
    email = body.email.lower()
    reset_limiter.check(hashlib.sha256(email.encode()).hexdigest())
    row = conn.execute("SELECT user_id, display_name, language FROM app.users WHERE email = %s",
                       (email,)).fetchone()
    if row is not None:
        minutes = get_settings().reset_token_minutes
        token = secrets.token_urlsafe(32)
        conn.execute("UPDATE app.password_resets SET used_at = clock_timestamp() WHERE user_id = %s AND used_at IS NULL",
                     (row["user_id"],))
        conn.execute(
            """INSERT INTO app.password_resets (token_hash, user_id, expires_at)
               VALUES (%s, %s, clock_timestamp() + make_interval(mins => %s))""",
            (hashlib.sha256(token.encode()).digest(), row["user_id"], minutes),
        )
        background.add_task(_send_reset, email, row["display_name"], row["language"], token, minutes)
    return {"detail": _RESET_SENT}


@router.post("/auth/reset-password", response_model=TokenResponse, summary="Set a new password with a reset link")
def reset_password(body: ResetPasswordRequest, conn: Db, request: Request):
    """Uses the token from the emailed link once, sets the new password, signs out every other
    session and returns a fresh access token."""
    auth_limiter.check(client_key(request))
    row = conn.execute(
        """UPDATE app.password_resets SET used_at = clock_timestamp()
           WHERE token_hash = %s AND used_at IS NULL AND expires_at > clock_timestamp()
           RETURNING user_id""",
        (hashlib.sha256(body.token.encode()).digest(),),
    ).fetchone()
    if row is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This reset link is invalid, used or expired. Ask for a new one.")
    _set_password(conn, row["user_id"], body.new_password)
    conn.execute("UPDATE app.password_resets SET used_at = clock_timestamp() WHERE user_id = %s AND used_at IS NULL",
                 (row["user_id"],))
    return _token(_user(conn, row["user_id"]))


def _set_password(conn, user_id, password: str) -> None:
    conn.execute(
        """UPDATE app.users SET password_hash = %s, password_changed_at = clock_timestamp(),
                  token_version = token_version + 1, updated_at = now()
           WHERE user_id = %s""",
        (hash_password(password), user_id),
    )


@router.get("/me", response_model=User)
def me(user: CurrentUser):
    return user


@router.patch("/me", response_model=User)
def update_me(body: UpdateUserRequest, user: CurrentUser, conn: Db):
    changes = body.model_dump(exclude_none=True)
    if changes:
        assignments = ", ".join(f"{column} = %({column})s" for column in changes)
        conn.execute(f"UPDATE app.users SET {assignments}, updated_at = now() WHERE user_id = %(user_id)s",
                     {**changes, "user_id": user["user_id"]})
    return _user(conn, user["user_id"])


@router.post("/me/password", response_model=TokenResponse)
def change_password(body: ChangePasswordRequest, user: CurrentUser, conn: Db):
    """Changes the password, signs out every other session and returns a new token for this one."""
    stored = conn.execute("SELECT password_hash FROM app.users WHERE user_id = %s",
                          (user["user_id"],)).fetchone()["password_hash"]
    if not verify_password(body.current_password, stored):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Current password is incorrect")
    _set_password(conn, user["user_id"], body.new_password)
    return _token(_user(conn, user["user_id"]))


@router.delete("/me", status_code=status.HTTP_204_NO_CONTENT)
def delete_me(body: DeleteAccountRequest, user: CurrentUser, conn: Db):
    """Deletes the account with its conversations, searches, saved medicines and feedback."""
    stored = conn.execute("SELECT password_hash FROM app.users WHERE user_id = %s",
                          (user["user_id"],)).fetchone()["password_hash"]
    if not verify_password(body.password, stored):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Password is incorrect")
    if user["staff_role"]:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "Staff accounts keep review history; ask an admin to deactivate the role first")
    conn.execute("DELETE FROM app.users WHERE user_id = %s", (user["user_id"],))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
