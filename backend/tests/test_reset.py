import re
import socket
import socketserver
import threading
from datetime import timedelta

import pytest
from conftest import PASSWORD, auth_header, register

from app.config import get_settings
from app.services import mailer


@pytest.fixture()
def outbox(monkeypatch):
    sent = []
    monkeypatch.setattr(mailer, "send", lambda to, subject, text, html=None: sent.append(
        {"to": to, "subject": subject, "text": text, "html": html}))
    return sent


def _token(mail: dict) -> str:
    return re.search(r"#reset\?token=([\w\-]+)", mail["text"]).group(1)


def test_reset_flow(client, outbox):
    old = auth_header(register(client, email="lina@test.example", name="Lina")["access_token"])
    response = client.post("/api/auth/forgot-password", json={"email": "Lina@Test.example"})
    assert response.status_code == 202
    assert len(outbox) == 1 and outbox[0]["to"] == "lina@test.example"
    assert "30 minutes" in outbox[0]["text"] and "/prototype/#reset?token=" in outbox[0]["text"]
    token = _token(outbox[0])

    reset = client.post("/api/auth/reset-password", json={"token": token, "new_password": "brand-new-pass-1"})
    assert reset.status_code == 200
    assert client.get("/api/me", headers=auth_header(reset.json()["access_token"])).status_code == 200
    assert client.get("/api/me", headers=old).status_code == 401, "sessions from before the reset end"
    assert client.post("/api/auth/login", json={"email": "lina@test.example", "password": PASSWORD}).status_code == 401
    assert client.post("/api/auth/login", json={"email": "lina@test.example",
                                                "password": "brand-new-pass-1"}).status_code == 200
    again = client.post("/api/auth/reset-password", json={"token": token, "new_password": "another-pass-22"})
    assert again.status_code == 400, "a link works once"


def test_unknown_email_gets_the_same_answer(client, outbox):
    known = register(client, email="known@test.example")
    assert known
    a = client.post("/api/auth/forgot-password", json={"email": "known@test.example"})
    b = client.post("/api/auth/forgot-password", json={"email": "nobody@test.example"})
    assert a.status_code == b.status_code == 202 and a.json() == b.json()
    assert [m["to"] for m in outbox] == ["known@test.example"]


def test_only_newest_link_works_and_links_expire(client, outbox, db):
    register(client, email="omar@test.example")
    client.post("/api/auth/forgot-password", json={"email": "omar@test.example"})
    client.post("/api/auth/forgot-password", json={"email": "omar@test.example"})
    first, second = _token(outbox[0]), _token(outbox[1])
    assert client.post("/api/auth/reset-password", json={"token": first, "new_password": "x-password-1"}).status_code == 400

    db.execute("UPDATE app.password_resets SET created_at = created_at - interval '2 hours', "
               "expires_at = expires_at - interval '1 hour'")
    assert client.post("/api/auth/reset-password", json={"token": second, "new_password": "x-password-1"}).status_code == 400


def test_arabic_email_and_rate_limit(client, outbox):
    register(client, email="sami@test.example", language="ar")
    for _ in range(3):
        assert client.post("/api/auth/forgot-password", json={"email": "sami@test.example"}).status_code == 202
    assert outbox[0]["subject"] == "إعادة تعيين كلمة مرور PharmaAssistant"
    assert 'dir="rtl"' in outbox[0]["html"]
    blocked = client.post("/api/auth/forgot-password", json={"email": "sami@test.example"})
    assert blocked.status_code == 429 and "Retry-After" in blocked.headers


class _SmtpSink(socketserver.StreamRequestHandler):
    """Just enough SMTP to receive one message, for testing the real sending path."""
    received: list[str] = []

    def handle(self):
        self.wfile.write(b"220 sink ready\r\n")
        while line := self.rfile.readline():
            command = line.decode().strip().upper()
            if command.startswith(("EHLO", "HELO")):
                self.wfile.write(b"250 sink\r\n")
            elif command.startswith(("MAIL", "RCPT", "RSET", "NOOP")):
                self.wfile.write(b"250 OK\r\n")
            elif command == "DATA":
                self.wfile.write(b"354 go ahead\r\n")
                body = []
                while (data := self.rfile.readline()) not in (b".\r\n", b""):
                    body.append(data.decode())
                _SmtpSink.received.append("".join(body))
                self.wfile.write(b"250 queued\r\n")
            elif command == "QUIT":
                self.wfile.write(b"221 bye\r\n")
                return
            else:
                self.wfile.write(b"502 not implemented\r\n")


def test_smtp_sending(client):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    server = socketserver.TCPServer(("127.0.0.1", port), _SmtpSink)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    settings = get_settings()
    settings.smtp_host, settings.smtp_port, settings.smtp_starttls = "127.0.0.1", port, False
    try:
        register(client, email="mail@test.example", name="Mail Test")
        _SmtpSink.received.clear()
        assert client.post("/api/auth/forgot-password", json={"email": "mail@test.example"}).status_code == 202
        assert _SmtpSink.received, "the message reached the SMTP server"
        assert "Subject: Reset your PharmaAssistant password" in _SmtpSink.received[0]
        assert "To: mail@test.example" in _SmtpSink.received[0]
    finally:
        server.shutdown()
        server.server_close()


def test_reset_token_minutes_setting_is_bounded():
    assert timedelta(minutes=get_settings().reset_token_minutes) >= timedelta(minutes=5)
