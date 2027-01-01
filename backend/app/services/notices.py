"""One email to the owner of a public server, once: the site is online, and its email works."""

import logging
import threading
import time

import psycopg

from ..config import get_settings
from . import mailer

log = logging.getLogger("pharmaassist")
TRIES, PAUSE_SECONDS = 5, 60


def start() -> None:
    settings = get_settings()
    if settings.owner_email.strip() and settings.mail_mode == "smtp" and not settings.on_this_computer:
        threading.Thread(target=_run, name="owner-notice", daemon=True).start()


def _run() -> None:
    """The mail script collects the email from the public address, which leads here only some time after the start."""
    for _ in range(TRIES):
        time.sleep(PAUSE_SECONDS)
        if tell_owner():
            return


def tell_owner() -> bool:
    """Whether the owner knows, now or from before."""
    settings = get_settings()
    try:
        with psycopg.connect(settings.database_url, connect_timeout=10) as conn:
            new = conn.execute("INSERT INTO app.owner_notices (name) VALUES ('online') ON CONFLICT DO NOTHING RETURNING name").fetchone()
            if new:
                mailer.send_online(settings.owner_email.strip(), settings.page)      # an error takes the line back
                log.info("Told the owner that the site is online")
            return True
    except (psycopg.Error, mailer.MailError) as exc:
        log.warning("Could not tell the owner that the site is online: %s", exc)
        return False
