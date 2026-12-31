#!/usr/bin/env python3
"""Safety facts for medicines sold here, or on the Israeli price list, that neither the national formulary nor a
Palestinian leaflet covers.

    python database/palestine/extract_us_labels.py

They come from the US labels in `data/openfda` with the same active ingredients, and only from there: a brand here can have
other strengths and advice, so the app says "from the US label of the same ingredient". As for the formulary, each
sentence is only compared with the vocabulary in `terms.csv`; doses are not read. Where an ingredient has several labels,
a fact is kept when at least half of them have it. What was wrong when the results were read by hand is in
`us_corrections.csv`; `drop` there means the US label is for another form or use, so nothing is taken from it. Run it from an environment with the backend's packages."""

import csv
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "data" / "palestine"
sys.path.insert(0, str(ROOT / "backend"))
from app.services.label_facts import VOCABULARY, read                                    # noqa: E402
from app.services.medicine_keys import key_for_label                                    # noqa: E402


def main() -> None:
    table = lambda path: list(csv.DictReader(path.open(encoding="utf-8", newline=""))) if path.exists() else []          # noqa: E731
    terms = [(r["kind"], r["term"], re.compile(r["pattern"], re.I)) for r in table(OUT / "terms.csv") if r["pattern"] and r["term"] != "tests"]
    order = {(k, t): i for i, (k, t, _) in enumerate(terms)}
    covered = {r["ingredient_key"] for r in table(OUT / "leaflets.csv")} | {r["ingredient"] for r in table(OUT / "ingredients.csv")}
    from app.services.medicine_keys import key_of
    covered |= {key_of(r["name_en"]) for r in table(OUT / "ingredients.csv")}
    sold = Counter(r["ingredient_key"] for f in (OUT / "products.csv", ROOT / "data" / "israel" / "products.csv") for r in table(f) if r["ingredient_key"])
    corrections = defaultdict(set)
    for r in table(HERE / "us_corrections.csv"):
        corrections[r["ingredient_key"], r["change"]].add((r["kind"], r["term"]))
    labels = {}
    for file in sorted((ROOT / "data" / "openfda").glob("*/labels.json")):
        for x in json.loads(file.read_text(encoding="utf-8"))["labels"]:
            labels[x["set_id"]] = x
    by_key = defaultdict(list)
    for x in labels.values():
        a = x["annotations"]
        key = key_for_label({"ingredients": a.get("substance_name"), "generic_name": (a.get("generic_name") or [None])[0]})
        if key in sold and key not in covered and not corrections[key, "drop"]:
            by_key[key].append(x)
    rows, sources = [], []
    for key, group in sorted(by_key.items()):
        counts = Counter(f for x in group for f in read(x, terms, key))
        kept = {f for f, n in counts.items() if n * 2 >= len(group)} - corrections[key, "remove"] | corrections[key, "add"]
        avoided = {t for k, t in kept if k == "avoid"}
        kept = [(k, t) for k, t in kept if not (k == "caution" and t in avoided)]
        if not any(k != "use" for k, _ in kept):
            continue
        best = max(group, key=lambda x: (sum(len(t) for s in x["sections"].values() for t in s), x["set_id"]))
        sources.append((key, best["set_id"], len(group)))
        rows += [(key, k, t) for k, t in sorted(kept, key=lambda f: (list(VOCABULARY).index(f[0]), -counts[f], order.get((VOCABULARY[f[0]], f[1]), 0)))]
    for file, header, content in (("us_labels.csv", ("ingredient_key", "set_id", "labels"), sources), ("us_facts.csv", ("ingredient_key", "kind", "term"), rows)):
        with (OUT / file).open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(header)
            writer.writerows(content)
        print(file, len(content))
    print("products covered", sum(sold[k] for k, *_ in sources))


if __name__ == "__main__":
    main()
