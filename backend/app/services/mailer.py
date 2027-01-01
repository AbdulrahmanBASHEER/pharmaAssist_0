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


_BRAND = {"en": "PharmaAssistant", "ar": "فارما أسيستنت"}
_FOOT = {"en": "PharmaAssistant gives general medicine information. It does not replace a pharmacist or a doctor.",
         "ar": "فارما أسيستنت يقدّم معلومات دوائية عامة، ولا يغني عن الصيدلي أو الطبيب."}


def _letter(language: str, title: str, parts: list[str]) -> str:
    """The look of every email: one column that any mail app can show, without pictures or outside files."""
    right = language == "ar"
    return f"""<!doctype html><html lang="{language}" dir="{'rtl' if right else 'ltr'}"><body style="margin:0;background:#F7F5F1">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" dir="{'rtl' if right else 'ltr'}" style="background:#F7F5F1"><tr><td align="center" style="padding:28px 14px">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:520px;font-family:Tahoma,Arial,sans-serif;color:#1F1712;text-align:{'right' if right else 'left'}">
<tr><td style="padding:0 6px 14px;font-size:18px;font-weight:bold;color:#00695F">{_BRAND[language]}</td></tr>
<tr><td style="background:#FFFFFF;border-radius:18px;padding:28px 26px;font-size:16px;line-height:1.75"><h1 style="margin:0 0 10px;font-size:23px;line-height:1.45">{escape(title)}</h1>{"".join(parts)}</td></tr>
<tr><td style="padding:16px 6px 0;font-size:13px;line-height:1.7;color:#5E4F46">{_FOOT[language]}</td></tr></table></td></tr></table></body></html>"""


def _p(text: str) -> str:
    return f'<p style="margin:0 0 14px">{escape(text)}</p>'


def _button(label: str, link: str) -> str:
    return (f'<p style="margin:20px 0"><a href="{escape(link)}" style="display:inline-block;background:#C2410C;color:#FFFFFF;'
            f'padding:13px 26px;border-radius:999px;font-weight:bold;text-decoration:none">{escape(label)}</a></p>')


_CODE = {
    "en": {
        "subject": "{code} is your PharmaAssistant code", "title": "Confirm your email", "hello": "Hi {name},",
        "ask": "Type this code on the page to finish creating your account:",
        "note": "It works for {minutes} minutes. If you did not ask for an account, ignore this email and no account is made.",
    },
    "ar": {
        "subject": "{code} رمز تأكيد حسابك في فارما أسيستنت", "title": "أكّد بريدك", "hello": "مرحبًا {name}،",
        "ask": "اكتب هذا الرمز في الصفحة لإتمام إنشاء حسابك:",
        "note": "يعمل الرمز لمدة {minutes} دقيقة. إذا لم تطلب إنشاء حساب فتجاهل هذه الرسالة، ولن يُنشأ أي حساب.",
    },
}


def _language(language: str) -> str:
    return language if language in _BRAND else "en"


def send_code(email: str, name: str, language: str, code: str, minutes: int) -> None:
    language = _language(language)
    copy = {key: value.format(name=name, code=code, minutes=minutes) for key, value in _CODE[language].items()}
    box = (f'<p dir="ltr" style="margin:18px 0;padding:16px 10px;background:#F7F5F1;border-radius:14px;text-align:center;'
           f'font-size:34px;font-weight:bold;letter-spacing:8px">{code}</p>')
    send(email, copy["subject"], "\n\n".join([copy["hello"], copy["ask"], code, copy["note"], _BRAND[language]]),
         _letter(language, copy["title"], [_p(copy["hello"]), _p(copy["ask"]), box, _p(copy["note"])]))


_RESET = {
    "en": {
        "subject": "Reset your PharmaAssistant password", "title": "Choose a new password", "hello": "Hi {name},",
        "ask": "Someone asked to reset the password of your account. Open this link within {minutes} minutes to choose a new one:",
        "button": "Choose a new password", "note": "If it wasn't you, ignore this email. Your password stays the same.",
    },
    "ar": {
        "subject": "إعادة تعيين كلمة مرور فارما أسيستنت", "title": "اختر كلمة مرور جديدة", "hello": "مرحبًا {name}،",
        "ask": "طلب أحدهم إعادة تعيين كلمة مرور حسابك. افتح هذا الرابط خلال {minutes} دقيقة لاختيار كلمة جديدة:",
        "button": "اختر كلمة مرور جديدة", "note": "إذا لم تطلب ذلك فتجاهل هذه الرسالة، وستبقى كلمة المرور كما هي.",
    },
}


def send_password_reset(email: str, name: str, language: str, link: str, minutes: int) -> None:
    language = _language(language)
    copy = {key: value.format(name=name, minutes=minutes) for key, value in _RESET[language].items()}
    send(email, copy["subject"], "\n\n".join([copy["hello"], copy["ask"], link, copy["note"], _BRAND[language]]),
         _letter(language, copy["title"], [_p(copy["hello"]), _p(copy["ask"]), _button(copy["button"], link), _p(copy["note"])]))


def send_online(email: str, link: str) -> None:
    """To the owner, once (services/notices.py)."""
    say = ["الموقع يعمل على الإنترنت، ورسائل البريد تصل. هذه الرسالة هي الدليل.",
           "أنشئ حسابك بهذا البريد نفسه، وسيصير حساب الصيدلي الذي يراجع صور العلب بعد تأكيده بالرمز."]
    send(email, "موقع فارما أسيستنت يعمل الآن", "\n\n".join([say[0], link, say[1], _BRAND["ar"]]),
         _letter("ar", "موقعك يعمل الآن", [_p(say[0]), _button("افتح الموقع", link), _p(say[1])]))
