"""What the Palestinian Ministry of Health publishes about medicines sold here: the official price list
and the essential medicines list, copied into `app/data` (docs/medicines-in-palestine.md). Products are
found by trade name, by an Arabic spelling that sounds the same, or by their active ingredients."""

import csv
import re
from functools import lru_cache
from pathlib import Path

from . import arabic_terms

DATA = Path(__file__).parents[1] / "data"
SOURCE = {
    "title": "Palestinian Ministry of Health, General Administration of Pharmacy: medicine price list",
    "url": "https://pharmacy.moh.ps/index/PriceList/Language/ar",
    "read_on": "2026-12-29",
}
# The makers on the list, as they call themselves
COMPANY_AR = {
    "BPC": "شركة بيرزيت للأدوية", "Jepharm Co.": "شركة القدس للمستحضرات الطبية", "Pharmacare Company": "شركة دار الشفاء (فارماكير)",
    "Beit Jala": "شركة بيت جالا للأدوية", "Sama Pharmaceutical. Co.": "شركة سما للأدوية",
}
ARABIC = re.compile(r"[؀-ۿ]")

# A spelling in the ministry's lists or on US labels -> one name for the ingredient
_SAME = {
    "paracetamol": "acetaminophen", "acetylsalicylic": "aspirin", "acetyl salicylic": "aspirin", "amoxycillin": "amoxicillin",
    "clavulanic": "clavulanate", "cefalexin": "cephalexin", "glibenclamide": "glyburide", "frusemide": "furosemide", "salbutamol": "albuterol",
    "thyroxin": "levothyroxine", "ibuprufen": "ibuprofen", "ezomeprazole": "esomeprazole", "rosuvastatine": "rosuvastatin",
    "metformine": "metformin", "sulphamethoxazole": "sulfamethoxazole", "chlorphenamine": "chlorpheniramine", "guaiphenesin": "guaifenesin",
}
_SALTS = re.compile(r"\b(hydrochloride|hydrochlorid|hcl|sodium|potassium|calcium|magnesium|maleate|besylate|besilate|fumarate|tartrate|succinate|"
                    r"phosphate|sulphate|sulfate|citrate|mesylate|acetate|axetil|cilexetil|medoxomil|bisulfate|bisulphate|hydrogen|trihydrate|"
                    r"dihydrate|monohydrate|hemihydrate|anhydrous|base|acid|hyclate|dihydrochloride|equivalent|eq|to|as|of|in|the|each|contains|"
                    r"tablets?|tabs?|caps?|capsules?|caplets?|syrup|suspension|susp|gel|cream|ointment|injection|inj|amp|vial|film|coated|"
                    r"mg|mcg|gm?|ml|iu|units?|usp|bp|ph|eur|per|x|f|c|es|sr|xr|xl|er|retard|forte|resp|sol|solution|oral)\b")


def ingredients(text: str) -> tuple[frozenset[str], bool]:
    """Known ingredients named in a scientific name, and whether nothing else is named beside them."""
    low = " " + re.sub(r"\s+", " ", text.lower()) + " "
    for spelling in sorted(_SAME, key=len, reverse=True):
        low = re.sub(rf"\b{spelling}\b", _SAME[spelling], low)
    found = frozenset(k for k in _known() if re.search(rf"\b{re.escape(k)}\b", low))
    rest = low
    for name in found:
        rest = rest.replace(name, " ")
    rest = _SALTS.sub(" ", re.sub(r"[\d.,%/()&+*:;\-]", " ", rest))
    return found, not re.search(r"[a-z]{3,}", re.sub(r"\band\b", " ", rest))


@lru_cache
def _known() -> tuple[str, ...]:
    from .arabic_leaflets import LEAFLETS
    return tuple(k for k in LEAFLETS if " topical" not in k)


def _plain(text: str) -> str:
    return re.sub(r"[^a-z0-9ء-ي]+", " ", text.lower()).strip()


@lru_cache
def products() -> tuple[dict, ...]:
    out = []
    with (DATA / "moh_price_list.csv").open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            found, complete = ingredients(row["scientific_name"])
            words = _plain(row["name"]).split()
            first = next((w for w in words if len(w) >= 3 and w.isalpha()), "")
            out.append({"id": int(row["id"]), "name": row["name"], "scientific_name": row["scientific_name"], "price": float(row["price_ils"]),
                        "currency": "ILS", "pack": row["pack"], "company": row["company"], "origin": row["origin"], "updated": row["updated"],
                        "_plain": " ".join(words), "_first": first, "_sound": arabic_terms.sound(first), "_set": found if complete else frozenset(),
                        })
    return tuple(out)


@lru_cache
def _essential() -> frozenset[frozenset[str]]:
    with (DATA / "moh_essential_medicines.csv").open(encoding="utf-8", newline="") as handle:
        sets = (ingredients(row["name"]) for row in csv.DictReader(handle))
        return frozenset(found for found, complete in sets if found and complete)


def is_essential(wanted: frozenset[str]) -> bool:
    return bool(wanted) and wanted in _essential()


def _public(row: dict) -> dict:
    return {k: v for k, v in row.items() if not k.startswith("_")}


def _order(row: dict) -> tuple:
    return row["origin"] != "local", row["_plain"]


def by_ingredients(wanted: frozenset[str]) -> list[dict]:
    """Products with exactly these ingredients, those made here first."""
    return sorted((r for r in products() if r["_set"] == wanted), key=_order) if wanted else []


def by_name(query: str) -> tuple[list[dict], str | None]:
    """Products whose trade name starts like the search, or sounds like an Arabic one."""
    typed = _plain(query)
    if not typed:
        return [], None
    if ARABIC.search(typed):
        word = max(typed.split(), key=len)
        code = arabic_terms.sound(word)
        rows = [r for r in products() if r["_sound"] == code] if len(code) >= 5 else []
        return (sorted(rows, key=_order), "sound") if len({r["_first"] for r in rows}) == 1 else ([], None)
    if len(typed) < 3:
        return [], None
    rows = [r for r in products() if r["_plain"].startswith(typed)] or [
        r for r in products() if len(typed) >= 5 and typed.split()[0] == r["_first"]]
    return sorted(rows, key=lambda r: (r["_first"] != typed.split()[0], *_order(r))), "name" if rows else None


def for_ingredients(name: str, keys: list[str], limit: int) -> dict:
    wanted = frozenset(k.replace(" topical", "") for k in keys)
    rows = by_ingredients(wanted)
    return {"query": name, "matched": "ingredient" if rows else None, "named": 0, "total": len(rows), "products": [_public(r) for r in rows[:limit]],
            "essential": is_essential(wanted), "source": SOURCE}


def find(query: str, target: str | None, limit: int) -> dict:
    """The products for a search: by trade name, then others with the same ingredients. `target` is the
    ingredient the search was read as, when it was."""
    named, how = by_name(query)
    wanted = ingredients(target)[0] if target else frozenset()
    if named and how == "sound" and wanted and named[0]["_set"] != wanted:
        named, how = [], None                           # the known reading wins over one that only sounds alike
    if not named and wanted and ARABIC.search(query):   # تروفين -> TRUFEN before other ibuprofen products
        codes = {arabic_terms.sound(w) for w in _plain(query).split()}
        named = [r for r in by_ingredients(wanted) if len(r["_sound"]) >= 3 and r["_sound"] in codes]
        how = "sound" if named else None
    sets = {r["_set"] for r in named}
    if not wanted and len(sets) == 1:
        wanted = next(iter(sets))
    seen = {r["id"] for r in named}
    others = [r for r in by_ingredients(wanted) if r["id"] not in seen]
    return {
        "query": query, "matched": how or ("ingredient" if others else None), "named": len(named), "total": len(named) + len(others),
        "products": [_public(r) for r in (named + others)[:limit]], "essential": is_essential(wanted), "source": SOURCE,
    }
