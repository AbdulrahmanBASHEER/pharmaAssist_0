#!/usr/bin/env python3
"""The products on the Israeli Ministry of Health's prescription price list, with their active ingredients.

    python database/israel/build_products.py

Reads `data/israel/price_list.csv` (names and holders as printed; the prices were not kept) and writes
`data/israel/products.csv`, one row for each name, strength and form. The list has no ingredients. They come from:

1. `data/israel/brand_ingredients.csv`, where `confirmed_by` says which source gave them,
2. the same trade name in the lists of the Palestinian Ministry of Health,
3. the name itself, when the product is named after its ingredient.

`also_here` marks a trade name that the Palestinian lists have with the same ingredients: the app shows those rows, not
these. A brand with no confirmed ingredient keeps an empty `ingredient_key`: the site then says that the ingredient must be
read on the box, and shows no advice. Fill `confirmed_by` after checking one, and run this again."""

import csv
import re
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from app.services import arabic_leaflets                                              # noqa: E402
from app.services.medicine_keys import key_of                                         # noqa: E402

DATA, HERE = ROOT / "data" / "israel", ROOT / "data" / "palestine"
_COUNTED = r"TABLETS?|TABS?|CAPLETS?|CAPSULES?|CAPS?|VIALS?|AMPS?|AMPOULES?|INJ|SYRINGES?|SYR|PENS?|PATCHES|SACHETS?|SUPP|DOSES|SACH|ODT|UNITS|BOTTLES?"
_FORM = r"(?:F\.?C\.?|SR|CR|XR|ER|EC|MR|FCT|FILM\s?COATED|COATED|SUBLINGUAL|ORODISPERSIBLE)\s*"
PACK = re.compile(rf"\b\d+\s*[xX]\s*\d+\s*(?=(?:{_COUNTED})\b)|(?<=TABS)\s+\d+\s*[xX]\s*\d+$|\b\d+\s*[xX]\s*(?=\d*\.?\d*\s*(?:ML|{_COUNTED}))|\b\d+(?=\s*(?:{_FORM})?(?:{_COUNTED})\b)|(?<=TAB)\s*\(.*?\)")
AS_IS = {"factor ix", "anti-d immunoglobulin"}                                            # their second word is too short for key_of
MORE = re.compile(r"\b(PLUS|HCT|COMP|COMBO|CO|DUO|TIM)\b")                               # a second ingredient, usually


def rows(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def plain(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def shown(name: str) -> str:
    """The name without the number of tablets, which would make every pack a product of its own."""
    text = re.sub(r"\s+", " ", PACK.sub("", re.sub(r"\([^)]*\)", " ", name.replace("\u200e", "")))).strip(" ,.-")
    text = re.sub(r"(?<=TAB)S?\s+\d+$", "", text)
    return text if re.search(r"[A-Za-z]{3}", text) else name


def join(parts: str) -> str:
    return "+".join(sorted({p for part in parts.split("+") for p in (part if part in AS_IS else key_of(part) or part).split("+")}))


def main() -> None:
    brands = {r["brand"]: r for r in rows(DATA / "brand_ingredients.csv")}
    order = sorted(brands, key=len, reverse=True)
    here = defaultdict(set)
    for r in rows(HERE / "products.csv"):
        words = [w for w in plain(r["name"]).split() if len(w) >= 3 and w.isalpha()]
        if words and r["ingredient_key"]:
            here[words[0]].add(r["ingredient_key"])
    generic = {plain(r["name_en"]): key_of(r["name_en"]) for r in rows(HERE / "ingredients.csv")}
    generic |= {plain(r["ingredient_key"]): r["ingredient_key"] for r in rows(HERE / "names_ar.csv")}
    generic |= {plain(n): key_of(n) for n in arabic_leaflets.NAMES_AR if key_of(n)}
    generic |= {plain(k): k for keys in here.values() for k in keys if "+" not in k}
    generic |= {plain(p): key_of(p) or p for r in brands.values() if r["confirmed_by"] for p in r["ingredients"].split("+")}
    holders = {r["holder"]: r for r in rows(DATA / "companies.csv")}

    def ingredients(name: str) -> tuple[str | None, str | None]:
        text = re.sub(r"(?<=[a-z]{4})(?=\d)", " ", plain(re.sub(r"\([^)]*\)", " ", name)))
        for brand in order:
            if text == brand or text.startswith(brand + " "):
                return (join(brands[brand]["ingredients"]), "checked") if brands[brand]["confirmed_by"] else (None, None)
        words, i, found = text.split(), 0, []
        while i < len(words):                              # ABACAVIR LAMIVUDINE TARO
            size = next((n for n in range(min(4, len(words) - i), 0, -1) if " ".join(words[i:i + n]) in generic), 0)
            if not size:
                break
            found.append(generic[" ".join(words[i:i + size])])
            i += size
        if found and not MORE.search(name):
            return join("+".join(found)), "name"
        first = next((w for w in words if len(w) >= 3 and w.isalpha()), "")
        keys = here.get(first, set())
        if len(keys) == 1 and (key := next(iter(keys))) and ("+" in key or not MORE.search(name)):
            return key, "brand"
        return None, None

    out, seen = [], set()
    for r in rows(DATA / "price_list.csv"):
        name, (key, by), who = shown(r["name"]), ingredients(r["name"]), holders[r["holder"]]
        if (mark := (plain(name), who["company"])) in seen:
            continue
        seen.add(mark)
        first = next((w for w in plain(name).split() if len(w) >= 3 and w.isalpha()), "")
        out.append({"product": f"IL{r['code']}", "name": name, "also_here": "yes" if key and key in here.get(first, ()) else "", "ingredient_key": key, "linked_by": by, "company": who["company"], "company_ar": who["company_ar"]})
    out.sort(key=lambda r: (plain(r["name"]), r["product"]))
    with (DATA / "products.csv").open("w", encoding="utf-8", newline="") as handle:
        sheet = csv.DictWriter(handle, list(out[0]), lineterminator="\n")
        sheet.writeheader()
        sheet.writerows(out)
    left = sorted({plain(r["name"]).split()[0] for r in out if not r["ingredient_key"]})
    print(f"{len(out)} products, {sum(bool(r['ingredient_key']) for r in out)} with confirmed ingredients, {sum(not r['also_here'] for r in out)} not on the Palestinian lists; {len(left)} names without: {', '.join(left)}")


if __name__ == "__main__":
    main()
