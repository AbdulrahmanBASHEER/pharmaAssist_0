#!/usr/bin/env python3
"""The Palestinian database and the assistant's reading rules as one file for the demo, which has no server.

    DATABASE_URL=postgresql://... python database/palestine/build_demo.py

Writes `frontend/prototype/k/psdb.json`, and the names that a photo of a box can carry in
`frontend/prototype/photo/names.json`. Run it after `data/palestine`, `data/israel` or the rules in `research.py`,
`label_facts.py` and `box_text.py` change, on a database that has loaded the new files (the backend does that when it starts)."""

import gzip
import json
import os
import sys
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("JWT_SECRET", "not used by this script, only required")
from app.services import arabic_terms as at                                            # noqa: E402
from app.services import assistant, box_text, label_facts, research                              # noqa: E402
from app.services import palestine as ps                                               # noqa: E402
from app.services.medicine_keys import SAME, key_of                                    # noqa: E402
from app.services.names import normalize, ordinary_words                                               # noqa: E402

LISTS = ("uses", "avoid", "cautions", "side_effects", "interactions", "storage")


class Index(list):
    """Values kept once, and named by their place."""

    def __init__(self) -> None:
        super().__init__()
        self.at: dict[str, int] = {}

    def __call__(self, value) -> int:
        if value is None:
            return -1
        key = json.dumps(value, ensure_ascii=False)
        if key not in self.at:
            self.at[key] = len(self)
            self.append(value)
        return self.at[key]


def rules() -> dict:
    """The patterns the assistant reads questions, articles and labels with."""
    terms, names = label_facts.vocabulary()
    return {
        "aspects": {k: list(v) for k, v in research.ASPECTS.items()}, "titles": {k: list(v) for k, v in assistant._ASPECT_TITLES.items()},
        "explain": research.EXPLAIN.pattern, "medical": research._MEDICAL.pattern, "food": research._FOOD.pattern, "notHealth": research._NOT_HEALTH.pattern, "lead": research._LEAD, "amount": research._AMOUNT.pattern,
        "stop": sorted(research._STOP), "stopAr": sorted({normalize(w) for w in at.FILLER} | research._STOP_AR), "urgent": assistant.URGENT.pattern,
        "available": assistant.AVAILABLE.pattern, "compare": assistant.COMPARE.pattern, "availableStop": sorted(assistant._AVAILABLE_FILLER), "intents": {k: v.pattern for k, v in assistant.INTENT_PATTERNS.items()},
        "recalled": assistant.RECALLED.pattern, "recalledStop": sorted(assistant._RECALLED_FILLER), "groups": {k: v.pattern for k, v in assistant.GROUP_PATTERNS.items()},
        "terms": [[kind, term, pattern.pattern, *names[kind, term]] for kind, term, pattern in terms if kind != "form"],
        "label": {n: getattr(label_facts, n).pattern for n in ("NOT_A_USE", "EXCEPT", "NOT_AN_EFFECT", "PATIENTS", "OVERDOSE", "NOT_AN_INTERACTION", "ALLOWED", "COMMON", "TRIAL",
                                                               "NOT_A_CONDITION", "WARNING_TITLE", "ABOUT_PRESSURE")},
        "ordinary": " ".join(sorted(ordinary_words())), "forms": sorted(ps.FORM_WORDS), "against": assistant.AGAINST.pattern.replace("(?:^|\\s)", "(?:^|\\s)"),
        "disclaimer": {"web": assistant.WEB_DISCLAIMER, "palestine": assistant.PALESTINE_DISCLAIMER, "us": assistant.US_BASIS_DISCLAIMER, "israel": assistant.ISRAEL_DISCLAIMER},
    }


def medicine(c, key: str, term: Index) -> dict:
    """What one key's card needs, in the short form psdemo in the app reads."""
    m, d = ps.medicine(c, key), {}
    if m:
        d["m"] = {x: m[x] for x in ("id", "basis", "name", "name_ar", "pregnancy_category", "us_label_url") if m.get(x)}
        for name in LISTS:
            if m[name]:
                d["m"][name] = [[term([f["name"], f["name_ar"]]), *f.get("pages", [])] for f in m[name]]
        if later := assistant.label_on_pregnancy(c, key):
            d["m"]["on_label"] = [later[0], later[1]]
        if m["breastfeeding"]:
            d["m"]["breastfeeding"] = term([m["breastfeeding"]["name"], m["breastfeeding"]["name_ar"]])
        if m["birzeit_manual"]:
            d["z"] = 1
    else:
        d["n"] = ps._names_of(c, key)
    if strict := ps.controlled(c, key, ""):
        d["c"] = strict
    if parts := ps.components(c, key):
        d["p"] = [term([x["name"], x["name_ar"]]) for x in parts]
    if leaflets := ps.leaflets(c, key):
        d["l"] = [{x: r[x] for x in ("id", "name", "company", "company_ar", "source", "url", "languages")} for r in leaflets]
    if findings := c.execute("SELECT text_en AS text, text_ar, source FROM palestine.study_findings WHERE ingredient_key = %s ORDER BY finding", (key,)).fetchall():
        d["f"] = findings
    if c.execute("SELECT EXISTS (SELECT 1 FROM palestine.essential_medicines WHERE ingredient_key = %s) AS ok", (key,)).fetchone()["ok"]:
        d["e"] = 1
    return d


def box_names(c) -> dict:
    """What `box_text.read` looks names up in, for the same reading in the browser (photo.js)."""
    known, keys = box_text.vocabulary(c), Index()
    return {"brands": {word: [[keys(k) for k in sorted(name.keys)], int(name.here), *([name.shown] if name.shown.lower() != word else [])] for word, name in sorted(known.brands.items())}, "ingredients": dict(sorted(known.ingredients.items())),
            "keys": keys, "packaging": sorted(box_text.PACKAGING), "never": sorted(box_text._NEVER), "rarely": sorted(box_text._RARELY), "ordinary": " ".join(sorted(ordinary_words()))}


def main() -> None:
    c = psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row)
    term, company, agent, form = Index(), Index(), Index(), Index()
    products = [p for p in ps.products(c) if p["origin"] != "learned"]      # those are in the server's own database
    keys = sorted({p["ingredient_key"] for p in products if p["ingredient_key"]}
                  | {r["ingredient_key"] for t in ("ingredients", "leaflets") for r in c.execute(f"SELECT ingredient_key FROM palestine.{t}").fetchall()})
    place = {k: i for i, k in enumerate(keys)}
    medicines = [medicine(c, k, term) for k in keys]
    rows = [[p["id"], p["name"].replace("\u200e", ""), place.get(p["ingredient_key"], -1), company([p["company"], p["company_ar"]] if p["company"] else None), agent(p["agent"]),
             form([p["form"], p["form_ar"]] if p["form"] else None), (p["origin"] == "local") * 1 + p["registered"] * 2 + p["listed"] * 4 + (p["origin"] == "israel") * 8] for p in sorted(products, key=ps._order)]
    notices = [{"id": n["notice"], "published": n["published"].isoformat(), "kind": n["kind"], "subject": n["subject_en"], "subject_ar": n["subject_ar"], "batches": n["batches"],
                "every_batch": n["every_batch"], "company": n["company"], "company_ar": n["company_ar"], "url": n["url"], "b": n["brands"], "k": n["ingredient_keys"]}
               for n in c.execute("SELECT * FROM palestine.notices ORDER BY published DESC, notice").fetchall()]

    names: dict[str, int] = {}

    def name(word: str, key: str | None) -> None:
        if key in place and word.strip():
            names.setdefault(normalize(word), place[key])

    for word, row in ps._names(c).items():
        name(word, row["ingredient_key"])
    for b in at.LOCAL_BRANDS:
        for word in [b["brand"], *at.terms(b["brand_ar"] or ""), *at.terms(b["other_spellings"] or "")]:
            name(word, key_of(b["active_ingredient"]))
    for (_, generic), words in at.MISSING.items():
        for word in at.terms(words):
            name(word, key_of(generic))
    for r in c.execute("SELECT alias, target FROM pharma_api.name_aliases").fetchall():
        name(r["alias"], key_of(r["target"] or ""))
    for word, key in [*SAME.items(), ("vitamin b12", "cyanocobalamin"), ("vitamin d", "cholecalciferol"), ("vitamin d3", "cholecalciferol"), ("vitamin c", "ascorbic")]:
        name(word, key)

    controlled = c.execute("SELECT * FROM palestine.controlled").fetchall()
    sources = [{**r, "read_on": str(r["read_on"])} for r in c.execute(
        "SELECT source, kind, title_en AS title, title_ar, publisher_en AS publisher, publisher_ar, year, url, read_on, read_as FROM palestine.sources").fetchall()]
    text = json.dumps({"T": term, "C": company, "A": agent, "F": form, "K": medicines, "k": keys, "P": rows, "N": notices, "S": sources, "names": names,
                       "ctl": {b.strip().lower(): r["ingredient_key"] for r in controlled for b in r["brands"].split(",")},
                       "cx": {r["ingredient_key"]: {"ingredient": r["ingredient_key"], "ingredient_ar": r["name_ar"], "level": r["level"]} for r in controlled},
                       "rules": rules()}, ensure_ascii=False, separators=(",", ":"))
    (ROOT / "frontend" / "prototype" / "k" / "psdb.json").write_text(text, encoding="utf-8")
    box = json.dumps(box_names(c), ensure_ascii=False, separators=(",", ":"))
    (ROOT / "frontend" / "prototype" / "photo" / "names.json").write_text(box, encoding="utf-8")
    print(f"photo/names.json {len(box) // 1024} KB, {len(gzip.compress(box.encode())) // 1024} KB compressed")
    print(f"psdb.json {len(text) // 1024} KB, {len(gzip.compress(text.encode())) // 1024} KB compressed: {len(rows)} products, {len(keys)} ingredients, {len(names)} names")


if __name__ == "__main__":
    main()
