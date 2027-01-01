"""A new account works only after the code sent to its email is typed in."""
import re
import smtplib

import pytest
from conftest import PASSWORD, auth_header

from app.config import get_settings
from app.services import mailer


@pytest.fixture()
def outbox(client, monkeypatch):
    from app.config import get_settings
    from app.routers import auth
    from app.services import mailer

    sent = []
    monkeypatch.setattr(get_settings(), "confirm_email", True)
    monkeypatch.setattr(get_settings(), "app_base_url", "https://pharma.example")   # a public server (test_setup_page.py has the other)
    monkeypatch.setattr(mailer, "send", lambda to, subject, text, html=None: sent.append({"to": to, "subject": subject, "text": text, "html": html}))
    auth.code_limiter.reset()
    return sent


def _register(client, email="lina@test.example", password=PASSWORD, language="ar"):
    return client.post("/api/auth/register", json={"email": email, "password": password, "display_name": "Lina", "language": language})


def _code(mail) -> str:
    return re.search(r"\b\d{6}\b", mail["text"]).group(0)


def _confirm(client, code, email="lina@test.example"):
    return client.post("/api/auth/confirm-email", json={"email": email, "code": code})


def _wrong(code):
    return f"{(int(code) + 1) % 10 ** 6:06d}"


def test_the_code_turns_the_account_on(client, outbox):
    made = _register(client, email="Lina@Test.example")
    assert made.status_code == 201 and made.json()["status"] == "confirm_email" and made.json()["access_token"] is None
    assert outbox[0]["to"] == "lina@test.example" and "رمز" in outbox[0]["subject"] and _code(outbox[0]) in outbox[0]["html"]
    done = _confirm(client, " " + _code(outbox[0])[:3] + " " + _code(outbox[0])[3:])
    assert done.status_code == 200
    assert client.get("/api/me", headers=auth_header(done.json()["access_token"])).json()["email"] == "lina@test.example"
    assert _confirm(client, _code(outbox[0])).status_code == 400                         # it works once
    assert _register(client).status_code == 409


def test_no_sign_in_before_the_code(client, outbox, db):
    _register(client)
    early = client.post("/api/auth/login", json={"email": "lina@test.example", "password": PASSWORD})
    assert early.status_code == 403 and len(outbox) == 2                                   # and a new code is sent
    assert client.post("/api/auth/login", json={"email": "lina@test.example", "password": "wrong-password"}).status_code == 401
    assert _confirm(client, _code(outbox[1])).status_code == 200
    assert client.post("/api/auth/login", json={"email": "lina@test.example", "password": PASSWORD}).status_code == 200


def test_a_code_dies_after_five_wrong_tries(client, outbox):
    _register(client)
    right = _code(outbox[0])
    assert all(_confirm(client, _wrong(right)).status_code == 400 for _ in range(5))
    assert _confirm(client, right).status_code == 400
    assert client.post("/api/auth/resend-code", json={"email": "lina@test.example"}).status_code == 202
    assert _confirm(client, _code(outbox[1])).status_code == 200


def test_an_old_code_does_not_work(client, outbox, db):
    _register(client)
    db.execute("UPDATE app.email_codes SET created_at = now() - interval '1 hour', expires_at = now() - interval '1 minute'")
    assert _confirm(client, _code(outbox[0])).status_code == 400


def test_the_code_is_not_stored(client, outbox, db):
    _register(client)
    stored = bytes(db.execute("SELECT code_hash FROM app.email_codes").fetchone()["code_hash"])
    assert _code(outbox[0]).encode() not in stored and len(stored) == 32


def test_someone_elses_unconfirmed_sign_up_does_not_hold_an_address(client, outbox):
    _register(client, password="the-first-password")
    _register(client, password="the-owners-password")
    assert _confirm(client, _code(outbox[0])).status_code == 400                         # the first code stopped working
    assert _confirm(client, _code(outbox[1])).status_code == 200
    assert client.post("/api/auth/login", json={"email": "lina@test.example", "password": "the-first-password"}).status_code == 401


def test_no_account_when_the_email_cannot_be_sent(client, outbox, db, monkeypatch):
    from app.services import mailer

    def broken(*_, **__):
        raise mailer.MailError("no route")
    monkeypatch.setattr(mailer, "send", broken)
    assert _register(client).status_code == 502
    assert db.execute("SELECT count(*) AS n FROM app.users WHERE email = 'lina@test.example'").fetchone()["n"] == 0


def test_resending_says_nothing_about_an_address(client, outbox):
    waiting = _register(client) and client.post("/api/auth/resend-code", json={"email": "lina@test.example"})
    unknown = client.post("/api/auth/resend-code", json={"email": "nobody@test.example"})
    assert waiting.json() == unknown.json() and waiting.status_code == unknown.status_code == 202 and len(outbox) == 2


def test_accounts_made_before_stay_valid(app, db):
    from app.services import schema

    db.execute("DELETE FROM app.users WHERE email = 'old@test.example'")
    db.execute("DROP TABLE app.owner_notices, app.learned_names, app.box_photos, app.email_codes")
    db.execute("ALTER TABLE app.users DROP COLUMN email_verified_at")
    db.execute("INSERT INTO app.users (email, password_hash, display_name) VALUES ('old@test.example', 'x', 'Old')")
    assert schema.ensure()
    assert db.execute("SELECT email_verified_at IS NOT NULL AS ok FROM app.users WHERE email = 'old@test.example'").fetchone()["ok"]
    assert schema.ensure()                                                                 # again without harm


def test_a_gemini_key_is_enough():
    from app.config import Settings

    made = Settings(_env_file=None, jwt_secret="x" * 40, database_url="postgresql://x", gemini_api_key="k", openai_api_key="")
    assert made.llm_enabled and "generativelanguage" in made.openai_base_url and made.llm_models[0].startswith("gemini") and len(made.llm_models) > 1
    other = Settings(_env_file=None, jwt_secret="x" * 40, database_url="postgresql://x", openai_api_key="k")
    assert "openai.com" in other.openai_base_url


def test_gmail_sends_as_itself():
    from app.config import Settings

    base = dict(_env_file=None, jwt_secret="x" * 40, database_url="postgresql://x", smtp_username="shop@gmail.com")
    assert Settings(**base).mail_from == "PharmaAssistant <shop@gmail.com>"
    assert Settings(**base, smtp_from="Us <us@test.example>").mail_from == "Us <us@test.example>"


class FakeGmail:
    """smtplib as Gmail behaves: 587 may be broken on the way, and a wrong password can end in a hang-up."""
    broken_587 = False
    used: list = []

    def __init__(self, host, port, timeout=None, context=None):
        if port == 587 and self.broken_587:
            raise smtplib.SMTPServerDisconnected("Connection unexpectedly closed")
        self.used.append(port)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, context=None):
        pass

    def login(self, user, password):
        if password == "hang up":
            raise smtplib.SMTPServerDisconnected("Connection unexpectedly closed")
        if password != "abcdefghijklmnop":
            raise smtplib.SMTPAuthenticationError(535, b"5.7.8 Username and Password not accepted")

    def send_message(self, message):
        self.used.append(message["From"])


@pytest.fixture
def gmail(monkeypatch):
    def start(password="abcdefghijklmnop", broken_587=False):
        settings = get_settings()
        for name, value in (("smtp_host", "smtp.gmail.com"), ("smtp_port", 587), ("smtp_username", "me@gmail.com"), ("smtp_password", password)):
            monkeypatch.setattr(settings, name, value)
        monkeypatch.setattr(FakeGmail, "broken_587", broken_587)
        monkeypatch.setattr(FakeGmail, "used", [])
        monkeypatch.setattr(mailer.smtplib, "SMTP", FakeGmail)
        monkeypatch.setattr(mailer.smtplib, "SMTP_SSL", FakeGmail)
        return FakeGmail
    return start


def test_gmail_is_tried_on_its_other_port(gmail):
    server = gmail(broken_587=True)
    mailer.send("a@example.com", "Hi", "Hello")
    assert server.used[0] == 465 and "me@gmail.com" in server.used[1]


@pytest.mark.parametrize("password", ["hang up", "wrong"])
def test_a_wrong_mail_password_is_said_as_that(gmail, password):
    gmail(password)
    with pytest.raises(mailer.MailError, match="did not accept the address and password") as failed:
        mailer.send("a@example.com", "Hi", "Hello")
    assert password not in str(failed.value).split(":")[0]
