"""Arabic names, international names and regional brands that point to catalogue search terms
(`pharma_api.name_aliases`). The US labels only use US English names, so `بروفين`, `باراسيتامول` or
`Panadol` would otherwise find nothing."""

import re
import time
from difflib import SequenceMatcher
from threading import Lock

from psycopg import Connection

from . import catalogue

_DIACRITICS = re.compile(r"[ؐ-ًؚ-ٰٟۖ-ۭـ]")
ARABIC = re.compile(r"[؀-ۿ]")
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9\-]*|[ء-ي٠-٩ٱ-ۓ]+|\d+")

_cache: dict = {"at": 0.0, "aliases": {}}
_lock = Lock()
_TTL_SECONDS = 600

KIND_NOTE = {
    "ingredient_name": "Searched by the English name of this ingredient.",
    "international_name": "US labels use a different name for this ingredient.",
    "regional_brand": "This brand is not in the US catalogue, so products with the same active ingredient are shown.",
}


def normalize(text: str) -> str:
    text = _DIACRITICS.sub("", text.lower())
    text = re.sub("[أإآٱ]", "ا", text)
    text = text.replace("ى", "ي").replace("ة", "ه").replace("ؤ", "و").replace("ئ", "ي")
    return re.sub(r"\s+", " ", text).strip()


def _aliases(conn: Connection) -> dict[str, dict]:
    with _lock:
        if time.monotonic() - _cache["at"] < _TTL_SECONDS and _cache["aliases"]:
            return _cache["aliases"]
    rows = conn.execute("SELECT alias, language, kind, target FROM pharma_api.name_aliases").fetchall()
    aliases = {}
    for row in rows:
        aliases.setdefault(normalize(row["alias"]), {**row})
    with _lock:
        _cache.update(at=time.monotonic(), aliases=aliases)
    return aliases


def clear_cache() -> None:
    with _lock:
        _cache.update(at=0.0, aliases={})


def _lookup(aliases: dict[str, dict], phrase: str) -> dict | None:
    key = normalize(phrase)
    if key in aliases:
        return aliases[key]
    if ARABIC.search(key):
        if key.startswith("ال") and key[2:] in aliases:   # الباراسيتامول
            return aliases[key[2:]]
        if len(key) >= 5:                                  # small spelling slips
            best, score = None, 0.0
            for alias, row in aliases.items():
                if ARABIC.search(alias) and abs(len(alias) - len(key)) <= 2:
                    ratio = SequenceMatcher(None, key, alias).ratio()
                    if ratio > score:
                        best, score = row, ratio
            if score >= 0.86:
                return best
    elif len(key) >= 6 and key.isalpha():                  # one slip in a brand name: pandol
        for alias, row in aliases.items():
            if (row["kind"] == "regional_brand" and alias[0] == key[0] and abs(len(alias) - len(key)) <= 1
                    and SequenceMatcher(None, key, alias).ratio() >= 0.9):
                return row
    return None


def interpret(conn: Connection, query: str) -> tuple[str, dict] | None:
    """Rewrite a search query whose words include a known alias. Returns (english_query, alias row)."""
    words = _WORD.findall(query)
    if not words:
        return None
    aliases = _aliases(conn)
    for size in range(min(4, len(words)), 0, -1):
        for start in range(len(words) - size + 1):
            phrase = " ".join(words[start:start + size])
            row = _lookup(aliases, phrase)
            if row:
                rewritten = words[:start] + [row["target"]] + words[start + size:]
                rewritten = [w for w in rewritten if not ARABIC.search(w)]
                return " ".join(rewritten), {**row, "typed": phrase}
    return None


def terms_in_text(conn: Connection, text: str) -> list[dict]:
    """Every alias found in a free-text question, as {target, typed, kind, start, end} word spans."""
    words = _WORD.findall(text)
    aliases = _aliases(conn)
    found, used = [], set()
    for size in range(min(4, len(words)), 0, -1):
        for start in range(len(words) - size + 1):
            span = set(range(start, start + size))
            if span & used:
                continue
            phrase = " ".join(words[start:start + size])
            row = _lookup(aliases, phrase)
            if row:
                found.append({"target": row["target"], "typed": phrase, "alias": row["alias"], "kind": row["kind"],
                              "start": start, "end": start + size})
                used |= span
    return found


def search(conn: Connection, q: str, limit: int) -> tuple[list[dict], dict | None]:
    """The catalogue search as the search page runs it: a known Arabic name, international name or
    regional brand is searched by its English ingredient. Returns (results, interpreted_as)."""
    alias = interpret(conn, q)
    if not alias:
        return catalogue.search(conn, q, limit), None
    english, row = alias
    results = catalogue.search(conn, english, limit) if english else []
    if not results and english != row["target"]:
        english = row["target"]
        results = catalogue.search(conn, english, limit)
    interpreted = {"query": english, "alias": row["typed"], "kind": row["kind"], "note": KIND_NOTE[row["kind"]]}
    if not ARABIC.search(q):
        exact = [r for r in catalogue.search(conn, q, limit) if r["match_kind"] == "exact_name"]
        known = {r["medicine_id"] for r in results}
        results = ([r for r in exact if r["medicine_id"] not in known] + results)[:limit]
    return results, interpreted
