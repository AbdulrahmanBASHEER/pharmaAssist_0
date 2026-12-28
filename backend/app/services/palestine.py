"""Medicines in Palestine: the `palestine` part of the database.

Its rows come from `data/palestine`: the national formulary, the Ministry of Health register and lists,
and what Palestinian universities published (docs/medicines-in-palestine.md). `update` loads them into the
database; everything else here reads the database. Without the tables the app works as before and these
functions return nothing."""

import csv
import hashlib
import logging
import re
import threading
from pathlib import Path

import psycopg
from psycopg import Connection

from ..config import REPO_DIR
from . import arabic_terms
from .medicine_keys import key_for_label, key_of
from .names import ARABIC, _bare, _filler, normalize

logger = logging.getLogger("pharmaassist")
DATA = REPO_DIR / "data" / "palestine"
MIGRATION = REPO_DIR / "database" / "migrations" / "008_palestine.sql"
LOCK = 7_240_116
_FACT_TERMS = {"use": "use", "avoid": "state", "caution": "state", "side_effect": "side", "interaction": "interacts"}
_LISTS = {"use": "uses", "avoid": "avoid", "caution": "cautions", "side_effect": "side_effects", "interaction": "interactions"}

_cache: dict = {"products": None, "names": None}
_lock = threading.Lock()


# Loading ------------------------------------------------------------------------------------------------

def _rows(file: str) -> list[dict]:
    with (DATA / file).open(encoding="utf-8", newline="") as handle:
        return [{k: v or None for k, v in row.items()} for row in csv.DictReader(handle)]


def _tables() -> list[tuple[str, tuple[str, ...], list[tuple]]]:
    """Every table with its rows, parents first."""
    essential = [(i, r["code"], r["name"], key_of(r["name"]), r["form"], r["group"]) for i, r in enumerate(_rows("essential_medicines.csv"), 1)]
    essential_keys = {row[3] for row in essential}
    manual = {key_of(r["name"]) for r in _rows("birzeit_manual.csv")}
    ingredients = []
    for r in _rows("ingredients.csv"):
        key = key_of(r["name_en"]) or r["ingredient"]
        ingredients.append((r["ingredient"], r["name_en"], r["name_ar"], key, key in essential_keys, key in manual))
    facts = [(int(r["entry"]), r["kind"], r["term"], _FACT_TERMS[r["kind"]], i) for i, r in enumerate(_rows("formulary_facts.csv"), 1)]
    brands = {(r["brand"], r["active_ingredient"]): (r["brand"], r["other_spellings"], r["brand_ar"], r["active_ingredient"], key_of(r["active_ingredient"]),
                                                     r["company"], r["origin"], r["source"]) for r in _rows("brands.csv")}
    return [
        ("sources", ("source", "kind", "title_en", "title_ar", "publisher_en", "publisher_ar", "year", "url", "read_on", "used_for", "read_as"),
         [tuple(r.values()) for r in _rows("sources.csv")]),
        ("terms", ("kind", "term", "name_en", "name_ar"), [(r["kind"], r["term"], r["name_en"], r["name_ar"]) for r in _rows("terms.csv")]),
        ("ingredients", ("ingredient", "name_en", "name_ar", "ingredient_key", "essential", "birzeit_manual"), ingredients),
        ("formulary_chapters", ("chapter", "name_en", "name_ar"), [tuple(r.values()) for r in _rows("formulary_chapters.csv")]),
        ("formulary_entries", ("entry", "ingredient", "chapter", "page", "pregnancy_category", "breastfeeding", "storage"),
         [(r["entry"], r["ingredient"], r["chapter"], r["page"], r["pregnancy_category"], r["breastfeeding"], (r["storage"] or "").split())
          for r in _rows("formulary_entries.csv")]),
        ("formulary_facts", ("entry", "kind", "term", "term_kind", "position"), facts),
        ("formulary_forms", ("entry", "position", "presentation", "form"),
         [(r["entry"], i, r["presentation"], r["form"]) for i, r in enumerate(_rows("formulary_forms.csv"), 1)]),
        ("products", ("product", "name", "scientific_name", "ingredient_key", "company", "company_ar", "country", "agent", "form", "pack", "origin",
                      "registered", "listed", "linked_by"),
         [(*[r[k] for k in ("product", "name", "scientific_name", "ingredient_key", "company", "company_ar", "country", "agent", "form", "pack", "origin",
                            "registered")], r["listed"] == "yes", r["linked_by"]) for r in _rows("products.csv")]),
        ("essential_medicines", ("item", "code", "name", "ingredient_key", "form", "medicine_group"), essential),
        ("brands", ("brand", "other_spellings", "brand_ar", "ingredient", "ingredient_key", "company", "origin", "source_urls"), list(brands.values())),
        ("study_findings", ("finding", "ingredient_key", "source", "text_en", "text_ar"),
         [(i, *r.values()) for i, r in enumerate(_rows("study_findings.csv"), 1)]),
    ]


def files_digest() -> str:
    """Changes when a data file, the tables or the ingredient matching change."""
    digest = hashlib.sha256()
    for path in (*sorted(DATA.glob("*.csv")), MIGRATION, Path(__file__).with_name("medicine_keys.py")):
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()


def load(conn: Connection) -> dict[str, int]:
    """Create the tables if needed and fill them from the files, in the caller's transaction."""
    conn.execute(MIGRATION.read_text(encoding="utf-8"))
    tables = _tables()
    conn.execute("TRUNCATE {} CASCADE".format(", ".join(f"palestine.{name}" for name, *_ in tables)))
    with conn.cursor() as cur:
        for name, columns, rows in tables:
            with cur.copy(f"COPY palestine.{name} ({', '.join(columns)}) FROM STDIN") as copy:
                for row in rows:
                    copy.write_row(row)
    conn.execute("DELETE FROM palestine.loads")
    conn.execute("INSERT INTO palestine.loads (files_sha256) VALUES (%s)", (files_digest(),))
    conn.execute("ANALYZE palestine.products, palestine.formulary_facts")
    return {name: len(rows) for name, _, rows in tables}


def update(database_url: str) -> int:
    """Load the files if the database has none or older ones. Returns the number of rows loaded."""
    if not DATA.is_dir():
        return 0
    with psycopg.connect(database_url) as conn:
        if not conn.execute("SELECT to_regclass('pharma.label_sets') IS NOT NULL").fetchone()[0]:
            return 0                                     # not a PharmaAssist database yet
        if not conn.execute("SELECT pg_try_advisory_xact_lock(%s)", (LOCK,)).fetchone()[0]:
            return 0
        if conn.execute("SELECT to_regclass('palestine.loads') IS NOT NULL").fetchone()[0]:
            loaded = conn.execute("SELECT files_sha256 FROM palestine.loads").fetchone()
            if loaded and loaded[0] == files_digest():
                return 0
        total = sum(load(conn).values())
    clear_cache()
    return total


# Reading ------------------------------------------------------------------------------------------------

def clear_cache() -> None:
    with _lock:
        _cache.update(products=None, names=None)


def _ready(conn: Connection) -> bool:
    return bool(conn.execute("SELECT to_regclass('palestine.loads') IS NOT NULL AS ok").fetchone()["ok"])


def _plain(text: str) -> str:
    return re.sub(r"[^a-z0-9ء-ي]+", " ", text.lower()).strip()


def products(conn: Connection) -> tuple[dict, ...]:
    """All products, kept in memory: a search compares every name by letters and by sound."""
    with _lock:
        kept = _cache["products"]
    if kept:
        return kept
    if not _ready(conn):
        return ()
    rows = conn.execute("""SELECT p.product AS id, p.name, p.scientific_name, p.ingredient_key, p.company, p.company_ar, p.country, p.agent,
                                  t.name_en AS form, t.name_ar AS form_ar, p.pack, p.origin, p.registered IS NOT NULL AS registered, p.listed
                           FROM palestine.products p LEFT JOIN palestine.terms t ON t.kind = 'form' AND t.term = p.form""").fetchall()
    out = []
    for row in rows:
        words = _plain(row["name"]).split()
        first = next((w for w in words if len(w) >= 3 and w.isalpha()), "")
        out.append({**row, "_plain": " ".join(words), "_first": first, "_sound": arabic_terms.sound(first)})
    with _lock:
        _cache["products"] = tuple(out)
    return tuple(out)


def _names(conn: Connection) -> dict[str, dict]:
    """The formulary's medicines by English and Arabic name."""
    with _lock:
        kept = _cache["names"]
    if kept:
        return kept
    if not _ready(conn):
        return {}
    names: dict[str, dict] = {}
    for row in conn.execute("SELECT ingredient, name_en, name_ar, ingredient_key FROM palestine.ingredients ORDER BY ingredient").fetchall():
        for word in (row["name_en"], row["name_ar"], re.sub(r"\s*\(.*?\)", "", row["name_en"]), re.sub(r"\s*\(.*?\)", "", row["name_ar"]), row["ingredient_key"]):
            names.setdefault(normalize(word), row)
    with _lock:
        _cache["names"] = names
    return names


def _in_formulary(conn: Connection, text: str) -> dict | None:
    """A formulary medicine named exactly, or in Arabic with a small slip (`ميروبينم`)."""
    names, typed = _names(conn), normalize(text)
    bare = typed[2:] if typed.startswith("ال") and len(typed) >= 6 else typed
    if typed in names or bare in names:
        return names.get(typed) or names[bare]
    if ARABIC.search(typed) and len(bare) >= 6:
        code = arabic_terms.sound(bare)
        close = {row["ingredient"]: row for name, row in names.items() if ARABIC.search(name) and abs(len(name) - len(bare)) <= 2
                 and arabic_terms.sound(name) == code and arabic_terms.closeness(name, bare) >= 0.8}
        if len(close) == 1:
            return next(iter(close.values()))
    return None


def key_in_text(conn: Connection, text: str) -> tuple[str | None, str | None]:
    """The medicine a question names, when the database knows it: a formulary name anywhere in it, or a
    trade name in a short question. The trade name comes second."""
    words = [w for w in re.findall(r"[^\W_]+(?:[-'][^\W_]+)*", text)]
    kept = [w for w in words if normalize(w) not in _filler()]
    for size in range(min(5, len(words)), 0, -1):
        for start in range(len(words) - size + 1):
            phrase = " ".join(words[start:start + size])
            row = next((r for r in map(lambda p: _in_formulary(conn, p), [phrase, *_bare(phrase)]) if r), None) if len(phrase) >= 4 else None
            if row:
                return row["ingredient_key"], None
    for word in kept if len(kept) <= 4 else []:
        rows = by_name(conn, word)[0] if len(word) >= 4 else []
        keys = {r["ingredient_key"] for r in rows if ARABIC.search(word) or r["_first"] == word.lower()}
        if len(keys) == 1:
            return next(iter(keys)), rows[0]["_first"].title() if ARABIC.search(word) else word
    return None, None


def _order(row: dict) -> tuple:
    return row["origin"] != "local", not row["registered"], row["_plain"]


def by_key(conn: Connection, key: str | None) -> list[dict]:
    """Products with exactly these active ingredients, those made here first."""
    return sorted((r for r in products(conn) if r["ingredient_key"] == key), key=_order) if key else []


def by_name(conn: Connection, query: str) -> tuple[list[dict], str | None]:
    """Products whose trade name starts like the search, or sounds like an Arabic one."""
    typed = _plain(query)
    if not typed:
        return [], None
    if ARABIC.search(typed):
        code = arabic_terms.sound(max(typed.split(), key=len))
        rows = [r for r in products(conn) if r["_sound"] == code] if len(code) >= 5 else []
        return (sorted(rows, key=_order), "sound") if len({r["_first"] for r in rows}) == 1 else ([], None)
    if len(typed) < 3:
        return [], None
    first = typed.split()[0]
    rows = [r for r in products(conn) if r["_plain"].startswith(typed)] or [r for r in products(conn) if len(typed) >= 5 and first == r["_first"]]
    return sorted(rows, key=lambda r: (r["_first"] != first, *_order(r))), "name" if rows else None


def medicine(conn: Connection, key: str | None) -> dict | None:
    """What the national formulary says about a medicine, each fact with its page."""
    if not key or not _ready(conn):
        return None
    head = conn.execute("SELECT * FROM palestine.ingredients WHERE ingredient_key = %s ORDER BY ingredient LIMIT 1", (key,)).fetchone()
    if head is None:
        return None
    entries = conn.execute("""SELECT e.*, c.name_en AS chapter_en, c.name_ar AS chapter_ar FROM palestine.formulary_entries e
                              JOIN palestine.formulary_chapters c USING (chapter) WHERE e.ingredient = %s ORDER BY e.page""", (head["ingredient"],)).fetchall()
    terms = {(r["kind"], r["term"]): r for r in conn.execute(
        "SELECT kind, term, name_en, name_ar FROM palestine.terms WHERE kind IN ('storage', 'breastfeeding', 'form')").fetchall()}
    named = lambda kind, term: {"name": terms[kind, term]["name_en"], "name_ar": terms[kind, term]["name_ar"]}     # noqa: E731
    out = {"id": head["ingredient"], "name": head["name_en"], "name_ar": head["name_ar"], "essential": head["essential"],
           "birzeit_manual": head["birzeit_manual"], **{name: [] for name in _LISTS.values()},
           "pages": [{"page": e["page"], "chapter": e["chapter_en"], "chapter_ar": e["chapter_ar"]} for e in entries]}
    facts = conn.execute("""SELECT f.kind, f.term, t.name_en, t.name_ar, array_agg(DISTINCT e.page ORDER BY e.page) AS pages
                            FROM palestine.formulary_facts f JOIN palestine.formulary_entries e USING (entry)
                            JOIN palestine.terms t ON (t.kind, t.term) = (f.term_kind, f.term)
                            WHERE e.ingredient = %s GROUP BY f.kind, f.term, t.name_en, t.name_ar ORDER BY min(f.position)""", (head["ingredient"],)).fetchall()
    avoided = {f["term"] for f in facts if f["kind"] == "avoid"}
    for f in facts:
        if f["kind"] != "caution" or f["term"] not in avoided:
            out[_LISTS[f["kind"]]].append({"name": f["name_en"], "name_ar": f["name_ar"], "pages": f["pages"]})
    out["forms"] = [{"text": r["presentation"], "form": terms["form", r["form"]]["name_en"], "form_ar": terms["form", r["form"]]["name_ar"], "page": r["page"]}
                    for r in conn.execute("""SELECT f.presentation, f.form, e.page FROM palestine.formulary_forms f JOIN palestine.formulary_entries e USING (entry)
                                             WHERE e.ingredient = %s ORDER BY f.position""", (head["ingredient"],)).fetchall()]
    letters = sorted({letter for e in entries for letter in (e["pregnancy_category"] or "").split("/") if letter})
    out["pregnancy_category"] = "/".join(letters) or None
    advice = [e["breastfeeding"] for e in entries if e["breastfeeding"]]
    careful = next((a for a in ("avoid", "caution", "unknown", "passes", "compatible") if a in advice), None)
    out["breastfeeding"] = named("breastfeeding", careful) if careful else None
    # storage depends on the form, so it is given only when the entries agree
    out["storage"] = [named("storage", s) for s in entries[0]["storage"]] if entries and all(e["storage"] == entries[0]["storage"] for e in entries) else []
    return out


def _answer(conn: Connection, query: str, key: str | None, rows: list[dict], how: str | None, named: int, limit: int) -> dict:
    ready = _ready(conn)
    findings = conn.execute("""SELECT f.text_en AS text, f.text_ar, f.source FROM palestine.study_findings f WHERE f.ingredient_key = %s
                               ORDER BY f.finding""", (key,)).fetchall() if ready and key else []
    info = medicine(conn, key)
    essential = bool(ready and key and conn.execute(
        "SELECT EXISTS (SELECT 1 FROM palestine.essential_medicines WHERE ingredient_key = %s) AS ok", (key,)).fetchone()["ok"])
    used = {f["source"] for f in findings} | ({"pnf-2013"} if info else set()) | ({"birzeit-2003"} if info and info["birzeit_manual"] else set())
    used |= {"moh-essential"} if essential else set()
    used |= {"moh-register"} if any(r["registered"] for r in rows) else set()
    used |= {"moh-list"} if any(r["listed"] for r in rows) else set()
    sources = conn.execute("""SELECT source, kind, title_en AS title, title_ar, publisher_en AS publisher, publisher_ar, year, url, read_on::text, read_as
                              FROM palestine.sources WHERE source = ANY(%s) ORDER BY kind, source""", (sorted(used),)).fetchall() if used else []
    return {"query": query, "matched": how, "named": named, "total": len(rows), "essential": essential, "medicine": info, "findings": findings,
            "products": [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows[:limit]], "sources": sources}


def for_label(conn: Connection, name: str, keys: list[str], limit: int) -> dict:
    """Everything here about the active ingredients of a US label."""
    key = key_for_label(keys)
    rows = by_key(conn, key)
    return _answer(conn, name, key, rows, "ingredient" if rows else None, 0, limit)


def find(conn: Connection, query: str, target: str | None, limit: int) -> dict:
    """Everything here for a search: products by trade name, then others with the same ingredients.
    `target` is the ingredient the search was read as, when it was."""
    named, how = by_name(conn, query)
    entry = _in_formulary(conn, query)
    key = entry["ingredient_key"] if entry else key_of(target) if target else None
    if named and how == "sound" and key and named[0]["ingredient_key"] != key:
        named, how = [], None                            # the known reading wins over one that only sounds alike
    if not named and key and ARABIC.search(query):       # تروفين -> TRUFEN before other ibuprofen products
        codes = {arabic_terms.sound(w) for w in _plain(query).split()}
        named = [r for r in by_key(conn, key) if len(r["_sound"]) >= 3 and r["_sound"] in codes]
        how = "sound" if named else None
    if not key:
        keys = {r["ingredient_key"] for r in named}
        key = next(iter(keys)) if len(keys) == 1 else None
    seen = {r["id"] for r in named}
    others = [r for r in by_key(conn, key) if r["id"] not in seen]
    return _answer(conn, query, key, named + others, how or ("ingredient" if others or key else None), len(named), limit)
