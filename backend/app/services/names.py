"""Arabic names, international names and regional brands that point to catalogue search terms
(`pharma_api.name_aliases`). The US labels only use US English names, so `بروفين`, `باراسيتامول` or
`Panadol` would otherwise find nothing. `arabic_terms` adds brands as they are pronounced, needs such
as `صداع`, and matching by sound."""

import re
import time
from difflib import SequenceMatcher
from functools import lru_cache
from itertools import zip_longest
from threading import Lock

from psycopg import Connection

from ..config import REPO_DIR
from . import arabic_leaflets, arabic_terms, catalogue
from .medicine_keys import key_of

_DIACRITICS = re.compile(r"[ؐ-ًؚ-ٰٟۖ-ۭـ]")
ARABIC = re.compile(r"[؀-ۿ]")
_WORD = re.compile(r"[A-Za-z][A-Za-z0-9\-]*|[ء-ي٠-٩ٱ-ۓ]+|\d+")

_cache: dict = {"at": 0.0, "aliases": {}, "names": {}, "brands": {}, "missing": {}, "absent": [], "others": frozenset()}
_lock = Lock()
_TTL_SECONDS = 600

# First words of store-brand names that are ordinary English
_PLAIN = frozenset("""allergy extra regular infants children childrens adult nighttime daytime multi strength relief severe basic good
best leader signature health complete medique equate careone walgreens walgreen concentrated maximum reducer""".split())

KIND_NOTE = {
    "ingredient_name": "Searched by the English name of this ingredient.",
    "international_name": "US labels use a different name for this ingredient.",
    "regional_brand": "This brand is not in the US catalogue, so products with the same active ingredient are shown.",
    "catalogue_brand": "Matched by how the name sounds. Check it against your pack.",
    "use": "Their labels name this use. This is not a recommendation: ask your pharmacist which one suits you.",
    "not_available": "We know this medicine, but its label is not in our catalogue. Ask your pharmacist about it.",
}
LOCAL_NOTE = ("{where}. Its own leaflet is not here, so products with the same active ingredient are shown. "
              "Check the strength on your pack.")
LEAFLET_NOTE = ("{where}. Its company's own leaflet is linked below, with products that have the same active ingredient. "
                "Check the strength on your pack.")


def normalize(text: str) -> str:
    text = _DIACRITICS.sub("", text.lower())
    text = re.sub("[أإآٱ]", "ا", text)
    text = text.replace("ى", "ي").replace("ة", "ه").replace("ؤ", "و").replace("ئ", "ي")
    return re.sub(r"\s+", " ", text).strip()


def _has_label(generics: set[str], term: str) -> bool:
    """Whether a label has this ingredient alone (`bisoprolol fumarate`), or this very combination."""
    return any(g == term or (g.startswith(term + " ") and not re.search(r"\band\b|\bwith\b|[,/;]", g[len(term):])) for g in generics)


def _aliases(conn: Connection) -> dict[str, dict]:
    with _lock:
        if time.monotonic() - _cache["at"] < _TTL_SECONDS and _cache["aliases"]:
            return _cache["aliases"]
    rows = conn.execute("SELECT alias, language, kind, target FROM pharma_api.name_aliases").fetchall()
    aliases = {}
    shown: dict[tuple[str, str], str] = {}   # one spelling to suggest for each name, not its misspellings
    for target, words in arabic_terms.BRANDS.items():
        for word in arabic_terms.terms(words):
            shown.setdefault((target, arabic_terms.sound(word)), word)
    for row in rows:
        name = shown.setdefault((row["target"], arabic_terms.sound(row["alias"])), row["alias"])
        aliases.setdefault(normalize(row["alias"]), {**row, "shown": name if row["language"] == "ar" else row["alias"].title()})
    for target, words in arabic_terms.BRANDS.items():
        for word in arabic_terms.terms(words):
            aliases.setdefault(normalize(word), {"alias": word, "language": "ar", "kind": "regional_brand", "target": target,
                                                "shown": shown[target, arabic_terms.sound(word)]})
    # Names on the labels themselves, by the sound of their first word: advil -> dfl
    brands: dict[str, str] = {}
    names: dict[str, str] = {}
    for row in conn.execute("""SELECT DISTINCT attributes->'brand_name'->>0 AS brand, attributes->'generic_name'->>0 AS generic
                               FROM pharma_api.medicines"""):
        generic = (row["generic"] or "").lower()
        for name in filter(None, (row["brand"], row["generic"])):
            names.setdefault(name.lower(), generic)
        word = (row["brand"] or "").lower().split(" ")[0]
        if len(word) >= 5 and word.isalpha() and word not in generic and word not in _PLAIN:
            brands.setdefault(arabic_terms.sound(word), word)
    generics = set(names.values())
    missing: dict[str, tuple[str, str]] = {}
    absent: list[tuple[str, str, str]] = []           # brand, ingredient, Arabic name: known, but no label here

    def add(word: str, target: str, shown: str, note: str | None = None, kind: str = "regional_brand") -> None:
        row = aliases.setdefault(normalize(word), {"alias": word, "language": "ar" if ARABIC.search(word) else "en",
                                                   "kind": kind, "target": target, "shown": shown})
        if note and row["target"] == target and row["kind"] == "regional_brand":
            row["note"] = note

    for name, arabic in arabic_leaflets.NAMES_AR.items():      # the ingredient's own Arabic name
        if " " not in arabic and _has_label(generics, name):
            add(arabic.removeprefix("ال"), name, arabic.removeprefix("ال"), kind="ingredient_name")
    by_key: dict[str, str] = {}                      # the same ingredient under the name used here: norethisterone, ساليبوتامول
    for generic in sorted(generics, key=lambda g: (len(g), g)):
        by_key.setdefault(key_of(generic) or "", generic)
    for key, words in arabic_terms.ingredient_names():
        target = by_key.get(key)
        for word in words if target else []:
            if not any(n.startswith(word) for n in names):
                add(word, target, word, kind="ingredient_name")
    for brand in arabic_terms.LOCAL_BRANDS:           # sold here
        name, target, company = brand["brand"].lower(), brand["catalogue_term"], brand["company"]
        arabic = arabic_terms.terms(brand["brand_ar"])
        words = [brand["brand"], *arabic_terms.terms(brand["other_spellings"]), *arabic]
        if any(n.split(" ")[0] == name for n in names):         # its own label is here
            continue
        if not _has_label(generics, target):
            if name not in arabic_terms.WELL_KNOWN:
                missing.update({normalize(w): (brand["brand"], target) for w in words if normalize(w) not in missing})
                absent.append((brand["brand"], target, arabic[0]))
            continue
        # A brand spelled almost like its ingredient (Asprin) is more often a slip, so it gets the general note
        note = None if SequenceMatcher(None, name, target).ratio() >= 0.85 else (LEAFLET_NOTE if name.split(" ")[0] in arabic_terms.LEAFLET_BRANDS else LOCAL_NOTE).format(
            where=f"Made by {company}, Palestine" if company and brand["origin"] == "local" else "Sold in Palestine")
        for word in words:
            add(word, target, arabic[0] if ARABIC.search(word) else brand["brand"], note)
    for (brand, ingredient), text in arabic_terms.MISSING.items():
        words = arabic_terms.terms(text)
        if _has_label(generics, ingredient):
            for word in [brand, *words]:
                if word.lower() not in names:
                    add(word, ingredient, words[0] if ARABIC.search(word) else brand)
        else:
            missing.update({normalize(w): (brand, ingredient) for w in [brand, ingredient, *words]})
            absent.append((brand, ingredient, words[0]))
    for row in aliases.values():      # an Arabic brand the catalogue does have is searched by its own name
        own = brands.get(arabic_terms.sound(row["alias"])) if row["kind"] == "regional_brand" and row["language"] == "ar" else None
        if own and not any(n.split(" ")[0] == own and row["target"] in g for n, g in names.items()):
            own = None                                    # كونكور only sounds like Gencare
        if own and len(arabic_terms.sound(own)) >= 3:
            row.update(kind="catalogue_brand", target=own, ingredient=row["target"])
    # Medicines with an Arabic name but no label here: إسيتالوبرام is not a slip in سيتالوبرام
    others = {normalize(re.sub(r"\s*\(.*?\)", "", w)) for _, words in arabic_terms.ingredient_names() for w in words}
    others |= {normalize(w.removeprefix("ال")) for w in arabic_leaflets.NAMES_AR.values()}
    with _lock:
        _cache.update(at=time.monotonic(), aliases=aliases, names=names, brands=brands, missing=missing, absent=absent, others=frozenset(others - set(aliases)))
    return aliases


def clear_cache() -> None:
    with _lock:
        _cache.update(at=0.0, aliases={}, names={}, missing={}, absent=[])


def _bare(word: str) -> list[str]:
    """The word without the article and the particles written onto it."""
    return [word[len(p):] for p in ("وال", "بال", "فال", "كال", "ال", "لل", "و", "ب", "ل", "ف")
            if word.startswith(p) and len(word) - len(p) >= 3]


@lru_cache
def ordinary_words() -> frozenset[str]:
    """Common words that look or sound like a medicine: `السرطان` is not a slip in losartan (data/ordinary_words)."""
    return frozenset(w for file in sorted((REPO_DIR / "data" / "ordinary_words").glob("*.txt")) for w in file.read_text(encoding="utf-8").split())


def ordinary(text: str) -> bool:
    """Whether all of it is ordinary words, so that only an exact name counts, never a similar one."""
    known, words = ordinary_words(), normalize(text).split()
    return bool(words) and all(w in known or any(b in known for b in _bare(w)) for w in words)


def _content(query: str) -> list[str]:
    """The words of a search without fillers such as `بدي دواء ... `."""
    words = [normalize(w) for w in _WORD.findall(query)]
    kept = [w for w in words if w not in _filler()]
    return kept or words


@lru_cache
def _filler() -> frozenset[str]:
    return frozenset(normalize(w) for w in arabic_terms.FILLER)


@lru_cache
def _needs() -> dict[tuple[str, ...], tuple[str, tuple[str, ...]]]:
    return {tuple(normalize(t).split()): (title, targets)
            for title, words, targets in arabic_terms.NEEDS for t in [title, *arabic_terms.terms(words)]}


def _missing() -> dict[str, tuple[str, str]]:
    """Known names with no label here, as the last look at the catalogue left them."""
    return _cache["missing"]


def need_in(query: str) -> tuple[str, tuple[str, ...]] | None:
    """The need a query names (`بدي دواء للصداع` -> الصداع) and the ingredients labelled for it."""
    needs, words = _needs(), _content(query)
    for size in range(min(4, len(words)), 0, -1):
        for start in range(len(words) - size + 1):
            phrase = tuple(words[start:start + size])
            for option in [phrase, *((bare, *phrase[1:]) for bare in _bare(phrase[0]))]:
                if option in needs and (ARABIC.search(option[0]) or size == len(words)):
                    return needs[option]
    for word in words:                                     # a slip in one word: كلسترل
        for option in [word, *_bare(word)]:
            if ARABIC.search(option) and len(option) >= 5 and not ordinary(word):
                for key, value in needs.items():
                    if len(key) == 1 and key[0][0] == option[0] and SequenceMatcher(None, option, key[0]).ratio() >= 0.86:
                        return value
    return None


def missing_in(query: str) -> tuple[str, str] | None:
    """A well-known medicine that has no label here, as (brand, ingredient)."""
    known, words = _missing(), _content(query)
    for size in range(min(3, len(words)), 0, -1):
        for start in range(len(words) - size + 1):
            phrase = " ".join(words[start:start + size])
            for option in [phrase, *_bare(phrase)]:
                if option in known:
                    return known[option]
    return None


@lru_cache
def _listed_only() -> frozenset[str]:
    """Names that only the list of brands sold here has."""
    words = {normalize(w) for b in arabic_terms.LOCAL_BRANDS if b["brand"].lower() not in arabic_terms.WELL_KNOWN
             for w in [b["brand"], *arabic_terms.terms(b["other_spellings"]), *arabic_terms.terms(b["brand_ar"])]}
    return frozenset(words - {normalize(w) for text in arabic_terms.BRANDS.values() for w in arabic_terms.terms(text)})


def _by_sound(aliases: dict[str, dict], word: str) -> dict | None:
    """The one name an Arabic spelling sounds like. Two different medicines that sound alike give none."""
    options = [arabic_terms.sound(w) for w in [word, *_bare(word)]]
    options = [o for o in options if len(o) >= 3]
    if not options:
        return None
    pool = [(arabic_terms.sound(a), row) for a, row in aliases.items() if ARABIC.search(a) and " " not in a]
    pool += [(arabic_terms.sound(k), {"alias": k, "kind": "not_available", "target": v[1], "brand": v[0]})
             for k, v in _missing().items() if " " not in k]
    pool = [(code, row) for code, row in pool if len(code) >= 5 or normalize(row["alias"]) not in _listed_only()]   # Dican is not دكان
    pool += [(code, {"alias": name, "kind": "catalogue_brand", "target": name}) for code, name in _cache["brands"].items()
             if max(arabic_terms.spelled_alike(w, name) for w in [word, *_bare(word)]) >= 0.75]           # Eraxis is not أركوكسيا
    for option in options:
        same = {row["target"]: row for code, row in pool if code == option}
        if len(same) == 1:
            return next(iter(same.values()))
        if same:
            return None
    if len(options[0]) >= 5:
        close = sorted(((arabic_terms.closeness(options[0], code), row["target"], i) for i, (code, row) in enumerate(pool)), reverse=True)
        if close and close[0][0] >= 0.88 and all(t == close[0][1] or s < close[0][0] - 0.05 for s, t, _ in close[:8]):
            return pool[close[0][2]][1]
    return None


def suggest(conn: Connection, q: str, limit: int = 6) -> list[dict]:
    """Names and needs to offer while someone types: what starts that way first, then what sounds so."""
    aliases = _aliases(conn)
    typed = normalize(q)
    arabic = bool(ARABIC.search(typed))
    wanted = " ".join(_content(q)) if arabic else typed
    if len(wanted) < 2:
        return []
    options = [wanted]
    if arabic:
        joined = next((p for p in ("لل", "بال", "وال") if wanted.startswith(p)), None)
        options = ([wanted[len(joined):]] if joined and len(wanted) > len(joined) else [wanted, *_bare(wanted)])
    pool = [(key, row["shown"], row["kind"], row.get("ingredient", row["target"])) for key, row in aliases.items()]
    pool += [(normalize(t), title if arabic else t.capitalize(), "use", title)
             for title, words, _ in arabic_terms.NEEDS for t in [title, *arabic_terms.terms(words)]]
    pool += [(normalize(t), t if arabic else brand, "not_available", ingredient)
             for brand, ingredient, name_ar in _cache["absent"] for t in [brand, name_ar]]
    if not arabic:
        pool += [(name, name.title(), "catalogue_brand", generic) for name, generic in _cache["names"].items()]
    codes = [c for c in map(arabic_terms.sound, options) if len(c) >= 2] if arabic and len(options[0]) >= 3 else []
    common = {target: i for i, target in enumerate(arabic_terms.BRANDS)}   # listed most used first
    ranked = []
    for key, text, kind, target in pool:
        if bool(ARABIC.search(key)) != arabic:
            continue
        rank = min((0 if key == o else 1 if key.startswith(o) else 2 if f" {o}" in f" {key}" else 9) for o in options)
        if rank == 9 and codes and kind != "use" and any(arabic_terms.sound(key).startswith(c) for c in codes):
            rank = 3
        if rank < 9:
            unlike = 1 - max(arabic_terms.closeness(key[:len(o)], o) for o in options) if rank == 3 else 0
            ranked.append((rank, kind == "not_available", round(unlike, 2), common.get(target, 99) if kind != "use" else -1,
                           len(key), text, kind, target))
    out, seen, per = [], set(), {}
    for *_, text, kind, target in sorted(ranked):
        if normalize(text) in seen or per.get(target, 0) >= 2:
            continue
        seen.add(normalize(text))
        per[target] = per.get(target, 0) + 1
        out.append({"text": text, "kind": kind, "ingredient": None if kind == "use" else target})
    return out[:limit]


def _is_other(phrase: str) -> bool:
    """Whether this is the exact name of a medicine whose label we do not have."""
    key = normalize(phrase)
    return any(w in _cache["others"] for w in [key, *_bare(key)])


def _lookup(aliases: dict[str, dict], phrase: str) -> dict | None:
    key = normalize(phrase)
    if key in aliases:
        return aliases[key]
    if any(k in _missing() for k in [key, *_bare(key)]):   # Floxin is a name of its own, not a slip in fluoxetine
        return None
    if ARABIC.search(key):
        for bare in _bare(key):                            # الباراسيتامول، للبنادول، وبروفين
            if bare in aliases:
                return aliases[bare]
        if len(key) >= 5 and not ordinary(key) and not _is_other(key):                                  # small spelling slips
            options = [key[2:]] if key.startswith("ال") else [key]
            best, score, numbers = None, 0.0, re.findall(r"\d+", key)       # vitamin B1 is not B12
            for alias, row in aliases.items():
                if ARABIC.search(alias) and abs(len(alias) - len(key)) <= 2 and re.findall(r"\d+", alias) == numbers:
                    if arabic_terms.sound(alias)[:1] not in {arabic_terms.sound(w)[:1] for w in options}:
                        continue                           # الكسترول is not لوسترال
                    ratio = max(SequenceMatcher(None, w, alias).ratio() for w in options)
                    if ratio > score:
                        best, score = row, ratio
            if score >= 0.86 and not any(SequenceMatcher(None, w, other).ratio() > score for other in _cache["others"] if abs(len(other) - len(key)) <= 2 for w in options):
                return best
    elif len(key) >= 6 and key.isalpha() and not ordinary(key):                  # one slip in a brand name: pandol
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
            if row is None and _is_other(phrase):          # nor is part of its name another medicine
                return None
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
    short = len(_content(text)) <= 2 and not need_in(text)
    for size in range(min(4, len(words)), 0, -1):
        for start in range(len(words) - size + 1):
            span = set(range(start, start + size))
            if span & used:
                continue
            phrase = " ".join(words[start:start + size])
            row = _lookup(aliases, phrase)
            if row is None and _is_other(phrase):
                used |= span
                continue
            if row is None and short and size == 1 and ARABIC.search(phrase) and normalize(phrase) not in _filler() and not ordinary(phrase):
                row = _by_sound(aliases, normalize(phrase))
                row = None if row and row["kind"] == "not_available" else row
            if row:
                found.append({"target": row["target"], "typed": phrase, "alias": row["alias"], "kind": row["kind"],
                              "start": start, "end": start + size})
                used |= span
    return found


def by_need(conn: Connection, text: str, limit: int) -> tuple[str, list[dict]] | None:
    need = need_in(text)
    rows = _for_need(conn, need[1], limit) if need else []
    return (need[0], rows) if rows else None


def is_known(conn: Connection, query: str) -> bool:
    """Whether the whole search is a name we know as it is written."""
    known, typed = _aliases(conn), normalize(query)
    return any(w in known for w in [typed, *_bare(typed)])


def target_of(conn: Connection, query: str) -> str | None:
    """The one ingredient a search was read as, for looking elsewhere with it."""
    found = interpret(conn, query)
    if found:
        return found[1].get("ingredient") or found[1]["target"]
    missing = missing_in(query)
    if missing:
        return missing[1]
    return _cache["names"].get(query.strip().lower())


def _interpreted(query: str, alias: str, kind: str) -> dict:
    group = arabic_terms.GROUPS.get(query) if kind == "not_available" else None
    return {"query": query, "alias": alias, "kind": kind, "note": f"{group[0]}. {KIND_NOTE[kind]}" if group else KIND_NOTE[kind]}


def _for_need(conn: Connection, targets: tuple[str, ...], limit: int) -> list[dict]:
    """A few labels of each ingredient, taken in turn so no single one fills the list."""
    each = [[r for r in catalogue.search(conn, t, 12) if r["match_kind"] != "similar_name"][:max(2, limit // len(targets))]
            for t in targets]
    out = {r["medicine_id"]: r for turn in zip_longest(*each) for r in turn if r}
    return list(out.values())[:limit]


def _same_medicine(rows: list[dict]) -> list[dict]:
    """For a name we know, results whose names only look alike are other medicines: levofloxacin under
    ciprofloxacin. They stay only when there is nothing better."""
    return [r for r in rows if r["match_kind"] != "similar_name"] or rows


def search(conn: Connection, q: str, limit: int) -> tuple[list[dict], dict | None]:
    """The catalogue search as the search page runs it: a known Arabic name, international name or
    regional brand is searched by its English ingredient. Returns (results, interpreted_as)."""
    alias = interpret(conn, q)
    if not alias:
        arabic = bool(ARABIC.search(q))
        need = need_in(q)
        if need and (rows := _for_need(conn, need[1], limit)):
            return rows, _interpreted(need[0] if arabic else q.strip(), q.strip(), "use")
        results = [] if arabic else catalogue.search(conn, q, limit)
        if any(r["match_kind"] != "similar_name" for r in results):
            return results, None
        missing = missing_in(q)
        if missing:
            return [], _interpreted(missing[1], missing[0], "not_available")
        for word in _content(q) if arabic else []:
            row = _by_sound(_aliases(conn), word)
            if row and row["kind"] == "not_available":
                return [], _interpreted(row["target"], row["brand"], row["kind"])
            if row:
                return _same_medicine(catalogue.search(conn, row["target"], limit)), _interpreted(row["target"], word, row["kind"])
        return results, None
    english, row = alias
    results = catalogue.search(conn, english, limit) if english else []
    if not results and english != row["target"]:
        english = row["target"]
        results = catalogue.search(conn, english, limit)
    results = _same_medicine(results)
    interpreted = _interpreted(english, row["typed"], row["kind"])
    if row.get("note") and row["kind"] == "regional_brand":
        interpreted["note"] = row["note"]
    if not ARABIC.search(q):
        exact = [r for r in catalogue.search(conn, q, limit) if r["match_kind"] == "exact_name"]
        known = {r["medicine_id"] for r in results}
        results = ([r for r in exact if r["medicine_id"] not in known] + results)[:limit]
    return results, interpreted
