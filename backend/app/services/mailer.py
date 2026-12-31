"""Outgoing email. With SMTP_HOST set, mail goes through that server; without it (development),
the message is written to the server log instead."""

import logging
import secrets
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from html import escape

import httpx

from ..config import get_settings

log = logging.getLogger("pharmaassist.mail")


class MailError(Exception):
    """`stage` is where it stopped: connect, login or send."""
    def __init__(self, why: str, stage: str = "send"):
        super().__init__(why)
        self.stage = stage


def send(to: str, subject: str, text: str, html: str | None = None) -> None:
    settings = get_settings()
    if settings.mail_hook_url:
        return _hook(settings, to, subject, text, html)
    message = EmailMessage()
    message["From"] = settings.mail_from
    message["To"] = to
    message["Subject"] = subject
    message["Date"] = formatdate(localtime=True)
    message["Message-ID"] = make_msgid(domain="pharmaassist")
    message.set_content(text)
    if html:
        message.add_alternative(html, subtype="html")

    if not settings.smtp_host:
        log.warning("SMTP_HOST is not set, so this email was not sent.\nTo: %s\nSubject: %s\n\n%s", to, subject, text)
        return

    try:
        server = _connect(settings)
    except (OSError, smtplib.SMTPException) as exc:
        raise _failed(to, f"the mail server {settings.smtp_host} could not be reached: {exc}", "connect") from exc
    with server:
        try:
            if settings.smtp_username:
                server.login(settings.smtp_username, settings.smtp_password or "")
        except (OSError, smtplib.SMTPException) as exc:
            # Gmail sometimes just hangs up on a wrong password instead of saying so
            raise _failed(to, f"the mail server did not accept the address and password: {_said(exc)}", "login") from exc
        try:
            server.send_message(message)
        except (OSError, smtplib.SMTPException) as exc:
            raise _failed(to, _said(exc)) from exc


def _connect(settings) -> smtplib.SMTP:
    """An encrypted connection. Some networks and virus scanners break port 587, so Gmail is then tried on 465."""
    context, timeout = ssl.create_default_context(), settings.smtp_timeout_seconds
    if settings.smtp_ssl:
        return smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=timeout, context=context)
    try:
        server = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=timeout)
        if settings.smtp_starttls:
            server.starttls(context=context)
        return server
    except (OSError, smtplib.SMTPException):
        if settings.smtp_host != "smtp.gmail.com":
            raise
        return smtplib.SMTP_SSL(settings.smtp_host, 465, timeout=timeout, context=context)


# Emails the script may collect now, each once, by a name that only this server and the script see
OUTBOX: dict[str, dict] = {}


def _hook(settings, to: str, subject: str, text: str, html: str | None) -> None:
    """The script gets no email from the request, only the name of one. It collects it from this server's own address
    (routers/outbox.py), so the address of the script is no secret: nobody else can make it send anything."""
    name = secrets.token_urlsafe(32)
    OUTBOX[name] = {"to": to, "subject": subject, "text": text, "html": html or ""}
    try:
        reply = httpx.post(settings.mail_hook_url, json={"name": name}, timeout=max(settings.smtp_timeout_seconds, 25), follow_redirects=True)
        said = reply.json()
    except httpx.HTTPError as exc:
        raise _failed(to, f"the mail script could not be reached: {type(exc).__name__}", "connect") from exc
    except ValueError as exc:                               # a sign-in page: the script is not open to everyone
        raise _failed(to, f"the mail script did not answer as expected (HTTP {reply.status_code})", "login") from exc
    finally:
        OUTBOX.pop(name, None)
    if not (isinstance(said, dict) and said.get("ok")):
        raise _failed(to, f"the mail script refused: {said.get('error') if isinstance(said, dict) else said}")


def _said(exc: Exception) -> str:
    said = getattr(exc, "smtp_error", None)
    return said.decode("utf-8", "replace") if isinstance(said, bytes) else str(said or exc)


def _failed(to: str, why: str, stage: str = "send") -> MailError:
    log.error("Email to %s failed: %s", to, why)
    return MailError(why, stage)


_CODE = {
    "en": {
        "subject": "{code} is your PharmaAssistant code",
        "body": ("Hi {name},\n\nType this code in PharmaAssistant to finish creating your account:\n\n{code}\n\n"
                 "It works for {minutes} minutes. If you did not ask for an account, ignore this email and no account is made.\n\nPharmaAssistant"),
    },
    "ar": {
        "subject": "{code} رمز تأكيد حسابك في فارما أسيستنت",
        "body": ("مرحبًا {name}،\n\nاكتب هذا الرمز في فارما أسيستنت لإتمام إنشاء حسابك:\n\n{code}\n\n"
                 "يعمل الرمز لمدة {minutes} دقيقة. إذا لم تطلب إنشاء حساب فتجاهل هذه الرسالة، ولن يُنشأ أي حساب.\n\nفارما أسيستنت"),
    },
}


def send_code(email: str, name: str, language: str, code: str, minutes: int) -> None:
    copy = _CODE.get(language, _CODE["en"])
    text = copy["body"].format(name=name, minutes=minutes, code=code)
    direction = "rtl" if language == "ar" else "ltr"
    parts = "".join(f'<p dir="ltr" style="font-size:34px;font-weight:bold;letter-spacing:8px;margin:18px 0;text-align:{"right" if language == "ar" else "left"}">{code}</p>'
                    if p == code else f"<p>{escape(p)}</p>" for p in text.split("\n\n"))
    send(email, copy["subject"].format(code=code), text,
         f'<div dir="{direction}" style="font-family:Arial,sans-serif;font-size:15px;line-height:1.6;color:#102B3F">{parts}</div>')


_RESET = {
    "en": {
        "subject": "Reset your PharmaAssistant password",
        "body": ("Hi {name},\n\nSomeone asked to reset the password for your PharmaAssistant account. "
                 "Open this link within {minutes} minutes to choose a new password:\n\n{link}\n\n"
                 "If it wasn't you, ignore this email. Your password stays the same.\n\nPharmaAssistant"),
        "button": "Choose a new password",
    },
    "ar": {
        "subject": "إعادة تعيين كلمة مرور PharmaAssistant",
        "body": ("مرحبًا {name}،\n\nطلب أحدهم إعادة تعيين كلمة مرور حسابك في PharmaAssistant. "
                 "افتح هذا الرابط خلال {minutes} دقيقة لاختيار كلمة مرور جديدة:\n\n{link}\n\n"
                 "إذا لم تطلب ذلك فتجاهل هذه الرسالة، وستبقى كلمة المرور كما هي.\n\nPharmaAssistant"),
        "button": "اختر كلمة مرور جديدة",
    },
}


def send_password_reset(email: str, name: str, language: str, link: str, minutes: int) -> None:
    copy = _RESET.get(language, _RESET["en"])
    text = copy["body"].format(name=name, minutes=minutes, link=link)
    direction = "rtl" if language == "ar" else "ltr"
    paragraphs = "".join(f"<p>{escape(p)}</p>" for p in text.split("\n\n") if p != link)
    html = (f'<div dir="{direction}" style="font-family:Arial,sans-serif;font-size:15px;line-height:1.6;color:#102B3F">'
            f"{paragraphs}"
            f'<p><a href="{escape(link)}" style="display:inline-block;background:#007A70;color:#fff;padding:12px 20px;'
            f'border-radius:10px;text-decoration:none">{escape(copy["button"])}</a></p></div>')
    send(email, copy["subject"], text, html)
