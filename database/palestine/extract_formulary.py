#!/usr/bin/env python3
"""Turn the Palestinian National Formulary (2013) into the tables in `data/palestine`.

    python database/palestine/extract_formulary.py formulary.pdf

The book is not kept in this repository. It is on the Ministry of Health site (docs/medicines-in-palestine.md
gives the address), and this script checks that it reads the same file. Nothing is copied from its text:
each sentence is only compared with the vocabulary in `data/palestine/terms.csv`, and what is kept is the
term, the section it stood in and the page, so a pharmacist can open the page and check it. Doses are not
read at all. Needs `pdftotext` (poppler)."""

import csv
import hashlib
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parents[1] / "data" / "palestine"
SHA256 = "3453eebb6fc83f1d297b628cb028491aa4d4f6a0bc9f9a35cc10e360f070b3fd"
PAGE_OFFSET = 10                                         # page 1 of the book is sheet 11 of the file

HEADINGS = [
    ("uses", r"indications?( and usage)?"), ("pregnancy_category", r"pregnancy risk factor.*"),
    ("pregnancy", r"pregnancy( considerations?)?( and lactation)?"), ("breastfeeding", r"lactation|breast ?feeding( considerations?)?"),
    ("dose", r"dosage and administration|dosage|administration|dose.*"), ("avoid", r"contra-?indications?"),
    ("side_effect", r"(side|adverse) effects?.*|adverse reactions?|toxicity"), ("interaction", r"(drug )?interactions?"),
    ("caution", r"precautions?.*|warnings?.*|cautions?"), ("other", r"pharmaceutical information|clinical information"),
    ("forms", r"dosage forms?.*(edl|list).*|dosage forms?"), ("storage", r"storage.*"),
]
# section -> (fact kind, vocabulary)
FACTS = {"uses": ("use", "use"), "avoid": ("avoid", "state"), "caution": ("caution", "state"), "side_effect": ("side_effect", "side"),
         "interaction": ("interaction", "interacts")}
STORAGE = [
    ("light", r"light|\bsun|shad(e|ow)"), ("fridge", r"\b2 ?[º°]? ?c? ?(-|–|to|and) ?8|refrigerat"), ("cool", r"(below|under|<|≤|not exceed\w*) ?(25|30)|keep cool|cool place|high temperature|away from .*heat"),
    ("no-freezing", r"not (be )?(allowed to )?(freeze|frozen)|(avoid|from) freezing|don.t freeze"), ("airtight", r"air-?tight|tight(ly)?\b"), ("dry", r"\bdry\b|moisture|humidity"),
]
NOT_A_USE = re.compile(r"\b(not (be )?(indicated|recommended|effective|useful|used|appropriate|for)|should not|must not|no longer|ineffective|not have|contra-?indicated|"
                       r"avoid|not active|limited value|does not|do not|never)\b", re.I)
EXCEPT = re.compile(r"\b(without|if allerg\w*|in patients (allergic|with allergy) to|other than|except)\b[^,;.]*", re.I)
NOT_AN_EFFECT = re.compile(r"\b(no (evidence|known|reports?|significant|effect)|not (been )?(cause|reported|observed|associated)|does not|do not|without|"
                           r"less (likely|frequent)|rather than)\b", re.I)
PATIENTS = re.compile(r"\bpatients with [a-z0-9 ,]+|\bfor (the )?(treatment|management|prophylaxis) of [^,;:.)]*|\(for [^)]*\)", re.I)   # who took it, not what it did
OVERDOSE = re.compile(r"over[- ]?dos|intoxicat|toxic (dose|level)|excessive dos", re.I)
NOT_AN_INTERACTION = re.compile(r"\b(no (known|significant|clinically|effect)|does not|no interaction|not (appreciably|significantly))\b", re.I)
ALLOWED = re.compile(r"\b(not contra-?indicated|can be (safely )?(used|given)|may be used|safe in|no (dose|dosage) (adjust|reduc)|not a contra)|\bstaff\b|personnel|rule out|in animals", re.I)
REACTION = re.compile(r"reactions?\b.*\b(may|can|have)\b.*\b(occur|been reported)", re.I)


def read(path: Path) -> list[tuple[int | None, str]]:
    """The lines of the book with their page numbers."""
    if hashlib.sha256(path.read_bytes()).hexdigest() != SHA256:
        sys.exit("This is not the file the tables were made from. Check the results by hand before using them.")
    text = subprocess.run(["pdftotext", "-layout", str(path), "-"], capture_output=True, text=True, check=True).stdout
    lines = []
    for sheet, content in enumerate(text.split("\f"), 1):
        rows = content.split("\n")
        numbers = [re.match(r"^\s*Page\s+(\d+)\s*$", row) for row in rows]
        page = next((int(m[1]) for m in numbers if m), sheet - PAGE_OFFSET)
        lines += [(page, row.rstrip()) for row, m in zip(rows, numbers) if not m]
    return lines


def heading(line: str) -> str | None:
    text = re.sub(r"^[•·▪]\s*", "", line.strip()).strip(" :")
    return next((name for name, pattern in HEADINGS if re.fullmatch(pattern, text, re.I)), None) if len(text) <= 60 else None


def monographs(lines: list[tuple[int | None, str]]) -> list[dict]:
    """Each medicine starts with its name in capitals above "General information"."""
    starts = []
    for i, (_, line) in enumerate(lines):
        if not re.match(r"^\s*General information\s*:?\s*$", line, re.I):
            continue
        name, j = [], i - 1
        while j >= 0 and not lines[j][1].strip():
            j -= 1
        while j >= 0 and lines[j][1].strip() and len(name) < 4:
            text = lines[j][1].strip()
            if sum(c.isupper() for c in text) > sum(c.islower() for c in text) or (not name and len(text) < 60):
                name.insert(0, text)
                j -= 1
            else:
                break
        starts.append((j + 1, i, " ".join(name)))
    found = []
    for n, (_, at, name) in enumerate(starts):
        end = starts[n + 1][0] if n + 1 < len(starts) else len(lines)
        current, sections = "general", {}
        for _, line in lines[at + 1:end]:
            section = heading(line)
            if section:
                current = section
                if section != "pregnancy_category":
                    continue
            if line.strip():
                sections.setdefault(current, []).append(line)
        found.append({"heading": name, "page": lines[at][0], "sections": {k: "\n".join(v) for k, v in sections.items()}})
    return found


def sentences(text: str) -> list[str]:
    bullets = []
    for line in text.split("\n"):
        line = line.strip()
        if re.match(r"^[-•·▪*\uf0b7]\s*", line) or not bullets:
            bullets.append(re.sub(r"^[-•·▪*\uf0b7]\s*", "", line))
        elif re.search(r"[a-z]-$", bullets[-1]) and re.match("[a-z]", line):
            bullets[-1] = bullets[-1][:-1] + line
        else:
            bullets[-1] += " " + line
    return [s for b in bullets for s in re.split(r"(?<=[a-z)])[.;]\s+(?=[A-Z])", re.sub(r"\s+", " ", b)) if s.strip()]


def facts(entry: dict, name: str, terms: list[tuple[str, str, re.Pattern]]) -> list[tuple[str, str]]:
    found = []
    for section, (kind, vocabulary) in FACTS.items():
        overdose = False
        text = entry["sections"].get(section, "")
        if section == "uses" and not text and re.search(r"fungal|antiretroviral", entry["sections"].get("general", "")):
            text = entry["sections"]["general"]           # two monographs give the use only in the introduction
        for sentence in sentences(text):
            if kind == "use":
                stop = NOT_A_USE.search(sentence)
                sentence = EXCEPT.sub("", sentence[:stop.start()] if stop else sentence)
            elif kind == "side_effect":
                # what happens after an overdose is not a side effect of normal use
                overdose = bool(OVERDOSE.search(sentence) or overdose and re.match(r"(the|this|it|and|which)\b", sentence, re.I))
                if overdose or NOT_AN_EFFECT.search(sentence):
                    continue
                sentence = PATIENTS.sub("", sentence)
            elif kind == "interaction" and NOT_AN_INTERACTION.search(sentence):
                continue
            elif kind in ("avoid", "caution") and ALLOWED.search(sentence):
                continue
            elif kind == "caution" and REACTION.search(sentence) and not re.search(r"histor|patients with", sentence, re.I):
                continue
            for group, term, pattern in terms:
                if group == vocabulary and (kind, term) not in found and pattern.search(sentence) and not (
                        kind == "interaction" and pattern.search(name)):
                    found.append((kind, term))
    return found


def breastfeeding(text: str) -> str:
    low = re.sub(r"\s+", " ", text.lower())
    if not low.strip():
        return ""
    if re.search(r"no contra-?indic|compatible|does not enter|considered safe|safe (to|in|during)", low) and "not compatible" not in low:
        return "compatible"
    if re.search(r"contra-?indicated|not (be )?recommended|discontinue|avoid|should not|do not|not advis|interrupt", low):
        return "avoid"
    if re.search(r"caution|monitor|alert|observe|careful", low):
        return "caution"
    return "unknown" if re.search(r"unknown|not known|no (data|information)", low) else "passes" if re.search(r"milk", low) else ""


def storage(text: str) -> str:
    kept = []
    for line in text.split("\n"):                         # the next chapter's introduction can follow the last line
        if re.match(r"^\s*\d{1,2}\.(\d+\.?)*\s+[A-Z]{3}", line) or re.match(r"^\s*[A-Z][A-Z &,\-]{9,}$", line) or len(kept) >= 8:
            break
        kept.append(line)
    low = " ".join(kept).lower()
    return " ".join(name for name, pattern in STORAGE if re.search(pattern, low))


def presentations(text: str) -> list[str]:
    out = []
    for item in sentences(text):
        item = re.sub(r"\s+", " ", item).strip(" .-")
        if 4 <= len(item) <= 160 and not re.match(r"\d+\.\d", item) and item not in out:
            out.append(item)
    return out


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    table = lambda path: list(csv.DictReader(path.open(encoding="utf-8", newline="")))          # noqa: E731
    names = {r["heading"]: r for r in table(HERE / "names.csv")}
    chapters = table(HERE / "chapters.csv")
    corrections = {}                                      # sentences read in the book after the first run
    for r in table(HERE / "corrections.csv"):
        corrections.setdefault((r["ingredient"], r["change"]), []).append((r["kind"], r["term"]))
    terms = [(r["kind"], r["term"], re.compile(r["pattern"], re.I)) for r in table(OUT / "terms.csv")]
    form_terms = [(t, p) for k, t, p in terms if k == "form"]
    entries, all_facts, forms, medicines = [], [], [], {}
    for number, entry in enumerate(monographs(read(Path(sys.argv[1]))), 1):
        name = names[entry["heading"]]
        slug = re.sub(r"[^a-z0-9]+", "-", name["name_en"].lower()).strip("-")
        medicines[slug] = (slug, name["name_en"], name["name_ar"])
        sections = entry["sections"]
        chapter = [c for c in chapters if int(c["first_page"]) <= entry["page"]][-1]["number"]
        letters = sorted(set(re.findall(r"\b([ABCDX])\b", re.sub(r"factor x\b", "factor X", sections.get("pregnancy_category", "")))))
        entries.append((number, slug, chapter, entry["page"], "/".join(letters), breastfeeding(sections.get("breastfeeding", "")),
                        storage(sections.get("storage", ""))))
        read_here = [f for f in facts(entry, name["name_en"], terms) if f not in corrections.get((slug, "remove"), [])]
        read_here += [f for f in corrections.pop((slug, "add"), []) if f not in read_here]
        all_facts += [(number, kind, term) for kind, term in read_here]
        for text in presentations(sections.get("forms", "")):
            form = next((t for t, p in form_terms if p.search(text)), "")
            if form and re.search(r"\d", text) or form and len(text) <= 60:      # anything else is the next group's introduction
                forms.append((number, text, form))
    for file, header, rows in (
            ("ingredients.csv", ("ingredient", "name_en", "name_ar"), medicines.values()),
            ("formulary_entries.csv", ("entry", "ingredient", "chapter", "page", "pregnancy_category", "breastfeeding", "storage"), entries),
            ("formulary_facts.csv", ("entry", "kind", "term"), all_facts), ("formulary_forms.csv", ("entry", "presentation", "form"), forms),
            ("formulary_chapters.csv", ("chapter", "name_en", "name_ar"), [(c["number"], c["name_en"], c["name_ar"]) for c in chapters])):
        with (OUT / file).open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(header)
            writer.writerows(rows)
        print(file, len(list(rows)))


if __name__ == "__main__":
    main()
