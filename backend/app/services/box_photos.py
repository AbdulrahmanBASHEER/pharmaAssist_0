"""Photos of boxes the search did not know, and what is learned from them.

Someone whose box was not found can type its name and agree to give the photo. Someone of the team, with a pharmacist account, then looks at it and
writes the name and the active ingredient. From then on:

- the name is a product like the others: the search, the assistant and the box reader know it (`palestine.products`);
- the box itself is known again. The classifier turns a photo into 150 numbers, and the same box gives nearly the same
  numbers next time, also when its print cannot be read. That is a suggestion to compare with the box, never an answer;
- `python -m app.cli export-photos` puts the photos in folders to train the classifier with them.

Nothing is learned without that check: a wrong name on a medicine can harm someone."""

import base64
import binascii
import hashlib
import logging
from threading import Lock

from psycopg import Connection

from . import image_search, palestine
from .medicine_keys import key_of

logger = logging.getLogger("pharmaassist")
MOST_BYTES = 3_000_000
MOST_WAITING = 5000
# Measured on 200 packs from one photo each, and 200 packs it had never seen: 45% known again, none named wrongly
ALIKE, APART = 0.95, 0.06

_kept: dict = {"known": None}
_lock = Lock()


class NotAPhoto(ValueError):
    pass


def plain_jpeg(data: bytes) -> bytes:
    """The picture alone: a phone writes the place and the time into a photo, and those are not ours to keep."""
    if data[:2] != b"\xff\xd8" or b"\xff\xd9" not in data[-64:]:
        raise NotAPhoto("Send a JPEG photo")
    out, at = bytearray(b"\xff\xd8"), 2
    while at + 4 <= len(data) and data[at] == 0xFF:
        kind = data[at + 1]
        if kind == 0xDA:                                   # the picture itself starts here
            return bytes(out + data[at:data.rindex(b"\xff\xd9") + 2])
        size = int.from_bytes(data[at + 2:at + 4], "big") + 2
        if not (0xE1 <= kind <= 0xEF and kind != 0xEE or kind == 0xFE):
            out += data[at:at + size]
        at += size
    raise NotAPhoto("Send a JPEG photo")


def _signature(image: bytes) -> list[float] | None:
    """The numbers the box classifier gives a photo, when it is installed."""
    try:
        make = getattr(image_search.get_recognizer(), "signature", None)
        return make(image) if make else None
    except Exception as exc:                               # a photo is worth keeping without them
        logger.info("No signature for a box photo: %s", exc)
        return None


def give(conn: Connection, photo: str, name: str, ingredient: str | None, read_text: str | None, user_id) -> bool:
    """Keep a photo for review. False when the same photo is here already."""
    try:
        data = base64.b64decode(photo, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise NotAPhoto("Send a JPEG photo") from exc
    image = plain_jpeg(data)
    if not 1000 <= len(image) <= MOST_BYTES:
        raise NotAPhoto("The photo is too large")
    if conn.execute("SELECT count(*) AS n FROM app.box_photos WHERE status = 'pending'").fetchone()["n"] >= MOST_WAITING:
        raise NotAPhoto("Too many photos are waiting for review")
    row = conn.execute(
        """INSERT INTO app.box_photos (user_id, image, image_sha256, read_text, said_name, said_ingredient, signature)
           VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (image_sha256) DO NOTHING RETURNING photo_id""",
        (user_id, image, hashlib.sha256(image).digest(), (read_text or "").strip()[:4000] or None, name.strip(), (ingredient or "").strip() or None, _signature(image))).fetchone()
    return row is not None


COLUMNS = "photo_id, sent_at, status, said_name, said_ingredient, read_text, name, ingredient_key, company, reviewed_at"


def waiting(conn: Connection, status: str, limit: int) -> list[dict]:
    return conn.execute(f"SELECT {COLUMNS} FROM app.box_photos WHERE status = %s ORDER BY sent_at LIMIT %s", (status, limit)).fetchall()


def picture(conn: Connection, photo_id) -> bytes | None:
    row = conn.execute("SELECT image FROM app.box_photos WHERE photo_id = %s", (photo_id,)).fetchone()
    return bytes(row["image"]) if row else None


def approve(conn: Connection, photo_id, name: str, ingredient: str | None, company: str | None, by: str) -> dict | None:
    """Learn a box: its name becomes a product, its photo a box to know again."""
    name, company = " ".join(name.split()), (company or "").strip() or None
    key = key_of(ingredient) if (ingredient or "").strip() else None
    row = conn.execute("SELECT image, signature FROM app.box_photos WHERE photo_id = %s FOR UPDATE", (photo_id,)).fetchone()
    if row is None:
        return None
    signature = row["signature"] or _signature(bytes(row["image"]))
    done = conn.execute(
        f"""UPDATE app.box_photos SET status = 'approved', name = %s, ingredient_key = %s, company = %s, signature = %s, reviewed_by = %s,
                                      reviewed_at = clock_timestamp() WHERE photo_id = %s RETURNING {COLUMNS}""",
        (name, key, company, signature, by, photo_id)).fetchone()
    listed = [r for r in palestine.products(conn) if r["origin"] != "learned" and r["_plain"].startswith(palestine._plain(name))]
    if not any(r["ingredient_key"] == key or key is None for r in listed):      # a name on the lists keeps what they say
        conn.execute("""INSERT INTO app.learned_names (name, ingredient_key, company, approved_by) VALUES (%s, %s, %s, %s)
                        ON CONFLICT (name) DO UPDATE SET ingredient_key = EXCLUDED.ingredient_key, company = COALESCE(EXCLUDED.company, app.learned_names.company),
                                                         approved_by = EXCLUDED.approved_by, approved_at = clock_timestamp()""", (name, key, company, by))
    return done


def refuse(conn: Connection, photo_id) -> bool:
    """A photo that is not of a box, or shows someone's name, is deleted."""
    return conn.execute("DELETE FROM app.box_photos WHERE photo_id = %s RETURNING 1", (photo_id,)).fetchone() is not None


def forget_cache() -> None:
    """After a review: names and boxes are read again from the database."""
    with _lock:
        _kept["known"] = None
    palestine.clear_cache()


def _known(conn: Connection) -> list[tuple[str, list[float]]]:
    with _lock:
        if _kept["known"] is not None:
            return _kept["known"]
    if not conn.execute("SELECT to_regclass('app.box_photos') IS NOT NULL AS ok").fetchone()["ok"]:
        return []
    known = [(r["name"], r["signature"]) for r in conn.execute("SELECT name, signature FROM app.box_photos WHERE status = 'approved' AND signature IS NOT NULL").fetchall()]
    with _lock:
        _kept["known"] = known
    return known


def alike(conn: Connection, signature: list[float] | None) -> str | None:
    """The learned box a photo looks like, when it looks like no other."""
    best: dict[str, float] = {}
    for name, other in _known(conn) if signature else []:
        if len(other) == len(signature):
            best[name] = max(best.get(name, -1.0), sum(a * b for a, b in zip(signature, other)))
    ranked = sorted(best.items(), key=lambda b: -b[1])
    if ranked and ranked[0][1] >= ALIKE and (len(ranked) == 1 or ranked[0][1] - ranked[1][1] >= APART):
        return ranked[0][0]
    return None
