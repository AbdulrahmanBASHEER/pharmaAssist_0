"""Bring the tables of accounts and photos up to date when the app starts.

The launcher builds the database once, so a table added later would never reach it. Each file here can run again
without harm. A login without the right to create tables leaves them alone and says so in the log."""

import logging

import psycopg

from ..config import REPO_DIR, get_settings

logger = logging.getLogger("pharmaassist")
NEWEST = "app.learned_names"                             # the last table of the last file
FILES = [REPO_DIR / "database" / "migrations" / "012_accounts_and_photos.sql"]


def ensure() -> bool:
    """Whether the tables are there, after adding them when they are not."""
    settings = get_settings()
    try:
        with psycopg.connect(settings.staff_database_url or settings.database_url, connect_timeout=5) as conn:
            app, newest = conn.execute("SELECT to_regclass('app.users') IS NOT NULL, to_regclass(%s) IS NOT NULL", (NEWEST,)).fetchone()
            if app and not newest:
                for file in FILES:
                    conn.execute(file.read_text(encoding="utf-8"))
                logger.info("Added the tables for email confirmation and box photos")
            return app
    except psycopg.Error as exc:
        logger.warning("Could not check the tables of accounts: %s", exc)
        return False
