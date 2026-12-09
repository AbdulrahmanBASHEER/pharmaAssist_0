"""Outgoing email. With SMTP_HOST set, mail goes through that server; without it (development),
the message is written to the server log instead."""

import logging
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from html import escape

from ..config import get_settings

log = logging.getLogger("pharmaassist.mail")


class MailError(Exception):
    pass


def send(to: str, subject: str, text: str, html: str | None = None) -> None:
    settings = get_settings()
    message = EmailMessage()
    message["From"] = settings.smtp_from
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

    context = ssl.create_default_context()
    try:
        if settings.smtp_ssl:
            server = smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port,
                                      timeout=settings.smtp_timeout_seconds, context=context)
        else:
            server = smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=settings.smtp_timeout_seconds)
        with server:
            if not settings.smtp_ssl and settings.smtp_starttls:
                server.starttls(context=context)
            if settings.smtp_username:
                server.login(settings.smtp_username, settings.smtp_password or "")
            server.send_message(message)
    except (OSError, smtplib.SMTPException) as exc:
        log.error("Email to %s failed: %s", to, exc)
        raise MailError(str(exc)) from exc


_RESET = {
    "en": {
        "subject": "Reset your PharmaAssist password",
        "body": ("Hi {name},\n\nSomeone asked to reset the password for your PharmaAssist account. "
                 "Open this link within {minutes} minutes to choose a new password:\n\n{link}\n\n"
                 "If it wasn't you, ignore this email. Your password stays the same.\n\nPharmaAssist"),
        "button": "Choose a new password",
    },
    "ar": {
        "subject": "إعادة تعيين كلمة مرور PharmaAssist",
        "body": ("مرحبًا {name}،\n\nطلب أحدهم إعادة تعيين كلمة مرور حسابك في PharmaAssist. "
                 "افتح هذا الرابط خلال {minutes} دقيقة لاختيار كلمة مرور جديدة:\n\n{link}\n\n"
                 "إذا لم تطلب ذلك فتجاهل هذه الرسالة، وستبقى كلمة المرور كما هي.\n\nPharmaAssist"),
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
