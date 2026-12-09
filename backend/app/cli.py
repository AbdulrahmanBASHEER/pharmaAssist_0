"""Administrative commands.

    python -m app.cli create-user --email admin@example.com --name "Admin" --role admin
    python -m app.cli grant --email pharmacist@example.com --role pharmacist
    python -m app.cli dev-publish --pharmacist dev-pharmacist@example.com --admin dev-admin@example.com

`dev-publish` is for development and demo databases only: it records an "accepted" review and a
publication for the newest version of every imported label so the public API has content. It is
not a clinical review.
"""

import argparse
import getpass
import sys

import psycopg
from psycopg.rows import dict_row

from .config import get_settings
from .security import hash_password

DEV_NOTE = "Development data load: bulk publication for testing, not a clinical pharmacist review."


def _connect():
    return psycopg.connect(get_settings().database_url, row_factory=dict_row)


def _user_id(conn, email: str):
    row = conn.execute("SELECT user_id FROM app.users WHERE email = %s", (email.lower(),)).fetchone()
    return row["user_id"] if row else None


def create_user(args) -> None:
    password = args.password or getpass.getpass("Password (8+ characters): ")
    if len(password) < 8:
        sys.exit("Password must have at least 8 characters")
    with _connect() as conn:
        if _user_id(conn, args.email):
            sys.exit(f"An account already exists for {args.email}")
        user_id = conn.execute(
            "INSERT INTO app.users (email, password_hash, display_name) VALUES (%s, %s, %s) RETURNING user_id",
            (args.email.lower(), hash_password(password), args.name),
        ).fetchone()["user_id"]
        if args.role:
            conn.execute("INSERT INTO pharma.staff_members (actor_id, staff_role) VALUES (%s, %s)",
                         (str(user_id), args.role))
    print(f"Created {args.email} ({user_id})" + (f" as {args.role}" if args.role else ""))


def grant(args) -> None:
    with _connect() as conn:
        user_id = _user_id(conn, args.email)
        if not user_id:
            sys.exit(f"No account for {args.email}")
        conn.execute(
            """INSERT INTO pharma.staff_members (actor_id, staff_role, active) VALUES (%s, %s, %s)
               ON CONFLICT (actor_id) DO UPDATE SET staff_role = EXCLUDED.staff_role, active = EXCLUDED.active""",
            (str(user_id), args.role, not args.deactivate),
        )
    print(f"{args.email}: {args.role}" + (" (inactive)" if args.deactivate else ""))


def dev_publish(args) -> None:
    with _connect() as conn:
        pharmacist, admin = _user_id(conn, args.pharmacist), _user_id(conn, args.admin)
        if not pharmacist or not admin:
            sys.exit("Create both accounts first with create-user --role pharmacist / --role admin")
        labels = conn.execute(
            """SELECT DISTINCT ON (v.set_id) v.label_id
               FROM pharma.label_versions v
               LEFT JOIN pharma.label_publications p ON p.set_id = v.set_id
               WHERE p.label_id IS NULL OR p.label_id <> v.label_id
               ORDER BY v.set_id, v.effective_date DESC, v.version DESC"""
        ).fetchall()
        published = 0
        for row in labels:
            with conn.transaction():
                live = conn.execute(
                    """SELECT 1 FROM pharma.label_publications p JOIN pharma.label_versions l ON l.label_id = p.label_id
                       JOIN pharma.label_versions c ON c.set_id = l.set_id AND c.label_id = %s
                       WHERE (l.effective_date, l.version) >= (c.effective_date, c.version)""",
                    (row["label_id"],)).fetchone()
                if live:
                    continue
                review_id = conn.execute("SELECT pharma.review_label(%s, %s, 'accepted', %s) AS id",
                                         (row["label_id"], str(pharmacist), DEV_NOTE)).fetchone()["id"]
                conn.execute("SELECT pharma.publish_label(%s, %s, %s, %s)",
                             (row["label_id"], review_id, str(admin), DEV_NOTE))
                published += 1
    print(f"Published {published} label versions for development.")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="PharmaAssist administration")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("create-user", help="Create an account, optionally with a staff role")
    p.add_argument("--email", required=True)
    p.add_argument("--name", required=True)
    p.add_argument("--password", help="Prompted when omitted")
    p.add_argument("--role", choices=["pharmacist", "admin"])
    p.set_defaults(func=create_user)

    p = sub.add_parser("grant", help="Give an existing account a staff role")
    p.add_argument("--email", required=True)
    p.add_argument("--role", choices=["pharmacist", "admin"], required=True)
    p.add_argument("--deactivate", action="store_true")
    p.set_defaults(func=grant)

    p = sub.add_parser("dev-publish", help="Development only: review and publish every imported label")
    p.add_argument("--pharmacist", required=True, help="Email of a pharmacist account")
    p.add_argument("--admin", required=True, help="Email of an admin account")
    p.set_defaults(func=dev_publish)

    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
