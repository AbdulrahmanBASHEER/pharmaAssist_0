from fastapi import APIRouter, HTTPException, Request, Response, status
from psycopg.errors import UniqueViolation

from ..config import get_settings
from ..ratelimit import RateLimiter, client_key
from ..schemas import (ChangePasswordRequest, DeleteAccountRequest, LoginRequest, RegisterRequest,
                       TokenResponse, UpdateUserRequest, User)
from ..security import CurrentUser, Db, create_access_token, hash_password, verify_password

router = APIRouter(prefix="/api", tags=["accounts"])
auth_limiter = RateLimiter(get_settings().auth_rate_per_minute)
_DUMMY_HASH = hash_password("timing-equaliser-not-a-real-password")

_USER_COLUMNS = """u.user_id, u.email, u.display_name, u.language, u.save_history, u.notify_label_changes,
                   u.notify_feedback_replies, u.created_at, s.staff_role"""


def _user(conn, user_id) -> dict:
    return conn.execute(
        f"""SELECT {_USER_COLUMNS} FROM app.users AS u
            LEFT JOIN pharma.staff_members AS s ON s.actor_id = u.user_id::text AND s.active
            WHERE u.user_id = %s""",
        (user_id,),
    ).fetchone()


def _token(user: dict) -> dict:
    token, lifetime = create_access_token(user["user_id"])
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


@router.post("/me/password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(body: ChangePasswordRequest, user: CurrentUser, conn: Db):
    stored = conn.execute("SELECT password_hash FROM app.users WHERE user_id = %s",
                          (user["user_id"],)).fetchone()["password_hash"]
    if not verify_password(body.current_password, stored):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Current password is incorrect")
    conn.execute("UPDATE app.users SET password_hash = %s, updated_at = now() WHERE user_id = %s",
                 (hash_password(body.new_password), user["user_id"]))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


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
