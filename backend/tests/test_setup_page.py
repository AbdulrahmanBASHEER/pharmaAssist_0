"""The setup page of an installation on someone's own computer: who may use it, and what it keeps."""
import re

import pytest
from fastapi.testclient import TestClient

from app.config import Settings, get_settings
from app.services import llm, mailer

TOKEN = "t" * 48
KEY = "AQ.Ab8" + "k" * 47
WORD = "abcd efgh ijkl mnop"
HEAD = {"X-Setup-Token": TOKEN}


@pytest.fixture
def home(app, tmp_path, monkeypatch):
    """This computer, with its own backend/.env."""
    file = tmp_path / ".env"
    file.write_text("# mine\nSMTP_HOST=\nOTHER=stays\n")
    for name in ("GEMINI_API_KEY", "OPENAI_API_KEY", "SMTP_HOST", "SMTP_USERNAME", "SMTP_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SETUP_TOKEN", TOKEN)
    monkeypatch.setitem(Settings.model_config, "env_file", file)
    get_settings.cache_clear()
    client = TestClient(app, base_url="http://localhost:8000", client=("127.0.0.1", 50000))
    client.file = file
    yield client
    monkeypatch.undo()
    get_settings.cache_clear()
    llm._resting.clear()


def answers(monkeypatch, reason=None):
    def complete(messages, **_):
        assert get_settings().gemini_api_key.startswith("AQ.") and get_settings().gemini
        if reason:
            raise llm.LLMUnavailable(reason)
        return "ready"
    monkeypatch.setattr(llm, "complete", complete)


def test_only_this_computer_with_the_token(app, home, monkeypatch):
    assert home.get("/api/setup", headers=HEAD).json() == {"gemini": False, "email": False, "address": ""}
    assert home.get("/api/setup").status_code == 404
    assert home.get("/api/setup", headers={"X-Setup-Token": "t" * 47}).status_code == 404
    other = TestClient(app, base_url="http://localhost:8000", client=("192.168.1.9", 50000))
    assert other.get("/api/setup", headers=HEAD).status_code == 404
    rebound = TestClient(app, base_url="http://evil.example:8000", client=("127.0.0.1", 50000))
    assert rebound.post("/api/setup/gemini", json={"key": KEY}, headers=HEAD).status_code == 404
    monkeypatch.setenv("SETUP_TOKEN", "")
    get_settings.cache_clear()
    assert home.get("/api/setup", headers={"X-Setup-Token": ""}).status_code == 404


@pytest.mark.parametrize("reason,result,kept", [
    (None, "works", True), ("m: HTTP 429", "quota", True), ("m: ConnectError", "offline", True), ("m: HTTP 401 (key refused)", "refused", False)])
def test_the_key_is_tried_before_it_stays(home, monkeypatch, reason, result, kept):
    answers(monkeypatch, reason)
    reply = home.post("/api/setup/gemini", json={"key": f" {KEY}\n"}, headers=HEAD)
    assert reply.json() == {"ok": kept, "result": result} and KEY not in reply.text
    text = home.file.read_text()
    assert (f"GEMINI_API_KEY={KEY}" in text) is kept and "# mine" in text and "OTHER=stays" in text
    assert home.get("/api/setup", headers=HEAD).json()["gemini"] is kept


@pytest.mark.parametrize("typed,result", [(WORD, "app_password"), ("hello", "not_a_key"), (KEY + "\nJWT_SECRET=x", "not_a_key")])
def test_what_is_not_a_key_is_said(home, typed, result):
    before = home.file.read_text()
    assert home.post("/api/setup/gemini", json={"key": typed}, headers=HEAD).json() == {"ok": False, "result": result}
    assert home.file.read_text() == before


def test_the_mailbox_stays_after_a_test_email(home, monkeypatch):
    sent = []
    monkeypatch.setattr(mailer, "send", lambda to, *_: sent.append((to, get_settings().smtp_password, get_settings().smtp_host)))
    assert home.post("/api/setup/email", json={"address": "me@gmail.com", "password": WORD}, headers=HEAD).json()["ok"]
    assert sent == [("me@gmail.com", "abcdefghijklmnop", "smtp.gmail.com")]
    assert home.file.read_text().count("SMTP_HOST=") == 1
    assert home.get("/api/setup", headers=HEAD).json() == {"gemini": False, "email": True, "address": "me@gmail.com"}


@pytest.mark.parametrize("stage,result", [("login", "refused"), ("connect", "offline"), ("send", "failed")])
def test_a_mailbox_that_does_not_send_is_not_kept(home, monkeypatch, stage, result):
    def send(*_):
        raise mailer.MailError("no", stage)
    monkeypatch.setattr(mailer, "send", send)
    before = home.file.read_text()
    assert home.post("/api/setup/email", json={"address": "me@gmail.com", "password": WORD}, headers=HEAD).json()["result"] == result
    assert home.file.read_text() == before


@pytest.mark.parametrize("address,password,result", [
    (KEY, WORD, "gemini_key"), ("me@gmail.com", KEY, "gemini_key"), ("me@gmail.com", "my own password", "not_16_letters"), ("me", WORD, "not_an_address")])
def test_things_in_the_wrong_box(home, address, password, result):
    assert home.post("/api/setup/email", json={"address": address, "password": password}, headers=HEAD).json() == {"ok": False, "result": result}


def test_done_is_remembered(home):
    assert home.post("/api/setup/done", headers=HEAD).json()["ok"] and "SETUP_DONE=1" in home.file.read_text()


def test_the_code_is_in_the_window_when_email_fails_at_home(client, monkeypatch, caplog):
    from app.routers import auth
    settings = get_settings()
    monkeypatch.setattr(settings, "confirm_email", True)
    monkeypatch.setattr(settings, "smtp_host", "smtp.gmail.com")
    monkeypatch.setattr(settings, "app_base_url", "http://localhost:8000")
    monkeypatch.setattr(auth, "log", type("Log", (), {"warning": staticmethod(lambda text, *a: seen.append(text % a))}))
    seen = []

    def send(*_, **__):
        raise mailer.MailError("no internet", "connect")
    monkeypatch.setattr(mailer, "send", send)
    auth.code_limiter.reset()
    made = client.post("/api/auth/register", json={"email": "window@test.example", "password": "correct-horse-battery", "display_name": "W"})
    assert made.status_code == 201 and made.json()["code_in_window"]
    code = re.search(r"(\d{6})$", seen[0]).group(1)
    assert code not in made.text
    again = client.post("/api/auth/login", json={"email": "window@test.example", "password": "correct-horse-battery"})
    assert again.status_code == 403 and "black window" in again.json()["detail"]
    code = re.search(r"(\d{6})$", seen[1]).group(1)
    assert client.post("/api/auth/confirm-email", json={"email": "window@test.example", "code": code}).status_code == 200

    monkeypatch.setattr(settings, "app_base_url", "https://pharma.example")      # a public server never does this
    auth.code_limiter.reset()
    assert client.post("/api/auth/register", json={"email": "public@test.example", "password": "correct-horse-battery", "display_name": "P"}).status_code == 502
    assert len(seen) == 2
