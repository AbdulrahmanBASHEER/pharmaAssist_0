#!/usr/bin/env python3
"""Turn the leaflets Palestinian companies publish for their own medicines into the tables in `data/palestine`.

    python database/palestine/extract_leaflets.py leaflets.json

`leaflets.json` is a list of {url, page, title, company, pages}: the address of each PDF, the company's page for the
medicine, its title there, and the text of the PDF's pages. The leaflets are the companies' own and are not kept in
this repository: as with the formulary, each sentence is only compared with the vocabulary in `terms.csv`, and what is
kept is the term, the kind of section it stood in and the leaflet's address, so that anyone can open the leaflet and
check it. Doses are not read. `leaflets_checked.csv` holds the ingredients and details that were read by hand."""

import csv
import importlib.util
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parents[1] / "data" / "palestine"
sys.path.insert(0, str(HERE.parents[1] / "backend"))
from app.services.medicine_keys import key_of                                          # noqa: E402

spec = importlib.util.spec_from_file_location("formulary", HERE / "extract_formulary.py")
formulary = importlib.util.module_from_spec(spec)
spec.loader.exec_module(formulary)

# {x} is the brand. The first pattern that matches a whole line decides which section starts there.
HEADINGS = [(name, re.compile(pattern, re.I)) for name, pattern in [
    ("skip", r"(1\.|2\.|3\.)?\s*in this leaflet.*|reporting of (suspected )?side effects.*|read all of this leaflet.*|keep this leaflet.*"),
    ("dose", r"(how to (take|use|give|apply)|dos(age|e|ing)|recommended dos|directions|method of|administration|instructions? for|if you (forget|miss|(accidentally )?(take|use)d? (more|too|a higher|an over)|stop)|"
             r"missed dose|to avoid poisoning|avoid poisoning|over-? ?dos|the dose is).*"),
    ("activity", r"(therapeutic|product|pharmacological|medical) (activity|group|class).*|pharmacotherapeutic group.*|what does .*contain.*|mechanism.*"),
    ("composition", r"composition.*|(what )?\S+( \S+){0,4} contains?\s*:?|each .{0,40}contains?\s*:?|active (ingredient|substance)s?.*|contents of the pack.*|.*further information.*|"
                    r"important information about some.*|inactive ingredients?.*|excipients.*"),
    ("storage", r"(how to store|storage|store at).*"),
    ("presentation", r"presentations?.*|what .{2,40} looks like.*|packag.*"),
    ("use", r"((approved|therapeutic) )?indications?( and usage)?\s*:?|what .{2,60} (is|are) (and what (it|they) (is|are) )?used for.*|(what is )?.{2,50} (is )?(used|indicated) (for|to|in)( the)?( treatment of)?\s*:?|uses?\s*:"),
    ("before", r"(what you need to know )?before (you|your child|using|taking|use).{0,60}"),
    ("interaction", r"(product )?((drug|medicine|medicinal)?[- ]?interactions?).*|.{0,30}interactions? with other.*|(taking|using|use of|use with) (other|another) (medic|drug).*|other medicines and.*|"
                    r".{2,40} and other medicines.*"),
    ("alcohol", r"use of the medicine and alcohol.*|.{2,40} (with|and) (food|alcohol).*|use of the medicine and food.*"),
    ("side_effect", r"(possible |additional |common |serious |severe |undesirable |other |reported |the )*(side|adverse|unwanted)[- ]?effects?( that .*)?\s*:?|adverse reactions?\s*:?|undesirable effects.*"),
    ("avoid", r"(when|in which cases?) (should|must|shouldn.t|is|can) .*(not|n.t|contra-?indicated).*|.{0,60}contra-?indic(ated|ations?)( (in|for|with) .{0,60})?\s*:?|"
              r"do not (take|use|give|apply) (?!this medicine without|the medicine without|.*without consult|.*before consult).{2,40}?( if| in| when)?.{0,24}\s*:|do not (take|use|give) \S+( \S+)?( if.{0,12})?|"
              r".{2,50} (should|must) not be (used|taken|given)( if| in| by| when)?.{0,30}\s*:?"),
    ("caution", r"do not (take|use|give) .{2,40}without consult.*|(special )?(warnings?|precautions?|cautions?)( (and|&|for|on|regarding|concerning) .*)?\s*:?|.*take special care.*|"
                r"talk to your (doctor|pharmacist).{0,60}:|(tell|inform|consult) your (doctor|physician).{0,60}:|important information.*|special warnings.*"),
    ("pregnancy", r"(if you are )?(pregnan|breast-? ?feed|lactation|fertility).{0,60}"),
    ("caution_driving", r"driving.*"),
]]
SOURCES = {"Beit Jala Pharmaceutical Company": "beit-jala-leaflets", "Pharmacare": "pharmacare-leaflets"}               # who publishes it
FACTS = {"use": ("use", "use"), "avoid": ("avoid", "state"), "caution": ("caution", "state"), "side_effect": ("side_effect", "side"), "interaction": ("interaction", "interacts")}
# "medicines for depression", "(used to treat gout)": why someone takes the other medicine, not a condition to avoid
OTHER_MEDICINE = re.compile(r"\((used|for|to|e\.g)\b[^)]*\)?|\b(used )?(for|to) (the )?treat(ment|ing)?( of)? [^,.;]*|\bif (you|your child) (are|is) (currently )?(tak|receiv|us)ing (?!care)[^.;]*|\bif you take .*|"
                            r"\b(medicines?|drugs?|inhibitors?) (for|used|against) [^,.;]*", re.I)
SIGNS = re.compile(r"(signs?|symptoms?|reactions?)\b.{0,40}\b(includ|such as|may be|can be)|that (may|can) cause|side effect|out of (the )?reach|if (your|the|a) child swallow|accidental", re.I)
ASK = re.compile(r"\b(talk to|consult|tell|inform|ask) (your|a|the) (doctor|pharmacist|physician)|special care|with caution|caution (is|should)", re.I)
ONLY_CAUTION = {"driving", "sunlight", "tests", "stop-suddenly", "dependence"}
BULLET = re.compile(r"^[\s•▪●·\-–*❖➢✓✔!o\ue000-\uf8ff]+(?=[A-Z\d\s])|^\d{1,2}\s*[.)-]\s*")


def sections(text: str) -> dict[str, list[str]]:
    current, found = "skip", {}
    for line in text.split("\n"):
        if len(re.findall("[A-Za-z]", line)) < 3:                      # the Arabic half of the leaflet
            continue
        bare = BULLET.sub("", BULLET.sub("", line.strip())).strip()
        name = next((n for n, p in HEADINGS if p.fullmatch(bare)), None) if len(bare) <= 95 else None
        if name == "pregnancy" and current in ("avoid", "caution") and re.match(r"\s*[•▪●·\-–*❖➢✓✔\ue000-\uf8ff]", line):    # one item of a list, not a heading
            name = None
        rest = bare if name == "avoid" and not bare.endswith(":") else ""
        if not name and (m := re.match(r"([A-Z][A-Za-z ,'’&/-]{3,95}?)\s*[:?]\s*(\S.*)", bare)):           # "Side effects: nausea, ..."
            name = next((n for n, p in HEADINGS if p.fullmatch(m[1] + ":")), None)
            rest = m[2] if name else ""
        if name:
            current = "caution" if name == "before" else name
            found.setdefault(current, [])
            line = rest
        if line.strip():
            found.setdefault(current, []).append(line)
    return found


def facts(parts: dict[str, list[str]], terms: list, names: str, brand: str) -> list[tuple[str, str]]:
    found = []

    def read(kind, vocabulary, lines):
        lines = [re.sub(rf"\b{re.escape(brand)}\b", "it", li, flags=re.I) for li in lines]              # "Prostanil" is not the prostate
        for sentence in formulary.sentences("\n".join(re.sub(r"^\s*[•▪●❖➢✓✔\ue000-\uf8ff]\s*", "- ", li) for li in lines)):
            if kind == "use":
                stop = formulary.NOT_A_USE.search(sentence)
                sentence = formulary.EXCEPT.sub("", sentence[: stop.start()] if stop else sentence)
            elif kind == "side_effect":
                if formulary.NOT_AN_EFFECT.search(sentence) or formulary.OVERDOSE.search(sentence):
                    continue
                sentence = formulary.PATIENTS.sub("", sentence)
            elif kind == "interaction" and formulary.NOT_AN_INTERACTION.search(sentence):
                continue
            elif kind in ("avoid", "caution"):
                if formulary.ALLOWED.search(sentence) or SIGNS.search(sentence):
                    continue
                sentence = re.sub(r"\b(you or |you/)?your child\b(?!.{0,12}(under|young|less))", "", OTHER_MEDICINE.sub("", sentence), flags=re.I)
            for group, term, pattern in terms:
                if group == vocabulary and (kind, term) not in found and pattern.search(sentence) and not (kind == "interaction" and pattern.search(names)):
                    found.append(("caution" if kind == "avoid" and (term in ONLY_CAUTION or ASK.search(sentence)) else kind, term))

    # "Activity: an antihistamine for the relief of hay fever" names the use too
    parts = {**parts, "use": parts.get("use", []) + ["- " + li for li in " ".join(parts.get("activity", [])).split(". ") if re.search(r"treat|relie|manage|prevent|indicated|used (for|to|in)", li, re.I)]}
    for section, (kind, vocabulary) in FACTS.items():
        read(kind, vocabulary, parts.get(section, []))
    # "Do not take this medicine" or "talk to your doctor" under the heading about pregnancy
    for section, words in (("pregnancy", ("pregnancy", "breastfeeding")), ("caution_driving", ("driving",)), ("alcohol", ("alcohol",))):
        text = " ".join(parts.get(section, []))
        if section in parts and re.search(r"[a-z]{4}", text):
            for term in words:
                pattern = next(p for g, t, p in terms if g == "state" and t == term)
                told = section != "pregnancy" and pattern.search(text) or section == "pregnancy" and (pattern.search(text) or re.search(r"do not (take|use)|consult|ask|doctor|physician", text, re.I))
                if section != "pregnancy" and re.search(r"(no|not).{0,30}(effect|affect|influence)", text, re.I) and not re.search("dizz|drows|vision|careful|avoid|should not", text, re.I):
                    told = None
                if told and ("avoid", term) not in found and ("caution", term) not in found:
                    found.append(("caution", term))
    avoided = {t for k, t in found if k == "avoid"}
    uses = {t for k, t in found if k == "use"}
    return [(k, t) for k, t in dict.fromkeys(found) if not (k == "caution" and t in avoided) and not (k == "use" and t == "diabetes" and uses & {"diabetes-1", "diabetes-2"})]


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    table = lambda path: list(csv.DictReader(path.open(encoding="utf-8", newline="")))          # noqa: E731
    terms = [(r["kind"], r["term"], re.compile(r["pattern"], re.I)) for r in table(OUT / "terms.csv")]
    checked = {r["url"]: r for r in table(HERE / "leaflets_checked.csv")}
    leaflets, rows, problems = [], [], []
    texts = {x["url"]: x for x in json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))}
    for number, (url, by_hand) in enumerate(checked.items(), 1):          # the same leaflet under two addresses is listed once
        leaflet = texts[url]
        text = "\n".join(leaflet["pages"])
        key = key_of(by_hand["ingredients"])
        read = [f for f in facts(sections(text), terms, by_hand["ingredients"], re.split(r"[ -]", by_hand["name"])[0]) if not {"/".join(f), f[0] + "/*"} & set(by_hand["remove"].split())]
        read += [tuple(f.split("/")) for f in by_hand["add"].split() if tuple(f.split("/")) not in read]
        if missing := {"use", "side_effect"} - {k for k, _ in read}:
            problems.append((by_hand["name"], missing, url.rsplit("/", 1)[-1]))
        date = re.search(r"\b(0?[1-9]|1[0-2])\s*[./-]\s*(20[012]\d)\b", " ".join(re.findall(r".*(?:PIL|BJP|revis|approv|updated|determined).*", text, re.I)))
        languages = " ".join(la for la, p in (("ar", "[\u0621-\u064a\ufe80-\ufefc]{3}"), ("en", r"\b(the|and|of)\b"), ("he", "[\u05d0-\u05ea]{3}")) if re.search(p, text))
        leaflets.append((number, by_hand["name"], key, by_hand["company"] or leaflet["company"], SOURCES[leaflet["company"]], url, leaflet["page"], languages, f"{date[2]}-{int(date[1]):02}" if date else ""))
        assert all((FACTS[k][1], t) in {(g, n) for g, n, _ in terms} for k, t in read), f"a term in leaflets_checked.csv is not in terms.csv: {url}"
        rows += [(number, k, t) for k, t in read]
    for file, header, content in (("leaflets.csv", ("leaflet", "name", "ingredient_key", "company", "source", "url", "page_url", "languages", "revised"), leaflets),
                                  ("leaflet_facts.csv", ("leaflet", "kind", "term"), rows)):
        with (OUT / file).open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(header)
            writer.writerows(content)
        print(file, len(content))
    for problem in problems:
        print("nothing read:", *problem)


if __name__ == "__main__":
    main()
