"""Facts read from the text of a medicine label by comparing each sentence with the vocabulary in
`data/palestine/terms.csv`. `database/palestine` uses it on the bundled labels, and `research` on a label it has just
looked up. Doses are not read."""

import csv
import re
from functools import lru_cache

from ..config import REPO_DIR

NOT_A_USE = re.compile(r"\b(not (be )?(indicated|recommended|effective|useful|used|appropriate|for)|should not|must not|no longer|ineffective|not have|contra-?indicated|"
                       r"avoid|not active|limited value|does not|do not|never)\b", re.I)
EXCEPT = re.compile(r"\b(without|if allerg\w*|in patients (allergic|with allergy) to|other than|except)\b[^,;.]*", re.I)
NOT_AN_EFFECT = re.compile(r"\b(no (evidence|known|reports?|significant|effect)|not (been )?(cause|reported|observed|associated)|does not|do not|without|"
                           r"less (likely|frequent)|rather than)\b", re.I)
PATIENTS = re.compile(r"\bpatients with [a-z0-9 ,]+|\bfor (the )?(treatment|management|prophylaxis) of [^,;:.)]*|\(for [^)]*\)", re.I)   # who took it, not what it did
OVERDOSE = re.compile(r"over[- ]?dos|intoxicat|toxic (dose|level)|excessive dos", re.I)
NOT_AN_INTERACTION = re.compile(r"\b(no (known|significant|clinically|effect)|does not|no interaction|not (appreciably|significantly))\b", re.I)
ALLOWED = re.compile(r"\b(not contra-?indicated|can be (safely )?(used|given)|may be used|safe in|no (dose|dosage) (adjust|reduc)|not a contra)|\bstaff\b|personnel|rule out|in animals", re.I)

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
        stop = NOT_A_USE.search(sentence)
        match("use", EXCEPT.sub("", sentence[: stop.start()] if stop else sentence))
    for sentence in split(text_of(label, "contraindications", "do_not_use")):
        if not NOT_A_CONDITION.search(sentence) and not ALLOWED.search(sentence):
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
        if not NOT_AN_EFFECT.search(sentence) and not OVERDOSE.search(sentence):
            match("side_effect", PATIENTS.sub("", sentence))
    for sentence in split(text_of(label, "drug_interactions", "ask_doctor_or_pharmacist")):
        if not NOT_AN_INTERACTION.search(sentence) and not re.search(r"\bno (dose|dosage) adjust|not expected|did not", sentence, re.I):
            match("interaction", sentence)
    return found


@lru_cache
def vocabulary() -> tuple[list[tuple[str, str, re.Pattern]], dict[tuple[str, str], tuple[str, str]]]:
    """The terms with their patterns, and their English and Arabic names."""
    with (REPO_DIR / "data" / "palestine" / "terms.csv").open(encoding="utf-8", newline="") as handle:
        rows = [r for r in csv.DictReader(handle) if r["pattern"] and r["term"] != "tests"]
    return ([(r["kind"], r["term"], re.compile(r["pattern"], re.I)) for r in rows],
            {(r["kind"], r["term"]): (r["name_en"], r["name_ar"]) for r in rows})


def facts(sections: dict[str, list[str]], name: str) -> dict[str, list[tuple[str, str]]]:
    """The uses, warnings, side effects and interactions of one label, as (English, Arabic) names."""
    terms, names = vocabulary()
    order = {(k, t): i for i, (k, t, _) in enumerate(terms)}
    found = sorted(read({"sections": sections}, terms, name), key=lambda f: order[VOCABULARY[f[0]], f[1]])
    avoided = {term for kind, term in found if kind == "avoid"}
    out: dict[str, list[tuple[str, str]]] = {kind: [] for kind in VOCABULARY}
    for kind, term in found:
        if kind != "caution" or term not in avoided:
            out[kind].append(names[VOCABULARY[kind], term])
    return out
