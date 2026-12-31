"""Medicines in Palestine: the `palestine` part of the database.

Its rows come from `data/palestine`: the national formulary, the Ministry of Health register and lists,
the ministry's recalls and warnings, the leaflets local companies publish, and what Palestinian universities published;
and from `data/israel`: products that are on the price list of the Israeli Ministry of Health (docs/medicines-in-palestine.md). `update` loads them into the
database; everything else here reads the database. Without the tables the app works as before and these
functions return nothing."""

import csv
import hashlib
import logging
import re
import threading
from datetime import date, timedelta
from pathlib import Path

import psycopg
from psycopg import Connection

from ..config import REPO_DIR
from . import arabic_leaflets, arabic_terms
from .medicine_keys import key_for_label, key_of
from .names import ARABIC, _bare, _filler, is_known, normalize, ordinary
from .research import _STOP as _QUESTION_WORDS

logger = logging.getLogger("pharmaassist")
DATA = REPO_DIR / "data" / "palestine"
ISRAEL = REPO_DIR / "data" / "israel"
MIGRATIONS = [REPO_DIR / "database" / "migrations" / name for name in ("008_palestine.sql", "009_leaflets.sql", "010_notices.sql", "011_israel.sql")]
LOCK = 7_240_116
_FACT_TERMS = {"use": "use", "avoid": "state", "caution": "state", "side_effect": "side", "interaction": "interacts"}
_ACIDS = {"ascorbic": "ascorbic acid", "zoledronic": "zoledronic acid", "salicylic": "salicylic acid", "mycophenolic": "mycophenolic acid", "ursodeoxycholic": "ursodeoxycholic acid",
          "citric": "citric acid", "boric": "boric acid", "tannic": "tannic acid", "azelaic": "azelaic acid", "ferrous": "iron", "ammonium": "ammonium chloride", "benzoate": "sodium benzoate",
          "lactic": "lactic acid", "peroxide": "hydrogen peroxide", "oxide": "magnesium oxide", "hydroxide": "sodium hydroxide", "alginate": "sodium alginate", "john's wort": "St John's wort",
          "polystyrene": "sodium polystyrene sulfonate", "cetalkonium": "cetalkonium chloride", "guaiacolsulfonate": "potassium guaiacolsulfonate",
          "lauryl sulfoacetate": "sodium lauryl sulfoacetate", "papillomavirus vaccine": "human papillomavirus vaccine"}
_LISTS = {"use": "uses", "avoid": "avoid", "caution": "cautions", "side_effect": "side_effects", "interaction": "interactions"}

RECENT = {"recall": timedelta(days=4 * 365), "safety": timedelta(days=3 * 365)}       # a box from an older recall has expired

_cache: dict = {"products": None, "names": None}
_lock = threading.Lock()


# Loading ------------------------------------------------------------------------------------------------

def _rows(file: str, folder: Path = DATA) -> list[dict]:
    with (folder / file).open(encoding="utf-8", newline="") as handle:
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
    arabic = {r["company"]: r["company_ar"] for r in _rows("products.csv") if r["company_ar"]}
    israel = [(r["product"], r["name"], None, r["ingredient_key"], r["company"], r["company_ar"], "Israel", None, None, None, "israel", None, False, r["linked_by"], [], None)
              for r in _rows("products.csv", ISRAEL) if not r["also_here"]] if ISRAEL.is_dir() else []
    leaflets = [(int(r["leaflet"]), r["name"], r["ingredient_key"], r["company"], arabic.get(r["company"], r["company"]), r["source"], r["url"], r["page_url"],
                 (r["languages"] or "").split(), r["revised"]) for r in _rows("leaflets.csv")]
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
                      "registered", "listed", "linked_by", "uses", "registered_until"),
         [(*[r[k] for k in ("product", "name", "scientific_name", "ingredient_key", "company", "company_ar", "country", "agent", "form", "pack", "origin",
                            "registered")], r["listed"] == "yes", r["linked_by"], (r["uses"] or "").split(), r["registered_until"]) for r in _rows("products.csv")] + israel),
        ("ingredient_names", ("ingredient_key", "name_ar"), [tuple(r.values()) for r in _rows("names_ar.csv") + (_rows("names_ar.csv", ISRAEL) if israel else [])]),
        ("leaflets", ("leaflet", "name", "ingredient_key", "company", "company_ar", "source", "url", "page_url", "languages", "revised"), leaflets),
        ("leaflet_facts", ("leaflet", "kind", "term", "term_kind", "position"),
         [(int(r["leaflet"]), r["kind"], r["term"], _FACT_TERMS[r["kind"]], i) for i, r in enumerate(_rows("leaflet_facts.csv"), 1)]),
        ("essential_medicines", ("item", "code", "name", "ingredient_key", "form", "medicine_group"), essential),
        ("brands", ("brand", "other_spellings", "brand_ar", "ingredient", "ingredient_key", "company", "origin", "source_urls"), list(brands.values())),
        ("notices", ("notice", "published", "kind", "subject_en", "subject_ar", "brands", "ingredient_keys", "batches", "every_batch", "company", "company_ar", "expires", "url"),
         [(r["notice"], r["published"], r["kind"], r["subject_en"], r["subject_ar"], *((r[k] or "").split("; ") if r[k] else [] for k in ("brands", "ingredient_keys", "batches")),
           r["every_batch"] == "yes", r["company"], r["company_ar"], r["expires"], r["url"]) for r in _rows("notices.csv")]),
        ("controlled", ("ingredient_key", "name_ar", "level", "brands"), [tuple(r.values()) for r in _rows("controlled.csv")]),
        ("us_labels", ("ingredient_key", "set_id", "labels"), [tuple(r.values()) for r in _rows("us_labels.csv")]),
        ("us_label_facts", ("ingredient_key", "kind", "term", "term_kind", "position"),
         [(r["ingredient_key"], r["kind"], r["term"], _FACT_TERMS[r["kind"]], i) for i, r in enumerate(_rows("us_facts.csv"), 1)]),
        ("study_findings", ("finding", "ingredient_key", "source", "text_en", "text_ar"),
         [(i, *r.values()) for i, r in enumerate(_rows("study_findings.csv"), 1)]),
    ]


def files_digest() -> str:
    """Changes when a data file, the tables or the ingredient matching change."""
    digest = hashlib.sha256()
    for path in (*sorted(DATA.glob("*.csv")), *(ISRAEL / name for name in ("products.csv", "names_ar.csv") if (ISRAEL / name).is_file()), *MIGRATIONS, Path(__file__).with_name("medicine_keys.py")):
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()


def load(conn: Connection) -> dict[str, int]:
    """Create the tables if needed and fill them from the files, in the caller's transaction."""
    for migration in MIGRATIONS:
        conn.execute(migration.read_text(encoding="utf-8"))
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
                                  t.name_en AS form, t.name_ar AS form_ar, p.pack, p.origin, p.registered IS NOT NULL AS registered, p.listed,
                                  p.registered_until::text
                           FROM palestine.products p LEFT JOIN palestine.terms t ON t.kind = 'form' AND t.term = p.form""").fetchall()
    if conn.execute("SELECT to_regclass('app.learned_names') IS NOT NULL AS ok").fetchone()["ok"]:      # from photos people gave (box_photos.py)
        rows += [{**dict.fromkeys(rows[0] if rows else ()), "id": f"learned-{r['name'].lower()}", "name": r["name"], "ingredient_key": r["ingredient_key"], "company": r["company"],
                  "company_ar": r["company"], "origin": "learned", "registered": False, "listed": False}
                 for r in conn.execute("SELECT name, ingredient_key, company FROM app.learned_names ORDER BY name").fetchall()]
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
    for row in conn.execute("SELECT ingredient_key, name_ar FROM palestine.ingredient_names").fetchall():
        for word in (row["ingredient_key"], row["name_ar"], re.sub(r"\s*\(.*?\)", "", row["name_ar"])):
            names.setdefault(normalize(word), {"ingredient": row["ingredient_key"], "name_en": row["ingredient_key"], **row})
    for name, word in arabic_leaflets.NAMES_AR.items():
        if key := key_of(name):
            names.setdefault(normalize(word.removeprefix("ال")), {"ingredient": key, "name_en": name, "ingredient_key": key, "name_ar": word})
    with _lock:
        _cache["names"] = names
    return names


def _in_formulary(conn: Connection, text: str, slips: bool = True) -> dict | None:
    """A formulary medicine named exactly, or in Arabic with a small slip (`ميروبينم`)."""
    names, typed = _names(conn), normalize(text)
    bare = typed[2:] if typed.startswith("ال") and len(typed) >= 6 else typed
    if typed in names or bare in names:
        return names.get(typed) or names[bare]
    if slips and ARABIC.search(typed) and len(bare) >= 6 and not ordinary(typed):
        code = arabic_terms.sound(bare)
        close = {row["ingredient"]: row for name, row in names.items() if ARABIC.search(name) and abs(len(name) - len(bare)) <= 2
                 and arabic_terms.sound(name) == code and arabic_terms.closeness(name, bare) >= 0.8}
        if len(close) == 1:
            return next(iter(close.values()))
    return None


FORM_WORDS = frozenset("tab tabs tablet tablets cap caps capsule capsules oint ointment cream gel syrup susp suspension solution inhaler inhalation spray drops injection amp vial".split())


def _own_name(rows: list[dict], word: str) -> bool:
    """Whether an ordinary word is a trade name by itself (`Foster 100/6`), not the start of one (`Sleep Aid`)."""
    rest = [r["_plain"].split()[1:2] for r in rows if r["_first"] == word.lower()]
    return any(not r or r[0][0].isdigit() or r[0] in FORM_WORDS for r in rest)


def key_in_text(conn: Connection, text: str) -> tuple[str | None, str | None]:
    """The medicine a question names, when the database knows it: a formulary name anywhere in it, or a
    trade name in a short question. The trade name comes second."""
    words = [w for w in re.findall(r"[^\W_]+(?:[-'][^\W_]+)*", text)]
    kept = [w for w in words if normalize(w) not in _filler() and w.lower() not in _QUESTION_WORDS]
    kept = [w for w in kept if w.lower() not in FORM_WORDS] or kept
    spans = [(start, size) for size in range(min(5, len(words)), 0, -1) for start in range(len(words) - size + 1)]
    for slips in (False, True):                          # a name written right anywhere in it comes before a likely slip
        for start, size in spans:
            phrase = " ".join(words[start:start + size])
            options = [phrase, *_bare(phrase)] if len(phrase) >= 4 else [phrase] if len(phrase) == 3 and ARABIC.search(phrase) and not slips else []
            row = next((r for r in (_in_formulary(conn, p, slips) for p in options) if r), None)
            if row and (len(kept) == 1 or ARABIC.search(phrase) or not ordinary(phrase)):      # not the water in "how much water"
                return row["ingredient_key"], None
    for i, word in enumerate(kept if len(kept) <= 4 else []):
        if ordinary(word) and (ARABIC.search(word) or len(kept) > 1):
            both = " ".join(kept[i:i + 2]).lower()         # "deep" alone means nothing, "Deep Relief" is a name
            rows = [r for r in products(conn) if r["_plain"].startswith(both)] if " " in both and not ARABIC.search(both) else []
            if _one_key(rows):
                return _one_key(rows), both.title()
            continue
        rows = by_name(conn, word)[0] if len(word) >= 4 else []
        if ordinary(word) and not _own_name(rows, word):
            continue
        key = _one_key([r for r in rows if ARABIC.search(word) or r["_first"] == word.lower()])
        if key:
            return key, rows[0]["_first"].title() if ARABIC.search(word) or word.islower() else word
        if key := _by_leaflet(conn, word):
            return key, word
    return None, None


def _order(row: dict) -> tuple:
    return row["origin"] != "local", row["origin"] == "israel", not row["registered"], row["_plain"]


def by_key(conn: Connection, key: str | None) -> list[dict]:
    """Products with exactly these active ingredients, those made here first."""
    return sorted((r for r in products(conn) if r["ingredient_key"] == key), key=_order) if key else []


def _one_key(rows: list[dict]) -> str | None:
    """The ingredients these products share. Those on the Palestinian lists decide when the Israeli list has others."""
    keys = {r["ingredient_key"] for r in rows if r["origin"] != "israel"} or {r["ingredient_key"] for r in rows}
    return next(iter(keys)) if len(keys) == 1 else None


def by_name(conn: Connection, query: str) -> tuple[list[dict], str | None]:
    """Products whose trade name starts like the search, or sounds like an Arabic one."""
    typed = _plain(query)
    if not typed:
        return [], None
    if ARABIC.search(typed):
        word = max(typed.split(), key=len)
        code = arabic_terms.sound(word)
        rows = [r for r in products(conn) if r["_sound"] == code] if len(code) >= (3 if len(word) >= 5 else 5) else []
        if len(code) < 5 and rows:                       # a short sound fits many names, so the vowels must agree too
            near = {first: arabic_terms.spelled_alike(word, first) for first in {r["_first"] for r in rows}}
            rows = [r for r in rows if near[r["_first"]] >= 0.85 and near[r["_first"]] == max(near.values())]
        if len({r["_first"] for r in rows}) > 1:          # two names with one sound: the one spelled closer, or else the one sold here
            near = {first: arabic_terms.spelled_alike(word, first) for first in {r["_first"] for r in rows}}
            best = {first for first, score in near.items() if score >= max(near.values()) - 0.06 and score >= 0.85}
            here = {r["_first"] for r in rows if r["origin"] != "israel"}
            one = best if len(best) == 1 else best & here if len(best & here) == 1 else here
            rows = [r for r in rows if r["_first"] in one]
        return (sorted(rows, key=_order), "sound") if len({r["_first"] for r in rows}) == 1 else ([], None)
    if len(typed) < 3:
        return [], None
    first = typed.split()[0]
    rows = [r for r in products(conn) if r["_plain"].startswith(typed)] or [r for r in products(conn) if len(typed) >= 5 and first == r["_first"]]
    return sorted(rows, key=lambda r: (r["_first"] != first, *_order(r))), "name" if rows else None


_ALIKE = (("ph", "f"), ("ck", "k"), ("x", "ks"), ("ce", "se"), ("ci", "si"), ("cy", "si"), ("c", "k"), ("q", "k"), ("y", "i"), ("ee", "i"), ("z", "s"), ("v", "f"))


def _alike(text: str) -> str:
    for a, b in _ALIKE:
        text = text.replace(a, b)
    return re.sub(r"(.)\1", r"\1", text)


def closest(conn: Connection, text: str, common: bool = False) -> list[dict]:
    """The trade names nearest to a misspelled one, also when it was split in two (`امكسي كيير`, `amoxi cer` for
    Amoxicare), best first: name, ingredient_key and a score up to 1. Ordinary words are left out unless `common`."""
    words = _plain(text).split()
    whole = "".join(words)
    if not 4 <= len(whole) <= 24 or ordinary(whole) and not common:
        return []
    least = 0.88 if ordinary(text) else 0.8              # two ordinary words can still be a name split in two
    arabic, best = bool(ARABIC.search(whole)), {}
    brands = {r["_first"]: r for r in products(conn) if len(r["_first"]) >= 4 and r["ingredient_key"]}
    for typed in {whole} | {w for w in words if len(w) >= 4 and (common or not ordinary(w))}:
        code, letters = arabic_terms.sound(typed), _alike(typed)
        for brand, row in brands.items():
            if abs(len(brand) - len(typed)) > 4:
                continue
            spelled = arabic_terms.spelled_alike(typed, brand) if arabic else 0
            score = (spelled if spelled >= 0.88 and code == row["_sound"] else 0) if arabic and len(code) < 3 else \
                (arabic_terms.closeness(code, row["_sound"]) + spelled) / 2 if arabic else \
                max(arabic_terms.closeness(typed, brand), arabic_terms.closeness(letters, _alike(brand)))
            score *= 0.6 + 0.4 * len(typed) / len(whole)          # a name that explains all that was typed comes first
            if score >= 0.74 and score > best.get(brand, 0):
                best[brand] = score
    ranked = sorted(best.items(), key=lambda b: -b[1])[:5]
    if not ranked or ranked[0][1] < least:
        return []
    return [{"name": brand.title(), "ingredient_key": brands[brand]["ingredient_key"], "score": round(score, 3)} for brand, score in ranked if score >= ranked[0][1] - 0.12]


def surely(near: list[dict]) -> dict | None:
    """The one trade name that was meant, when no other is nearly as close."""
    clear = near and near[0]["score"] >= 0.88 and all(n["ingredient_key"] == near[0]["ingredient_key"] or n["score"] <= near[0]["score"] - 0.06 for n in near[1:])
    return near[0] if clear else None


def leaflets(conn: Connection, key: str | None, names: list[str] = ()) -> list[dict]:
    """The companies' own leaflets for these active ingredients, those of the named products first."""
    if not key or not _ready(conn):
        return []
    rows = conn.execute("""SELECT leaflet AS id, name, company, company_ar, source, url, languages, revised FROM palestine.leaflets
                           WHERE ingredient_key = %s ORDER BY name""", (key,)).fetchall()
    firsts = {name.lower().split()[0] for name in names if name.split()}
    return sorted(rows, key=lambda r: re.split(r"[\s\-]", r["name"].lower())[0] not in firsts)


def _names_of(conn: Connection, key: str) -> tuple[str, str | None]:
    """A readable name for a key in English and, when every ingredient has one, in Arabic."""
    parts = key.split("+")
    known = {r["ingredient_key"]: (r["name_en"], r["name_ar"]) for r in conn.execute(
        "SELECT ingredient_key, min(name_en) AS name_en, min(name_ar) AS name_ar FROM palestine.ingredients WHERE ingredient_key = ANY(%s) GROUP BY 1", (parts,)).fetchall()}
    known |= {r["ingredient_key"]: (r["ingredient_key"], r["name_ar"]) for r in conn.execute(
        "SELECT ingredient_key, name_ar FROM palestine.ingredient_names WHERE ingredient_key = ANY(%s)", (parts,)).fetchall()}
    english = [_ACIDS.get(p, known[p][0] if p in known else p) for p in parts]
    arabic = [known[p][1] if p in known else arabic_leaflets.NAMES_AR.get(p) for p in parts]
    return " + ".join(english), " + ".join(arabic) if all(arabic) else None


def _from_leaflets(conn: Connection, key: str) -> dict | None:
    """A medicine the formulary does not have, from the companies' leaflets, or else the US label of the same
    ingredient, or else the uses in the ministry's register."""
    out = {"id": key, "essential": False, "birzeit_manual": False, **{name: [] for name in _LISTS.values()}, "pages": [], "forms": [],
           "pregnancy_category": None, "breastfeeding": None, "storage": []}
    out["name"], out["name_ar"] = _names_of(conn, key)
    out["name_ar"] = out["name_ar"] or out["name"]
    facts = conn.execute("""SELECT f.kind, f.term, t.name_en, t.name_ar, array_agg(l.name ORDER BY l.name) AS leaflets
                            FROM palestine.leaflet_facts f JOIN palestine.leaflets l USING (leaflet) JOIN palestine.terms t ON (t.kind, t.term) = (f.term_kind, f.term)
                            WHERE l.ingredient_key = %s GROUP BY f.kind, f.term, t.name_en, t.name_ar ORDER BY count(*) DESC, min(f.position)""", (key,)).fetchall()
    basis = "leaflet" if facts else "us_label"
    if not facts:
        facts = conn.execute("""SELECT f.kind, f.term, t.name_en, t.name_ar, '{}'::text[] AS leaflets
                                FROM palestine.us_label_facts f JOIN palestine.terms t ON (t.kind, t.term) = (f.term_kind, f.term)
                                WHERE f.ingredient_key = %s ORDER BY f.position""", (key,)).fetchall()
        label = conn.execute("SELECT set_id FROM palestine.us_labels WHERE ingredient_key = %s", (key,)).fetchone()
        out["us_label_url"] = f"https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid={label['set_id']}" if label else None
    avoided = {f["term"] for f in facts if f["kind"] == "avoid"}
    for f in facts:
        if f["kind"] != "caution" or f["term"] not in avoided:
            out[_LISTS[f["kind"]]].append({"name": f["name_en"], "name_ar": f["name_ar"], "leaflets": f["leaflets"]})
    if not out["uses"]:                                  # a use that only one product of many names is left out
        out["uses"] = conn.execute("""WITH p AS (SELECT uses FROM palestine.products WHERE ingredient_key = %s AND uses <> '{}')
                                      SELECT t.name_en AS name, t.name_ar FROM p, unnest(p.uses) AS used JOIN palestine.terms t ON t.kind = 'use' AND t.term = used
                                      GROUP BY t.term, t.name_en, t.name_ar HAVING count(*) * 3 >= (SELECT count(*) FROM p) ORDER BY count(*) DESC, t.name_en LIMIT 8""",
                                   (key,)).fetchall()
        kinds = {"Type 2 diabetes", "Diabetes that needs insulin"} & {u["name"] for u in out["uses"]}
        out["uses"] = [u for u in out["uses"] if not kinds or u["name"] != "Diabetes"]
    out["basis"] = basis if facts else "register"
    return out if facts or out["uses"] else None


def only_named(conn: Connection, key: str) -> dict | None:
    """A medicine whose name is all we have, in the shape `medicine` gives."""
    name, name_ar = _names_of(conn, key)
    if not by_key(conn, key):
        return None
    return {"id": key, "basis": "none", "name": name, "name_ar": name_ar or name, "essential": False, "birzeit_manual": False, **{x: [] for x in _LISTS.values()},
            "pages": [], "forms": [], "pregnancy_category": None, "breastfeeding": None, "storage": []}


def _by_leaflet(conn: Connection, query: str) -> str | None:
    """The ingredients of a leaflet with this trade name: some medicines have one but are on neither ministry list."""
    typed = _plain(query)
    if len(typed) < 4 or not _ready(conn):
        return None
    word = typed.split()[0]
    rows = conn.execute("SELECT lower(name) AS name, ingredient_key FROM palestine.leaflets ORDER BY length(name), name").fetchall()
    if ARABIC.search(typed):
        found = [r for r in rows if arabic_terms.spelled_alike(typed.replace(" ", ""), re.split(r"[\s\-]", r["name"])[0]) >= 0.85]
    else:
        found = [r for r in rows if _plain(r["name"]).startswith(typed)] or [r for r in rows if _plain(r["name"]).split()[0] == word]
    return found[0]["ingredient_key"] if found else None


def _by_notice(conn: Connection, query: str) -> str | None:
    """The ingredient of a brand that is no longer on the lists but that the ministry once recalled, like Zantac."""
    typed = _plain(query)
    rows = conn.execute("""SELECT DISTINCT ingredient_keys FROM palestine.notices, unnest(brands) AS brand WHERE split_part(brand, ' ', 1) = %s
                           AND cardinality(ingredient_keys) = 1 AND cardinality(brands) = 1""", (typed.split()[0],)).fetchall() if len(typed) >= 6 and _ready(conn) else []
    return rows[0]["ingredient_keys"][0] if len(rows) == 1 else None


def medicine(conn: Connection, key: str | None) -> dict | None:
    """What the national formulary says about a medicine, each fact with its page. Where the formulary does
    not have it: what the companies' leaflets say, or the uses in the ministry's register."""
    if not key or not _ready(conn):
        return None
    head = conn.execute("SELECT * FROM palestine.ingredients WHERE ingredient_key = %s ORDER BY ingredient LIMIT 1", (key,)).fetchone()
    if head is None:
        return _from_leaflets(conn, key)
    entries = conn.execute("""SELECT e.*, c.name_en AS chapter_en, c.name_ar AS chapter_ar FROM palestine.formulary_entries e
                              JOIN palestine.formulary_chapters c USING (chapter) WHERE e.ingredient = %s ORDER BY e.page""", (head["ingredient"],)).fetchall()
    terms = {(r["kind"], r["term"]): r for r in conn.execute(
        "SELECT kind, term, name_en, name_ar FROM palestine.terms WHERE kind IN ('storage', 'breastfeeding', 'form')").fetchall()}
    named = lambda kind, term: {"name": terms[kind, term]["name_en"], "name_ar": terms[kind, term]["name_ar"]}     # noqa: E731
    out = {"id": head["ingredient"], "basis": "formulary", "name": head["name_en"], "name_ar": head["name_ar"], "essential": head["essential"],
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


def controlled(conn: Connection, key: str | None, query: str) -> dict | None:
    """Whether one of the ingredients, or the trade name searched for, is on the ministry's list of narcotic and
    controlled medicines."""
    if not _ready(conn):
        return None
    return conn.execute("""SELECT ingredient_key AS ingredient, name_ar AS ingredient_ar, level FROM palestine.controlled
                           WHERE ingredient_key = ANY(%s) OR lower(%s) = ANY(string_to_array(lower(brands), ', '))
                           ORDER BY level DESC LIMIT 1""", ((key or "").split("+"), query.strip())).fetchone()


def components(conn: Connection, key: str | None) -> list[dict]:
    """The single ingredients of a combination, so that each can be looked up."""
    return [{"name": name, "name_ar": name_ar or name} for name, name_ar in (_names_of(conn, part) for part in key.split("+"))] if key and "+" in key and _ready(conn) else []


def notices(conn: Connection, key: str | None, query: str, named: list[dict]) -> list[dict]:
    """What the ministry published about this trade name (`about: name`) or about another product with the same
    ingredients (`about: ingredient`), the ones that matter now first."""
    if not _ready(conn):
        return []
    typed, parts, today, out = _plain(query), set((key or "").split("+")) - {""}, date.today(), []
    names = {r["_plain"] for r in named} | ({typed} if len(typed) >= 3 else set())
    for n in conn.execute("SELECT * FROM palestine.notices ORDER BY published DESC, notice").fetchall():
        own = any(f"{name} ".startswith(f"{brand} ") or len(typed) >= 4 and f"{brand} ".startswith(f"{typed} ") for brand in n["brands"] for name in names)
        own = own or n["kind"] == "unsafe" and len(typed) >= 4 and f" {typed} " in f" {_plain(n['subject_en'])} {_plain(n['subject_ar'])} "
        whole = not n["brands"] and n["every_batch"]                                  # every medicine with the ingredient
        same = key in n["ingredient_keys"] or n["kind"] == "safety" and bool(parts & set(n["ingredient_keys"]))
        if not own and not same:
            continue
        recent = today - n["published"] <= RECENT.get(n["kind"], timedelta.max)
        out.append({"id": n["notice"], "published": n["published"], "kind": n["kind"], "subject": n["subject_en"], "subject_ar": n["subject_ar"],
                    "about": "name" if own or whole else "ingredient", "now": whole or recent and (own or n["kind"] == "safety"),
                    **{k: n[k] for k in ("batches", "every_batch", "company", "company_ar", "expires", "url")}})
    return sorted(out, key=lambda n: (not n["now"], n["about"] != "name"))


def noticed_in_text(conn: Connection, text: str) -> str | None:
    """A product the ministry wrote about whose whole name stands in a question."""
    typed = f" {_plain(text)} "
    rows = conn.execute("SELECT brand FROM palestine.notices, unnest(brands) AS brand WHERE length(brand) >= 4 AND position(' ' || brand || ' ' IN %s) > 0 ORDER BY length(brand) DESC LIMIT 5",
                        (typed,)).fetchall() if _ready(conn) else []
    return next((r["brand"] for r in rows if typed.strip() == r["brand"] or not ordinary(r["brand"])), None)


def _answer(conn: Connection, query: str, key: str | None, rows: list[dict], how: str | None, named: int, limit: int) -> dict:
    ready = _ready(conn)
    findings = conn.execute("""SELECT f.text_en AS text, f.text_ar, f.source FROM palestine.study_findings f WHERE f.ingredient_key = %s
                               ORDER BY f.finding""", (key,)).fetchall() if ready and key else []
    info = medicine(conn, key)
    essential = bool(ready and key and conn.execute(
        "SELECT EXISTS (SELECT 1 FROM palestine.essential_medicines WHERE ingredient_key = %s) AS ok", (key,)).fetchone()["ok"])
    own = leaflets(conn, key, [r["name"] for r in (rows[:named] if named else [])])
    used = {f["source"] for f in findings} | ({"pnf-2013"} if info and info["basis"] == "formulary" else set()) | {r["source"] for r in own} | ({"birzeit-2003"} if info and info["birzeit_manual"] else set())
    told = notices(conn, key, query, rows[:named])
    strict = controlled(conn, key, query)
    used |= ({"moh-notices"} if told else set()) | ({"moh-controlled"} if strict else set()) | ({"us-labels"} if info and info["basis"] == "us_label" else set())
    used |= {"moh-essential"} if essential else set()
    used |= {"moh-register"} if any(r["registered"] for r in rows) or info and info["basis"] == "register" else set()
    used |= {"moh-list"} if any(r["listed"] for r in rows) else set()
    used |= {"il-list"} if any(r["origin"] == "israel" for r in rows) else set()
    sources = conn.execute("""SELECT source, kind, title_en AS title, title_ar, publisher_en AS publisher, publisher_ar, year, url, read_on::text, read_as
                              FROM palestine.sources WHERE source = ANY(%s) ORDER BY kind, source""", (sorted(used),)).fetchall() if used else []
    name, name_ar = _names_of(conn, key) if ready and key else (None, None)
    return {"query": query, "matched": how, "named": named, "total": len(rows), "ingredient": {"name": name, "name_ar": name_ar or name} if name else None, "essential": essential, "controlled": strict, "notices": told,
            "medicine": info, "components": components(conn, key), "leaflets": own, "findings": findings,
            "products": [{k: v for k, v in r.items() if not k.startswith("_")} for r in rows[:limit]], "sources": sources}


def for_label(conn: Connection, summary: dict, limit: int) -> dict:
    """Everything here about the active ingredients of a US label."""
    key = key_for_label(summary)
    rows = by_key(conn, key)
    return _answer(conn, summary["name"] or "", key, rows, "ingredient" if rows else None, 0, limit)


def find(conn: Connection, query: str, target: str | None, limit: int) -> dict:
    """Everything here for a search: products by trade name, then others with the same ingredients.
    `target` is the ingredient the search was read as, when it was."""
    named, how = by_name(conn, query)
    entry = _in_formulary(conn, query)
    key, near = entry["ingredient_key"] if entry else key_of(target) if target else None, []
    if named and how == "sound" and key and named[0]["ingredient_key"] != key:
        if arabic_terms.spelled_alike(_plain(query).replace(" ", ""), named[0]["_first"]) >= 0.95 and not is_known(conn, query) and normalize(query) not in _names(conn):
            key = None                                   # ديكساكول is Dexacol, not a slip in ديكسامول
        else:
            named, how = [], None                        # the known reading wins over one that only sounds alike
    if not named and key and ARABIC.search(query):       # تروفين -> TRUFEN before other ibuprofen products
        codes = {arabic_terms.sound(w) for w in _plain(query).split()}
        named = [r for r in by_key(conn, key) if len(r["_sound"]) >= 3 and r["_sound"] in codes]
        how = "sound" if named else None
    if not key:
        typed = key_of(query) if not named else None
        key = (_one_key(named) if named and _one_key(named) else typed if typed and by_key(conn, typed) else _by_leaflet(conn, query) or _by_notice(conn, query))
        near = closest(conn, query) if not named and not key else []
        meant = surely(near) if len(query) >= 5 else None
        if meant:
            named, how, key = [r for r in products(conn) if r["_first"] == meant["name"].lower()], "similar", meant["ingredient_key"]
    seen = {r["id"] for r in named}
    others = [r for r in by_key(conn, key) if r["id"] not in seen]
    return {**_answer(conn, query, key, named + others, how or ("ingredient" if others or key else None), len(named), limit),
            "near": [n["name"] for n in near] if not named and not key else []}
