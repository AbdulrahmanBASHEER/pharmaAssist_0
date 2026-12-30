#!/usr/bin/env python3
"""Safety facts for medicines sold here that neither the national formulary nor a Palestinian leaflet covers.

    python database/palestine/extract_us_labels.py

They come from the US labels in `data/openfda` with the same active ingredients, and only from there: a brand here can have
other strengths and advice, so the app says "from the US label of the same ingredient". As for the formulary, each
sentence is only compared with the vocabulary in `terms.csv`; doses are not read. Where an ingredient has several labels,
a fact is kept when at least half of them have it. What was wrong when the results were read by hand is in
`us_corrections.csv`. Run it from an environment with the backend's packages."""

import csv
import importlib.util
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
OUT = ROOT / "data" / "palestine"
sys.path.insert(0, str(ROOT / "backend"))
from app.services.medicine_keys import key_for_label                                    # noqa: E402

spec = importlib.util.spec_from_file_location("formulary", HERE / "extract_formulary.py")
formulary = importlib.util.module_from_spec(spec)
spec.loader.exec_module(formulary)

VOCABULARY = {"use": "use", "avoid": "state", "caution": "state", "side_effect": "side", "interaction": "interacts"}
COMMON = re.compile(r"most (common|frequent)|commonly (reported|observed)|common adverse|frequent(ly)? (reported|adverse|occurring)|incidence (of )?(≥|>|at least|greater)", re.I)
TRIAL = re.compile(r"\b(study|studies|trial|randomi[sz]ed|placebo|clinical experience|table \d|figure)\b", re.I)
NOT_A_CONDITION = re.compile(r"\b(has not been|have not been|no (evidence|contraindications?|known)|none\b|not (been )?(established|evaluated|studied)|in (animals?|rats?|mice|rabbits?)|animal)\b", re.I)
WARNING_TITLE = re.compile(r"(?<![\d.])5\.\d{1,2}\s+([A-Z][^.\d]{4,110}?)(?=\s(?:[A-Z][a-z]+ (?:has|have|can|may|is|are|was|were|should|causes?|increases?)\b|In |The |There |Cases |Serious |Severe |Fatal |Patients |If |Advise |Monitor |Because |Based |Use ))")


# the paragraph every US label of a blood pressure medicine has about strokes, lipids and other medicines in general
ABOUT_PRESSURE = re.compile(r"fatal and non-?fatal|cardiovascular (risk|events|morbidity)|lipid control|risk (reduction|increase)|antihypertensive (drugs|agents|effects|therapy)|elevated (systolic|blood)|pharmacologic class|treatment goals?|absolute risk|many patients", re.I)


def text_of(label: dict, *names: str) -> list[str]:
    return [t for n in names for t in label["sections"].get(n, [])]


def split(texts: list[str]) -> list[str]:
    out = []
    for text in texts:
        text = re.sub(r"\s+", " ", text)
        text = re.sub(r"\[\s*see [^\]]*\]|\(\s*see [^)]*\)|\(\s*\d+(\.\d+)?(\s*,\s*\d+(\.\d+)?)*\s*\)", "", text, flags=re.I)
        out += [s for s in re.split(r"(?<=[a-z)\]])[.;:]\s+|\s[•●▪]\s?", text) if s.strip()]
    return out


def read(label: dict, terms: list, name: str) -> set[tuple[str, str]]:
    found = set()
    otc = "do_not_use" in label["sections"] or "purpose" in label["sections"]

    def match(kind: str, sentence: str) -> None:
        for group, term, pattern in terms:
            if group == VOCABULARY[kind] and pattern.search(sentence) and not (kind == "interaction" and pattern.search(name)):
                found.add((kind, term))

    for sentence in split(text_of(label, "indications_and_usage", *(("purpose",) if otc else ()))):
        if TRIAL.search(sentence) or ABOUT_PRESSURE.search(sentence) or re.search(r"limitations? of use|usage guideline|drug of choice", sentence, re.I):
            continue
        stop = formulary.NOT_A_USE.search(sentence)
        match("use", formulary.EXCEPT.sub("", sentence[: stop.start()] if stop else sentence))
    for sentence in split(text_of(label, "contraindications", "do_not_use")):
        if not NOT_A_CONDITION.search(sentence) and not formulary.ALLOWED.search(sentence):
            match("avoid", sentence)
    for sentence in split(text_of(label, "ask_doctor", "pregnancy_or_breast_feeding")):
        match("caution", sentence)
    if not otc:
        for text in text_of(label, "warnings_and_cautions"):
            for title in WARNING_TITLE.findall(re.sub(r"\s+", " ", text)):
                match("caution", title)
        for sentence in split(text_of(label, "boxed_warning")):
            if re.search(r"\b(pregnan|fetal|embryo|breast|driv|alcohol)", sentence, re.I) and not NOT_A_CONDITION.search(sentence):
                match("caution", sentence)
    effects = split(text_of(label, "adverse_reactions"))
    common = [s for i, s in enumerate(effects) if COMMON.search(s) or i and COMMON.search(effects[i - 1]) and not TRIAL.search(s)]
    for sentence in common:
        if not formulary.NOT_AN_EFFECT.search(sentence) and not formulary.OVERDOSE.search(sentence):
            match("side_effect", formulary.PATIENTS.sub("", sentence))
    for sentence in split(text_of(label, "drug_interactions", "ask_doctor_or_pharmacist")):
        if not formulary.NOT_AN_INTERACTION.search(sentence) and not re.search(r"\bno (dose|dosage) adjust|not expected|did not", sentence, re.I):
            match("interaction", sentence)
    return found


def main() -> None:
    table = lambda path: list(csv.DictReader(path.open(encoding="utf-8", newline=""))) if path.exists() else []          # noqa: E731
    terms = [(r["kind"], r["term"], re.compile(r["pattern"], re.I)) for r in table(OUT / "terms.csv") if r["pattern"] and r["term"] != "tests"]
    order = {(k, t): i for i, (k, t, _) in enumerate(terms)}
    covered = {r["ingredient_key"] for r in table(OUT / "leaflets.csv")} | {r["ingredient"] for r in table(OUT / "ingredients.csv")}
    from app.services.medicine_keys import key_of
    covered |= {key_of(r["name_en"]) for r in table(OUT / "ingredients.csv")}
    sold = Counter(r["ingredient_key"] for r in table(OUT / "products.csv") if r["ingredient_key"])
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
        if key in sold and key not in covered:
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
