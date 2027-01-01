"""What every answer carries, answers kept for the next person, and the one email to the owner."""
import logging

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.middleware import QuietChecks
from app.services import answer_cache, assistant, mailer, notices


def ask(client, message="What is ibuprofen used for?", **more):
    return client.post("/api/chat", json={"message": message, "language": "en", **more}).json()


def answering(monkeypatch) -> list:
    """The assistant gives a full answer to everything. Returns what it was asked."""
    asked, real = [], assistant.answer
    monkeypatch.setattr(assistant, "answer", lambda *a, **k: asked.append(k["message"]) or {**real(*a, **k), "status": "answered"})
    return asked


def test_the_catalogue_may_be_kept_and_the_rest_may_not(client, user):
    shared = client.get("/api/medicines/search", params={"q": "ibuprofen"})
    assert shared.headers["cache-control"] == "public, max-age=300" and "Authorization" in shared.headers["vary"]
    assert client.get("/api/medicines/search", params={"q": "ibuprofen"}, headers=user["headers"]).headers["cache-control"] == "no-store"
    assert client.get("/api/me", headers=user["headers"]).headers["cache-control"] == "no-store"
    health = client.get("/api/health").headers
    assert health["x-content-type-options"] == "nosniff" and len(health["x-request-id"]) == 8
    assert client.get("/prototype/privacy.html").headers.get("x-request-id") is None


def test_an_unexpected_error_has_a_reference_and_no_details(app, client, monkeypatch):
    monkeypatch.setattr(assistant, "answer", lambda *_, **__: 1 / 0)
    quiet = TestClient(app, raise_server_exceptions=False)
    failed = quiet.post("/api/chat", json={"message": "hi", "language": "en"}, headers={"Origin": get_settings().cors_origins[0]})
    assert failed.status_code == 500 and failed.headers["x-request-id"] in failed.json()["detail"]
    assert "division" not in failed.text and failed.headers["access-control-allow-origin"]


def test_checks_of_the_host_stay_out_of_the_log():
    def line(path):
        return logging.LogRecord("uvicorn.access", 20, "", 0, '%s - "%s %s"', ("1.2.3.4", "GET", path), None)
    assert not QuietChecks().filter(line("/api/live")) and QuietChecks().filter(line("/api/health"))


def test_the_same_first_question_is_answered_once(client, monkeypatch):
    asked = answering(monkeypatch)
    first = ask(client)
    assert ask(client, " what is  IBUPROFEN used for? ") == first and len(asked) == 1
    ask(client, history=[{"role": "user", "content": "hi"}, {"role": "assistant", "content": "Hello"}])
    assert len(asked) == 2                                                     # depends on what was said before
    client.post("/api/chat", json={"message": "What is ibuprofen used for?", "language": "ar"})
    assert len(asked) == 3


def test_a_kept_answer_is_saved_to_the_account_that_asked(client, user, monkeypatch):
    asked = answering(monkeypatch)
    ask(client)
    mine = client.post("/api/chat", json={"message": "What is ibuprofen used for?", "language": "en"}, headers=user["headers"]).json()
    assert mine["conversation_id"] and mine["message_id"]
    assert ask(client).get("conversation_id") is None and len(asked) == 1     # and not shown to the next one


@pytest.mark.parametrize("result", [{"status": "choose"}, {"status": "answered", "ai_busy": True}])
def test_half_answers_are_not_kept(client, result):
    answer_cache.keep("q", "en", result)
    assert answer_cache.find("q", "en") is None


def test_kept_answers_run_out(client, monkeypatch):
    answer_cache.keep("q", "en", {"status": "answered"})
    assert answer_cache.find("q", "en")
    now = answer_cache.time.time()
    monkeypatch.setattr(answer_cache.time, "time", lambda: now + 7 * 3600)
    assert answer_cache.find("q", "en") is None
    monkeypatch.setattr(get_settings(), "answer_cache_minutes", 0)
    answer_cache.keep("q", "en", {"status": "answered"})
    assert answer_cache.find("q", "en") is None


def test_the_owner_hears_once_that_the_site_is_online(client, db, monkeypatch):
    sent, settings = [], get_settings()
    db.execute("DELETE FROM app.owner_notices")
    monkeypatch.setattr(settings, "owner_email", "owner@test.example")
    monkeypatch.setattr(settings, "site_url", "https://pages.example/")

    def broken(*_, **__):
        raise mailer.MailError("no")
    monkeypatch.setattr(mailer, "send", broken)
    assert not notices.tell_owner()                                            # tried again later
    monkeypatch.setattr(mailer, "send", lambda to, subject, text, html=None: sent.append((to, text, html)))
    assert notices.tell_owner() and notices.tell_owner() and len(sent) == 1
    assert sent[0][0] == "owner@test.example" and "https://pages.example/" in sent[0][1] and "https://pages.example/" in sent[0][2]


@pytest.mark.parametrize("language,direction", [("ar", "rtl"), ("en", "ltr"), ("fr", "ltr")])
def test_every_email_has_the_same_look(monkeypatch, language, direction):
    sent = []
    monkeypatch.setattr(mailer, "send", lambda *a: sent.append(a))
    mailer.send_code("a@test.example", "<b>Sara</b>", language, "123456", 15)
    mailer.send_password_reset("a@test.example", "Sara", language, "https://x.test/?a=1&b=2", 30)
    for _, subject, text, html in sent:
        assert f'dir="{direction}"' in html and "<b>Sara" not in html and "{" not in subject + text
    assert "123456" in sent[0][1] and "a=1&amp;b=2" in sent[1][3] and "a=1&b=2" in sent[1][2]
