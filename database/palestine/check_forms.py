"""Put right the forms that a product's own name contradicts, in `data/palestine/products.csv`.

The ministry's lists give a few products the wrong form: FLUTISONE NASAL SPRAY is under syrups, CLARISTINE SYRUP under
tablets. Where the name says the form in words, the name decides. Run it after `join_products.py`; it prints each change
and changes nothing the second time."""
import csv
import re
from pathlib import Path

FILE = Path(__file__).parents[2] / "data" / "palestine" / "products.csv"
# In this order: the first that the name says is its form. The set holds other forms that go with the same words.
SAID = (
    ("nose", r"\bna[sz]al\b", set()),
    ("eye", r"\beye\b|\bophth", {"ear", "nose"}),                                        # eye and ear drops
    ("ear", r"\bear\b", {"eye", "nose"}),
    ("vaginal", r"\bvaginal\b", set()),
    ("rectal", r"\brectal\b|\bsupp(ositor\w*)?\b", {"vaginal"}),
    ("injection", r"\bamp(oule)?s?\b|\bvials?\b|\bsyr(inge)? prefil|\bprefil", {"powder", "eye", "inhaler", "solution"}),
    ("syrup", r"\bsyrup\b", set()),
    ("skin", r"\btopical\b", {"cream", "powder"}),
    ("tablet", r"\btab(let)?s?\b|\bcaplets?\b", {"effervescent", "lozenge", "vaginal", "syrup"}),
    ("capsule", r"\bcap(sule)?s?\b", {"inhaler", "vaginal", "tablet"}),
)
BY_HAND = {"CUROSURF": "", "INFASURF": "", "PARAMOL EXTRA TAB": "tablet", "TEMPYRINE EAR": "ear", "DICLOFEN AMP": "injection", "AQUA-BIDIST": "injection",
           "TARIOL TOPICAL GEL": "cream"}                                                # Curosurf goes into the lungs: none of our forms


def right(name: str, form: str) -> str:
    for start, said in BY_HAND.items():
        if name.upper().startswith(start):
            return said
    for said, pattern, also in SAID:
        if re.search(pattern, name, re.I):
            return form if form == said or form in also else said
    return form


if __name__ == "__main__":
    with FILE.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    for row in rows:
        form = right(row["name"], row["form"])
        if form != row["form"]:
            print(f'{row["product"]:7} {row["form"] or "-":10} -> {form or "-":10} {row["name"]}')
            row["form"] = form
    with FILE.open("w", encoding="utf-8", newline="") as handle:
        out = csv.DictWriter(handle, rows[0], lineterminator="\n")
        out.writeheader()
        out.writerows(rows)
