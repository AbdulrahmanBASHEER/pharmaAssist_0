"""The setup page of an installation on someone's own computer (/prototype/setup.html). It takes the Gemini key and the
Gmail app password, tries them, and writes them to backend/.env. It answers only when the launcher started the server
with a SETUP_TOKEN, and only to this same computer. Neither secret is ever sent back or logged."""

import hmac
import os
import re
from pathlib import Path
from typing import Annotated, Callable

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel, Field, ValidationError

from ..config import Settings, get_settings
from ..services import llm, mailer

GEMINI_KEY = re.compile(r"(AQ\.[\w-]{20,}|AIza[\w-]{30,})", re.A)
APP_PASSWORD = re.compile(r"[A-Za-z]{16}")
ADDRESS = re.compile(r"[^@\s=]+@[^@\s]+\.[^@\s]+")
HERE = {"127.0.0.1", "::1"}


def _allowed(request: Request, x_setup_token: Annotated[str, Header()] = "") -> None:
    """Another computer, another site (by its own name for this address) and a missing token all see nothing here."""
    token, name = get_settings().setup_token, request.headers.get("host", "").rsplit(":", 1)[0]
    if not (token and request.client and request.client.host in HERE and name in ("localhost", "127.0.0.1")
            and hmac.compare_digest(x_setup_token.encode(), token.encode())):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")


router = APIRouter(prefix="/api/setup", include_in_schema=False, dependencies=[Depends(_allowed)])


class GeminiKey(BaseModel):
    key: str = Field(max_length=400)


class Mailbox(BaseModel):
    address: str = Field(max_length=200)
    password: str = Field(max_length=400)


def _file() -> Path:
    return Path(Settings.model_config["env_file"])


def _write(text: str) -> None:
    path = _file()
    draft = path.with_name(path.name + ".new")
    draft.write_text(text, encoding="utf-8")
    os.replace(draft, path)
    get_settings.cache_clear()
    llm._resting.clear()


def _save(values: dict[str, str]) -> str:
    """Set these lines of backend/.env. Returns the text it had."""
    before = _file().read_text(encoding="utf-8-sig") if _file().exists() else ""
    kept = [line for line in before.splitlines() if line.split("=", 1)[0].strip() not in values]
    _write("\n".join([*kept, *(f"{name}={value}" for name, value in values.items())]) + "\n")
    return before


def _try(values: dict[str, str], check: Callable[[], str], good: set[str]) -> dict:
    """Use the new values, and put the old ones back when the check says they do not work."""
    before, result = _save(values), "failed"
    try:
        result = check()
    except ValidationError:
        pass
    finally:
        if result not in good:
            _write(before)
    return {"ok": result in good, "result": result}


def _no(result: str) -> dict:
    return {"ok": False, "result": result}


@router.get("")
def state():
    settings = get_settings()
    return {"gemini": settings.llm_enabled, "email": bool(settings.smtp_host and settings.smtp_username), "address": settings.smtp_username or ""}


def check_gemini() -> str:
    try:
        llm.complete([{"role": "user", "content": "Reply with the word ready."}], max_tokens=1000)
    except llm.LLMUnavailable as exc:
        return "refused" if "key refused" in str(exc) else "quota" if "HTTP 429" in str(exc) else "offline"
    return "works"


@router.post("/gemini")
def gemini(body: GeminiKey):
    """`works`; `quota` and `offline` keep a key that could not be tried now; `refused` does not."""
    key = re.sub(r"\s", "", body.key)
    if not GEMINI_KEY.fullmatch(key):
        return _no("app_password" if APP_PASSWORD.fullmatch(key) else "not_a_key")
    return _try({"GEMINI_API_KEY": key, "OPENAI_API_KEY": ""}, check_gemini, {"works", "quota", "offline"})


@router.post("/email")
def email(body: Mailbox):
    """Saved only after a test email went out."""
    address, password = body.address.strip(), re.sub(r"\s", "", body.password)
    if not ADDRESS.fullmatch(address):
        return _no("gemini_key" if GEMINI_KEY.fullmatch(address) else "not_an_address")
    if not APP_PASSWORD.fullmatch(password):
        return _no("gemini_key" if GEMINI_KEY.fullmatch(password) else "not_16_letters")

    def check() -> str:
        try:
            mailer.send(address, "PharmaAssistant can send email",
                        "This is a test. New accounts get their code from this address.\n\n"
                        "هذه رسالة تجربة. من هذا البريد تصل رموز التأكيد إلى أصحاب الحسابات الجديدة.\n\nPharmaAssistant")
        except mailer.MailError as exc:
            return {"login": "refused", "connect": "offline"}.get(exc.stage, "failed")
        return "sent"
    return _try({"SMTP_HOST": "smtp.gmail.com", "SMTP_PORT": "587", "SMTP_USERNAME": address, "SMTP_PASSWORD": password}, check, {"sent"})


@router.post("/done")
def done():
    """The launcher opens the site from now on, not this page."""
    _save({"SETUP_DONE": "1"})
    return {"ok": True, "result": "done"}
