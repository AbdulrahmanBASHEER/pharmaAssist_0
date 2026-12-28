"""Bring a database up to date with the files in `data`.

`data/palestine` is loaded into the `palestine` tables of any PharmaAssist database (palestine.py). The rest of
this file is about the label snapshots in `data/openfda`.

The launcher builds the demo database once, so a snapshot added later would never reach it. At start the
app imports the snapshots the database does not have and publishes them the way `dev-publish` did. It only
does so where nearly all live labels were published by `dev-publish`: a database whose labels a
pharmacist reviews is left alone, and new labels go through the normal review there."""

import importlib.util
import logging
import sys
import threading

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from ..config import REPO_DIR, get_settings
from . import names, palestine

logger = logging.getLogger("pharmaassist")
LOCK = 7_240_115


def _importer():
    spec = importlib.util.spec_from_file_location("pharma_import_labels", REPO_DIR / "database" / "import_labels.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def update(database_url: str) -> int:
    """Import and publish what is missing. Returns how many labels were published."""
    from ..cli import DEV_NOTE, publish_newest

    folder = REPO_DIR / "data" / "openfda"
    if not folder.is_dir():
        return 0
    with psycopg.connect(database_url, row_factory=dict_row) as conn:
        if not conn.execute("SELECT to_regclass('pharma.import_batches') IS NOT NULL AS ok").fetchone()["ok"]:
            return 0
        have = {r["dataset_key"] for r in conn.execute("SELECT dataset_key FROM pharma.import_batches").fetchall()}
        missing = [p for p in sorted(folder.iterdir()) if p.is_dir() and not p.name.startswith(".") and p.name not in have]
        if not have or not missing or not conn.execute("SELECT pg_try_advisory_xact_lock(%s) AS ok", (LOCK,)).fetchone()["ok"]:
            return 0
        staff = conn.execute(
            """SELECT (SELECT r.pharmacist_id FROM pharma.label_publications p JOIN pharma.label_reviews r USING (review_id)
                       WHERE r.notes = %(note)s LIMIT 1) AS pharmacist,
                      (SELECT admin_id FROM pharma.publication_events WHERE notes = %(note)s LIMIT 1) AS admin,
                      (SELECT avg((r.notes = %(note)s)::int) FROM pharma.label_publications p
                       JOIN pharma.label_reviews r USING (review_id)) AS demo_share""", {"note": DEV_NOTE}).fetchone()
        if not staff["pharmacist"] or not staff["admin"] or staff["demo_share"] < 0.9:
            return 0
        tool, new = _importer(), []
        for path in missing:
            snapshot = tool.read_snapshot(path)
            new += [label["label_id"] for label in snapshot.payloads[1]["labels"]]
            conn.execute("SELECT pharma.import_label_batch(%s, %s, %s, %s, %s, %s, %s)",
                         (snapshot.key, *snapshot.digests, *(Jsonb(d) for d in snapshot.payloads)))
        published = publish_newest(conn, staff["pharmacist"], staff["admin"], new)
    names.clear_cache()
    return published


def start() -> threading.Thread | None:
    """Run the update beside the app, so the pages open right away."""
    settings = get_settings()
    if not settings.bundled_updates:
        return None

    def run():
        url = settings.staff_database_url or settings.database_url
        try:
            rows = palestine.update(url)
            if rows:
                logger.info("Loaded the medicines in Palestine: %d rows", rows)
        except Exception as exc:
            logger.warning("Could not load the medicines in Palestine: %s", exc)
        try:
            count = update(url)
            if count:
                logger.info("Added %d new medicine labels to the database", count)
        except Exception as exc:                        # the app works without them
            logger.warning("Could not add the new medicine labels: %s", exc)

    thread = threading.Thread(target=run, name="bundled-labels", daemon=True)
    thread.start()
    return thread
