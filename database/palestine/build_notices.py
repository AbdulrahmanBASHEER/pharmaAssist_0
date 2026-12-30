#!/usr/bin/env python3
"""What the Ministry of Health's pharmacy department published about single medicines, as tables in `data/palestine`.

    python database/palestine/build_notices.py

`notices_checked.txt` lists the recalls, safety letters, falsified-medicine alerts and warnings about products sold as
slimming aids and the like that were read on pharmacy.moh.ps on 30 December 2026. The letters are scans on the ministry's
site; only the medicine, the batch numbers, the date and the letter's address are kept, in our own words. Letters about
veterinary products, cosmetics, sanitisers and office matters are left out, and so are recalls before 2017.
`controlled_checked.csv` is the ministry's list of narcotic and controlled medicines. This script joins both to the
products by trade name and by active ingredient. Run it from an environment with the backend's packages."""

import csv
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parents[1] / "data" / "palestine"
sys.path.insert(0, str(HERE.parents[1] / "backend"))
from app.services.medicine_keys import key_of                                          # noqa: E402

PAGE = "https://pharmacy.moh.ps/index/ArticleView/ArticleId/{}/Language/ar"
# names that start with a common word or an ingredient: the whole name that has to match
WHOLE = {"1054": "folic acid adipharm", "968": "vitamin b12 sterop", "957": "vitamin c 1000 super", "1111": "calcium 600 supherb", "790": "ketamine hameln",
         "1058": "dexamethasone kern", "711": "valsartan dexcel", "733": "", "1086": "", "860": ""}


def words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9\u0621-\u064a]+", text.lower())


def main() -> None:
    products = list(csv.DictReader((OUT / "products.csv").open(encoding="utf-8", newline="")))
    company_ar = {r["company"]: r["company_ar"] for r in products if r["company_ar"]}
    rows = []
    for line in (HERE / "notices_checked.txt").read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        number, date, kind, subject, ingredients, batches, company, expires = (line.split("|") + [""] * 8)[:8]
        english, _, arabic = subject.partition("~")
        keys = [k for k in (key_of(i.strip()) for i in ingredients.split(";") if i.strip()) if k]
        brands = []
        if kind != "safety":
            for name in english.split(";") if number not in WHOLE else []:
                first = words(name)[0]
                same = [r for r in products if words(r["name"])[:1] == [first]]
                brands.append(first if same else " ".join(words(name)))
                if not ingredients:
                    keys += [r["ingredient_key"] for r in same if r["ingredient_key"] and r["ingredient_key"] not in keys]
            brands += [WHOLE[number]] if WHOLE.get(number) else []
        every = batches.strip() == "*"
        rows.append((number, date, kind, english.replace("; ", ", "), arabic or english.replace("; ", "، "), "; ".join(dict.fromkeys(brands)), "; ".join(dict.fromkeys(keys)),
                     "" if every else "; ".join(b.strip() for b in batches.split(",") if b.strip()), "yes" if every else "", company, company_ar.get(company, ""), expires,
                     PAGE.format(number.split(".")[0])))
    assert len({r[0] for r in rows}) == len(rows)
    controlled = []
    for r in csv.DictReader((HERE / "controlled_checked.csv").open(encoding="utf-8", newline="")):
        key = key_of(r["ingredient"])
        assert key, r
        controlled.append((key, r["name_ar"], r["level"], r["brands"]))
    for file, header, content in (
            ("notices.csv", ("notice", "published", "kind", "subject_en", "subject_ar", "brands", "ingredient_keys", "batches", "every_batch", "company", "company_ar", "expires", "url"), rows),
            ("controlled.csv", ("ingredient_key", "name_ar", "level", "brands"), controlled)):
        with (OUT / file).open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(header)
            writer.writerows(content)
        print(file, len(content))
    print("recalls of a product on the ministry's lists:", sum(1 for r in rows if r[2] == "recall" and any(words(p["name"])[:1] == [b.split()[0]] for b in r[5].split("; ") if b for p in products)))


if __name__ == "__main__":
    main()
