"""What a public server adds: email over https, the owner's account, the page on another address."""
import httpx
import pytest
from conftest import PASSWORD

from app.config import get_settings
from app.ratelimit import client_key
from app.services import mailer


@pytest.fixture
def hook(monkeypatch):
    def start(reply):
        sent = []

        def post(url, json, timeout, follow_redirects):
            if isinstance(reply, Exception):
                raise reply
            sent.append((url, mailer.OUTBOX.get(json["name"]), json))
            return httpx.Response(200, request=httpx.Request("POST", url), **reply)
        monkeypatch.setattr(get_settings(), "mail_hook_url", "https://script.test/secret/exec")
        monkeypatch.setattr(mailer.httpx, "post", post)
        return sent
    return start


def test_the_script_is_told_only_a_name(hook):
    sent = hook({"json": {"ok": True}})
    mailer.send("a@example.com", "Hi", "Hello", "<p>Hello</p>")
    url, waiting, told = sent[0]
    assert url == "https://script.test/secret/exec" and waiting == {"to": "a@example.com", "subject": "Hi", "text": "Hello", "html": "<p>Hello</p>"}
    assert list(told) == ["name"] and len(told["name"]) == 43 and "a@example.com" not in str(told)
    assert not mailer.OUTBOX and get_settings().mail_mode == "smtp"


def test_an_email_is_collected_once(client):
    mailer.OUTBOX["n" * 43] = {"to": "a@example.com"}
    assert client.get("/api/outbox/" + "n" * 43).json() == {"to": "a@example.com"}
    assert client.get("/api/outbox/" + "n" * 43).status_code == 404


@pytest.mark.parametrize("reply", [{"json": {"ok": False, "error": "quota"}}, {"text": "<html>Sign in</html>"}, httpx.ConnectError("no route")])
def test_a_script_that_does_not_send_is_an_error_without_its_address(hook, reply):
    hook(reply)
    with pytest.raises(mailer.MailError) as failed:
        mailer.send("a@example.com", "Hi", "Hello")
    assert "secret" not in str(failed.value) and not mailer.OUTBOX


@pytest.mark.parametrize("email,role", [("owner@test.example", "pharmacist"), ("other@test.example", None)])
def test_the_owner_can_review_once_the_email_is_confirmed(client, monkeypatch, email, role):
    from app.routers import auth
    settings, codes = get_settings(), []
    monkeypatch.setattr(settings, "confirm_email", True)
    monkeypatch.setattr(settings, "owner_email", " Owner@Test.example ")
    monkeypatch.setattr(mailer, "send", lambda to, subject, *_: codes.append(subject.split()[0]))
    auth.code_limiter.reset()
    assert client.post("/api/auth/register", json={"email": email, "password": PASSWORD, "display_name": "O"}).status_code == 201
    signed = client.post("/api/auth/confirm-email", json={"email": email, "code": codes[-1]}).json()
    assert signed["user"]["staff_role"] == role
    photos = client.get("/api/staff/box-photos", headers={"Authorization": f"Bearer {signed['access_token']}"})
    assert photos.status_code == (200 if role else 403)


def test_the_visitor_behind_a_proxy(monkeypatch):
    class Request:
        headers = {"cf-connecting-ip": "203.0.113.7"}
        client = type("C", (), {"host": "10.0.0.1"})
    assert client_key(Request) == "10.0.0.1"                       # not believed unless the host says so
    monkeypatch.setattr(get_settings(), "client_ip_header", "cf-connecting-ip")
    assert client_key(Request) == "203.0.113.7"


def test_where_the_page_is(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "app_base_url", "https://api.example/")
    assert settings.page == "https://api.example/prototype/"
    monkeypatch.setattr(settings, "site_url", "https://pages.example/new/index.html")
    assert settings.page == "https://pages.example/new/index.html"


def test_live_does_not_need_the_database(client):
    assert client.get("/api/live").json() == {"status": "ok"}
