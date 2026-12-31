import hashlib
import hmac
import logging
import secrets

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response, status
from psycopg.errors import UniqueViolation

from ..config import get_settings
from ..ratelimit import RateLimiter, client_key
from ..schemas import (ChangePasswordRequest, ConfirmEmailRequest, DeleteAccountRequest, ForgotPasswordRequest, LoginRequest,
                       MessageResponse, RegisterRequest, RegisterResponse, ResetPasswordRequest, TokenResponse, UpdateUserRequest,
                       User)
from ..security import CurrentUser, Db, create_access_token, hash_password, verify_password
from ..services import mailer

log = logging.getLogger("pharmaassist.mail")
router = APIRouter(prefix="/api", tags=["accounts"])
auth_limiter = RateLimiter("auth", get_settings().auth_rate_per_minute)
reset_limiter = RateLimiter("reset-email", 3)
code_limiter = RateLimiter("email-code", 3)            # codes sent to one address in a minute
WRONG_TRIES = 5                                         # then the code stops working
IN_WINDOW = "The code could not be emailed. It is in the server's black window."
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


def _address(email: str) -> str:
    return hashlib.sha256(email.encode()).hexdigest()


def _code_hash(user_id, code: str) -> bytes:
    """Six digits are quickly guessed from a plain hash, so the server's secret goes into it."""
    return hmac.new(get_settings().jwt_secret.encode(), f"email-code:{user_id}:{code}".encode(), hashlib.sha256).digest()


def _send_code(conn, user: dict) -> bool:
    """Email a new code; the one before stops working. The reply waits for the mail server, so that the page never
    says a code is on its way when it is not. On the person's own computer a code that cannot be emailed is written
    in the server's window instead, so that a demo works without internet. True when it was emailed."""
    minutes, code = get_settings().email_code_minutes, f"{secrets.randbelow(10 ** 6):06d}"
    conn.execute(
        """INSERT INTO app.email_codes (user_id, code_hash, expires_at) VALUES (%s, %s, clock_timestamp() + make_interval(mins => %s))
           ON CONFLICT (user_id) DO UPDATE SET code_hash = EXCLUDED.code_hash, expires_at = EXCLUDED.expires_at,
                                               created_at = clock_timestamp(), wrong_tries = 0""",
        (user["user_id"], _code_hash(user["user_id"], code), minutes))
    try:
        mailer.send_code(user["email"], user["display_name"], user["language"], code, minutes)
    except mailer.MailError as exc:
        if get_settings().on_this_computer:
            log.warning("The email did not go out. The code for %s is  %s", user["email"], code)
            return False
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "The code could not be emailed. Check the address, or try again shortly.") from exc
    return get_settings().mail_mode == "smtp" or not get_settings().on_this_computer


@router.post("/auth/register", response_model=RegisterResponse, status_code=status.HTTP_201_CREATED, summary="Create an account")
def register(body: RegisterRequest, conn: Db, request: Request):
    """The account works after the six digits sent to its email go to `/auth/confirm-email`. An address that was never
    confirmed can be registered again: the newest details and code count. Unconfirmed accounts are removed after two days."""
    auth_limiter.check(client_key(request))
    settings, email = get_settings(), body.email.lower()
    conn.execute("DELETE FROM app.users WHERE email_verified_at IS NULL AND created_at < now() - interval '2 days'")
    details = (hash_password(body.password), body.display_name.strip(), body.language)
    try:
        user = conn.execute(
            """INSERT INTO app.users (password_hash, display_name, language, email, email_verified_at)
               VALUES (%s, %s, %s, %s, CASE WHEN %s THEN NULL ELSE now() END)
               ON CONFLICT (email) DO UPDATE SET password_hash = EXCLUDED.password_hash, display_name = EXCLUDED.display_name,
                                                 language = EXCLUDED.language, updated_at = now()
               WHERE app.users.email_verified_at IS NULL
               RETURNING user_id, email, display_name, language, email_verified_at""",
            (*details, email, settings.confirm_email),
        ).fetchone()
    except UniqueViolation:                                 # two requests at the same moment
        user = None
    if user is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists")
    if user["email_verified_at"]:
        return {"status": "signed_in", "email": email, **_token(_user(conn, user["user_id"]))}
    code_limiter.check(_address(email))
    return {"status": "confirm_email", "email": email, "code_in_window": not _send_code(conn, user), "code_minutes": settings.email_code_minutes}


@router.post("/auth/confirm-email", response_model=TokenResponse, summary="Finish creating an account with the emailed code")
def confirm_email(body: ConfirmEmailRequest, conn: Db, request: Request):
    """The right code turns the account on and signs in. After five wrong ones a new code is needed."""
    auth_limiter.check(client_key(request))
    row = conn.execute(
        """SELECT u.user_id, c.code_hash, c.wrong_tries, c.expires_at > clock_timestamp() AS live
           FROM app.users u JOIN app.email_codes c USING (user_id) WHERE u.email = %s AND u.email_verified_at IS NULL FOR UPDATE OF c""",
        (body.email.lower(),)).fetchone()
    if row is None or not row["live"] or row["wrong_tries"] >= WRONG_TRIES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "This code no longer works. Ask for a new one.")
    code = "".join(c for c in body.code if c.isdigit())
    if not hmac.compare_digest(bytes(row["code_hash"]), _code_hash(row["user_id"], code)):
        conn.execute("UPDATE app.email_codes SET wrong_tries = wrong_tries + 1 WHERE user_id = %s", (row["user_id"],))
        conn.commit()                                       # the error below would undo the count
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "That code is not right. Check the email and try again.")
    _confirmed(conn, row["user_id"])
    return _token(_user(conn, row["user_id"]))


def _confirmed(conn, user_id) -> None:
    conn.execute("UPDATE app.users SET email_verified_at = COALESCE(email_verified_at, now()) WHERE user_id = %s", (user_id,))
    conn.execute("DELETE FROM app.email_codes WHERE user_id = %s", (user_id,))
    if owner := get_settings().owner_email.strip():
        conn.execute("""INSERT INTO pharma.staff_members (actor_id, staff_role, active)
                        SELECT user_id::text, 'pharmacist', true FROM app.users WHERE user_id = %s AND lower(email) = lower(%s)
                        ON CONFLICT (actor_id) DO NOTHING""", (user_id, owner))


@router.post("/auth/resend-code", response_model=MessageResponse, status_code=status.HTTP_202_ACCEPTED, summary="Email a new code")
def resend_code(body: ForgotPasswordRequest, conn: Db, request: Request):
    """Answers the same way whether or not an account waits for this address."""
    auth_limiter.check(client_key(request))
    email = body.email.lower()
    code_limiter.check(_address(email))
    user = conn.execute("SELECT user_id, email, display_name, language FROM app.users WHERE email = %s AND email_verified_at IS NULL", (email,)).fetchone()
    if user:
        if not _send_code(conn, user):
            return {"detail": IN_WINDOW}
    return {"detail": "If an account waits for this address, a new code is on its way."}


@router.post("/auth/login", response_model=TokenResponse)
def login(body: LoginRequest, conn: Db, request: Request):
    """403 when the email of the account is not confirmed yet: a new code is sent and goes to `/auth/confirm-email`."""
    auth_limiter.check(client_key(request))
    row = conn.execute("SELECT user_id, email, display_name, language, password_hash, email_verified_at FROM app.users WHERE email = %s",
                       (body.email.lower(),)).fetchone()
    valid = verify_password(body.password, row["password_hash"] if row else _DUMMY_HASH)
    if row is None or not valid:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Email or password is incorrect")
    if row["email_verified_at"] is None:
        code_limiter.check(_address(row["email"]))
        emailed = _send_code(conn, row)
        conn.commit()                                       # the error below would undo the new code
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Confirm your email first. We sent you a new code." if emailed else IN_WINDOW)
    return _token(_user(conn, row["user_id"]))


def _send_reset(email: str, name: str, language: str, token: str, minutes: int) -> None:
    link = f"{get_settings().page}#reset?token={token}"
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
    reset_limiter.check(_address(email))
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
    _confirmed(conn, row["user_id"])                        # the link only went to that address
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
