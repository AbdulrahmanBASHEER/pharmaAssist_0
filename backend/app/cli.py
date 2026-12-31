"""Administrative commands.

    python -m app.cli create-user --email admin@example.com --name "Admin" --role admin
    python -m app.cli grant --email pharmacist@example.com --role pharmacist
    python -m app.cli dev-publish --pharmacist dev-pharmacist@example.com --admin dev-admin@example.com
    python -m app.cli import-offers --file offers.csv --by pharmacist@example.com
    python -m app.cli test-email --to you@example.com
    python -m app.cli test-ai
    python -m app.cli load-palestine
    python -m app.cli export-photos --to photos
    python -m app.cli propose-curation --file interactions.csv --by pharmacist@example.com

`dev-publish` is for development and demo databases only: it records an "accepted" review and a
publication for the newest version of every imported label so the public API has content. It is
not a clinical review.
"""

import argparse
import csv
import getpass
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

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
            "INSERT INTO app.users (email, password_hash, display_name, email_verified_at) VALUES (%s, %s, %s, now()) RETURNING user_id",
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


def publish_newest(conn, pharmacist: str, admin: str, only: list[str] | None = None) -> int:
    """Publish the newest version of every imported label, or of `only` these, for development."""
    labels = conn.execute(
        """SELECT DISTINCT ON (v.set_id) v.label_id
           FROM pharma.label_versions v
           LEFT JOIN pharma.label_publications p ON p.set_id = v.set_id
           WHERE (p.label_id IS NULL OR p.label_id <> v.label_id) AND (%(only)s::uuid[] IS NULL OR v.label_id = ANY(%(only)s::uuid[]))
           ORDER BY v.set_id, v.effective_date DESC, v.version DESC""", {"only": only}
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
                                     (row["label_id"], pharmacist, DEV_NOTE)).fetchone()["id"]
            conn.execute("SELECT pharma.publish_label(%s, %s, %s, %s)", (row["label_id"], review_id, admin, DEV_NOTE))
            published += 1
    return published


def dev_publish(args) -> None:
    with _connect() as conn:
        pharmacist, admin = _user_id(conn, args.pharmacist), _user_id(conn, args.admin)
        if not pharmacist or not admin:
            sys.exit("Create both accounts first with create-user --role pharmacist / --role admin")
        published = publish_newest(conn, str(pharmacist), str(admin))
    print(f"Published {published} label versions for development.")


def _rows(path: str, required: set[str]):
    with open(path, newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        missing = required - set(reader.fieldnames or [])
        if missing:
            sys.exit(f"{path} is missing columns: {', '.join(sorted(missing))}")
        for line, row in enumerate(reader, start=2):
            yield line, {k: (v or "").strip() for k, v in row.items() if k}


def _staff_actor(conn, email: str) -> str:
    user_id = _user_id(conn, email)
    if not user_id:
        sys.exit(f"No account for {email}")
    return str(user_id)


def import_offers(args) -> None:
    """CSV columns: medicine_id, pharmacy_name, source_url, and optionally city, country_code (PS),
    availability (available, unavailable, unknown), price, currency, observed_at (ISO 8601, default now)."""
    count = 0
    with _connect() as conn:
        actor = _staff_actor(conn, args.by)
        for line, row in _rows(args.file, {"medicine_id", "pharmacy_name", "source_url"}):
            price = float(row["price"]) if row.get("price") else None
            observed = row.get("observed_at") or datetime.now(timezone.utc).isoformat()
            try:
                with conn.transaction():
                    conn.execute(
                        "SELECT pharma.record_offer(%s, %s::uuid, %s, %s, %s, %s, %s::numeric, %s, %s, %s::timestamptz)",
                        (actor, row["medicine_id"], row["pharmacy_name"], row.get("city") or None,
                         row.get("country_code") or "PS", row.get("availability") or ("available" if price is None else None),
                         price, row.get("currency") or None, row["source_url"], observed),
                    )
                count += 1
            except psycopg.Error as exc:
                print(f"line {line}: skipped, {exc.diag.message_primary or exc}", file=sys.stderr)
    print(f"Recorded {count} offers.")


def propose_curation(args) -> None:
    """CSV columns: kind (interaction or alternative), first_medicine_id, second_medicine_id, statement,
    evidence_url, and severity for interactions. Each row becomes a proposal for an admin to approve."""
    count = 0
    with _connect() as conn:
        actor = _staff_actor(conn, args.by)
        for line, row in _rows(args.file, {"kind", "first_medicine_id", "second_medicine_id", "statement", "evidence_url"}):
            try:
                with conn.transaction():
                    conn.execute("SELECT pharma.propose_curation(%s, %s, %s::uuid, %s::uuid, %s, %s, %s)",
                                 (actor, row["kind"], row["first_medicine_id"], row["second_medicine_id"],
                                  row.get("severity") or None, row["statement"], row["evidence_url"]))
                count += 1
            except psycopg.Error as exc:
                print(f"line {line}: skipped, {exc.diag.message_primary or exc}", file=sys.stderr)
    print(f"Created {count} proposals. An admin approves them with POST /api/staff/curation/{{id}}/decision.")


def load_palestine(args) -> None:
    from .services import palestine
    with psycopg.connect(get_settings().database_url) as conn:
        for name, count in palestine.load(conn).items():
            print(f"palestine.{name}: {count}")
    palestine.clear_cache()


def export_photos(args) -> None:
    """Approved box photos in one folder for each name, as `model/train_box_classifier.ipynb` takes them."""
    root, count = Path(args.to), 0
    with _connect() as conn:
        for row in conn.execute("SELECT photo_id, name, image FROM app.box_photos WHERE status = 'approved' ORDER BY name").fetchall():
            folder = root / (re.sub(r'[<>:"/\\|?*\x00-\x1f]+', " ", row["name"]).strip(" .") or "unnamed")
            folder.mkdir(parents=True, exist_ok=True)
            (folder / f"{row['photo_id']}.jpg").write_bytes(row["image"])
            count += 1
    print(f"{count} photos in {root}")


def test_email(args) -> None:
    """Send one email, to see whether SMTP_HOST, SMTP_USERNAME and SMTP_PASSWORD are right."""
    from .services import mailer
    if get_settings().mail_mode == "log":
        sys.exit("SMTP_HOST is not set in backend/.env, so no email can be sent")
    try:
        mailer.send(args.to, "PharmaAssistant can send email", "This is a test. New accounts get their code from this address.\n\nPharmaAssistant")
    except mailer.MailError as exc:
        sys.exit(f"The email was not sent: {exc}")
    print(f"Sent a test email to {args.to}")


def test_ai(args) -> None:
    """Ask the language model one word, to see whether its key works."""
    from .services import llm
    if not get_settings().llm_enabled:
        sys.exit("No key is set in backend/.env, so the assistant answers from its own data only")
    try:
        llm.complete([{"role": "user", "content": "Reply with the word ready."}], max_tokens=1000)
    except llm.LLMUnavailable as exc:
        why = str(exc)
        if "key refused" in why:
            sys.exit(f"The key was not accepted ({why}). Copy it again, or make a new one.")
        if "429" in why:
            print(f"The key was accepted, but its free quota is used up for now ({why}). It works again later.")
            return
        print(f"No answer came, so the key could not be checked ({why}). Look at the internet connection.", file=sys.stderr)
        sys.exit(2)
    print("The key works: the assistant can answer questions that are not in its data")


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

    p = sub.add_parser("load-palestine", help="Fill the tables about medicines in Palestine from data/palestine")
    p.set_defaults(func=load_palestine)

    p = sub.add_parser("test-email", help="Send one email to check the mail settings")
    p.add_argument("--to", required=True)
    p.set_defaults(func=test_email)

    p = sub.add_parser("test-ai", help="Ask the language model one word to check its key")
    p.set_defaults(func=test_ai)

    p = sub.add_parser("export-photos", help="Approved box photos, one folder for each name, to train the classifier")
    p.add_argument("--to", required=True, help="Folder to write to")
    p.set_defaults(func=export_photos)

    p = sub.add_parser("import-offers", help="Record pharmacy offers from a CSV file")
    p.add_argument("--file", required=True)
    p.add_argument("--by", required=True, help="Email of the staff member entering the offers")
    p.set_defaults(func=import_offers)

    p = sub.add_parser("propose-curation", help="Propose reviewed interactions or alternatives from a CSV file")
    p.add_argument("--file", required=True)
    p.add_argument("--by", required=True, help="Email of the proposing pharmacist")
    p.set_defaults(func=propose_curation)

    args = parser.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
