#!/usr/bin/env python3
"""Second pass over `products.csv`: ingredients that were misread, and one row for a product the ministry has both in
its register and on its list.

    python database/palestine/join_products.py

The ministry's texts hold spelling mistakes and extra words ("Ibuprufen", "Iopromide 623mg equiv. to 300mg iodine").
`key_corrections.csv` (a misread ingredient and the right ones) and `product_ingredients.csv` (products whose text gave
no ingredient at all) were written by hand from those texts. Run it from an environment with the backend's packages.

`merge_products.py` joined rows whose whole names agree. Here a register row and a list row become one when the brand
(the first word), the active ingredients, the form and the strengths agree and no other row fits as well. The row keeps
the list's id and pack and the register's number, maker, country, uses and end of registration. Safe to run again."""

import csv
import re
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
FILE = HERE.parents[1] / "data" / "palestine" / "products.csv"
sys.path.insert(0, str(HERE.parents[1] / "backend"))
from app.services.medicine_keys import key_of                                          # noqa: E402

UNITS = re.compile(r"(\d+(?:[.,]\d+)?)\s*(mcg|µg|ug|mg|gm?|%|iu|i\.u|miu|units?|m\.?eq|mmol)?(?![a-z])", re.I)
PACKS = re.compile(r"\b\d+\s*(x|\*)\s*\d+|\(\s*\d+\s*\)|\b\d+\s*['’]?s\b|\b\d+\s*(f\.?c\.?)?\s*-?(tabs?|tablets?|caps?|capsules?|caplets?|vials?|amps?|sachets?|supp\w*|ml|doses?|pcs|pieces|lozenges|pfs|pens?|softgels?)\b|/\s*\d*\s*ml\b|-\s*\d+\s*(tab|cap|vial|amp)\w*", re.I)
VARIANTS = re.compile(r"\b(hc|plus|forte|extra|comp\w*|duo|co|sr|xr|cr|er|xl|la|retard|baby|infants?|child\w*|junior|jr|paediatric|pediatric|adults?|cold|flu|night|day|sinus|allergy|new|orange|grape|cherry|"
                      r"strawberry|lemon|mint|banana|raspberry|menthol|honey|dispersible|chewable|chew|odt|nasal|vaginal|scalp|b|c|d|n|g|teva|inovamed|dexcel|taro|sandoz|clinic|kalceks|seacross)\b", re.I)
GROUPS = {"tablet": "solid", "capsule": "solid", "lozenge": "solid", "solution": "liquid", "syrup": "liquid", "powder": "liquid", "skin": "skin", "cream": "skin"}


def strengths(row: dict) -> frozenset[str]:
    text = row["name"].lower()
    if row["listed"]:                                     # only the list writes the pack into the name
        text = PACKS.sub(" ", text)
    out = set()
    for number, unit in UNITS.findall(text):
        value = float(number.replace(",", "."))
        if unit in ("g", "gm"):
            value *= 1000
        if unit in ("mcg", "µg", "ug") and value >= 100:
            value /= 1000
        if value:
            out.add(f"{value:g}")
    return frozenset(out)


def words(row: dict) -> set[str]:
    return set(re.findall(r"[a-z]{3,}|\d+", row["name"].lower().replace("syring ", "syringe ").replace("pfs", "syringe").replace("pfp", "pen").replace("fct", "tablet")))


def alike(a: dict, b: dict) -> float:
    one, two = words(a), words(b)
    return len(one & two) / len(one | two) + (0.5 if a["form"] == b["form"] else 0)


def variants(name: str) -> frozenset[str]:
    same = {"chew": "chewable", "infants": "infant", "children": "child", "childrens": "child", "pediatric": "paediatric", "adults": "adult"}
    return frozenset(same.get(w.lower(), w.lower()) for w in VARIANTS.findall(re.sub(r"[()/+-]", " ", name)) if w.lower() not in ("co", "new"))


def key(ingredient: str) -> str:
    found = key_of(ingredient)
    return ingredient if found in (None, "factor") else found                          # a salt alone, or "factor ix"


def read(file: str) -> list[dict]:
    return list(csv.DictReader((HERE / file).open(encoding="utf-8", newline="")))


def correct(rows: list[dict]) -> int:
    """Put the right ingredients on products whose ministry text was misread."""
    right = {r["wrong"]: [key(n) for n in r["right"].split(";") if n] for r in read("key_corrections.csv")}
    named = [(r["name"].lower(), "+".join(sorted(key(n) for n in r["ingredients"].split(";")))) for r in read("product_ingredients.csv")]
    changed = 0
    for r in rows:
        before, name = r["ingredient_key"], r["name"].replace("\u200e", "").lower()
        if not before or before == "neomycin gramacidin+nystatin":
            r["ingredient_key"] = next((k for start, k in named if name.startswith(start)), before)
            r["linked_by"] = r["linked_by"] or ("list" if r["listed"] else "register")
            if not r["ingredient_key"]:
                r["linked_by"] = ""
        r["ingredient_key"] = "+".join(sorted({p for part in r["ingredient_key"].split("+") for p in right.get(part, [part]) if p}))
        changed += r["ingredient_key"] != before
    return changed


def join(rows: list[dict], pairs: list[tuple[str, str]]) -> list[dict]:
    first = lambda r: next(iter(re.findall(r"[a-z]{3,}", r["name"].lower())), "")                    # noqa: E731
    group = lambda r: GROUPS.get(r["form"], r["form"])                                                # noqa: E731
    left, right = defaultdict(list), defaultdict(list)
    for r in rows:
        key = (first(r), r["ingredient_key"], group(r))
        if key[0] and key[1]:
            (left if r["registered"] and not r["listed"] else right if r["listed"] and not r["registered"] else defaultdict(list))[key].append(r)
    gone = set()
    for key, listed in right.items():
        registered = left.get(key, [])
        single = len(registered) == len(listed) == 1
        for b in listed:                                  # the list has a row for each pack size, so one register row can fit several
            fits = [a for a in registered if a["origin"] == b["origin"] and variants(a["name"]) == variants(b["name"])
                    and (strengths(a) == strengths(b) or single and not (strengths(a) and strengths(b)))]
            if len(fits) > 1 and not strengths(b) or not fits:
                continue
            a = max(fits, key=lambda r: alike(r, b))
            for column in ("company", "company_ar", "country", "registered", "uses", "registered_until", "scientific_name"):
                b[column] = b[column] or a[column]
            if a["company"] and b["origin"] == "imported":
                b["company"], b["company_ar"], b["country"] = a["company"], a["company_ar"], a["country"]
            gone.add(id(a))
            pairs.append((a["product"], b["product"]))
    return [r for r in rows if id(r) not in gone]


def main() -> None:
    pairs: list[tuple[str, str]] = []
    with FILE.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    header = list(rows[0])
    print("ingredients corrected", correct(rows))
    before, kept = len(rows), join(rows, pairs)
    while (again := join(kept, pairs)) != kept:           # what is left may now fit only one row
        kept = again
    with FILE.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, header, lineterminator="\n")
        writer.writeheader()
        writer.writerows(kept)
    if len(sys.argv) > 1:                                 # old id, new id
        Path(sys.argv[1]).write_text("".join(f"{old},{new}\n" for old, new in pairs), encoding="utf-8")
    print("joined", before - len(kept), "rows", before, "->", len(kept))


if __name__ == "__main__":
    main()
