#!/usr/bin/env python3
"""Join the ministry's register of medicines and its list of medicines on the market into `products.csv`.

    python database/palestine/merge_products.py register.tsv list.csv

`register.tsv` has the columns id, name, maker/country, form, category, origin and `list.csv` the columns
id, name, scientific_name, pack, company, origin, as the tables on pharmacy.moh.ps gave them (the pages are in
docs/medicines-in-palestine.md). Both were read by hand in a browser and are not kept here. Prices are ignored.
A product is joined when its name is the same after leaving out spaces, forms and units. Run it from an
environment with the backend's packages."""

import csv, re, sys
from pathlib import Path
from collections import Counter, defaultdict

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
if len(sys.argv) != 3:
    sys.exit(__doc__)
from app.services.medicine_keys import key_of

D = str(ROOT / "data" / "palestine") + "/"
pr = list(csv.DictReader(open(sys.argv[2], encoding="utf-8")))
reg = [[c.strip() for c in l.rstrip("\n").split("\t")] for l in open(sys.argv[1], encoding="utf-8")]
W = r"\b(tablets?|tabs?|caps?|capsules?|caplets?|f\.?c\.?t?|film|coated|mg|ml|mcg|gm?|suspension|susp|syrup|cream|ointment|oint|vials?|amp(oule)?s?|inj(ection)?|solution|for|soln|oral|x)\b\.?"
norm = lambda s: re.sub(r"[^a-z0-9]+", "", re.sub(W, "", re.sub(r"(\d)([a-z])", r"\1 \2", s.lower())))
CO = [
    ("birzeit|^bpc$|\\bbpc\\b", "Birzeit Pharmaceutical Company", "شركة بيرزيت للأدوية"),
    ("jerusalem ph|jepharm", "Jerusalem Pharmaceuticals (Jepharm)", "شركة القدس للمستحضرات الطبية"),
    ("pharmacare", "Pharmacare", "شركة دار الشفاء (فارماكير)"),
    ("beit ?jala", "Beit Jala Pharmaceutical Company", "شركة بيت جالا للأدوية"),
    ("^sama", "Sama Pharmaceuticals", "شركة سما للأدوية"),
    ("alison", "Alison Pharmaceuticals", "شركة أليسون للأدوية"),
    ("gama|gamma", "Gama Pharmaceuticals", "شركة جاما للأدوية"),
    ("middle east pharm|megapharm", "Middle East Pharmaceuticals", "شركة الشرق الأوسط للأدوية"),
]


def company(s):
    for rx, en, ar in CO:
        if re.search(rx, s.lower()):
            return en, ar
    return s, ""


forms = [(r["term"], re.compile(r["pattern"], re.I)) for r in csv.DictReader(open(D + "terms.csv", encoding="utf-8")) if r["kind"] == "form"]
form = lambda *t: next((k for x in t for k, rx in forms if x and rx.search(x)), "")
CT = {
    "Isreal": "Israel",
    "Usa": "United States",
    "Uk": "United Kingdom",
    "Lativia": "Latvia",
    "Irland": "Ireland",
    "S Denmark": "Denmark",
    "Slovak Republic": "Slovakia",
    "Republic Of Croatia": "Croatia",
    "Republic Of South Africa": "South Africa",
    "Republic Of Korea": "South Korea",
    "Gaza": "Palestine",
    "Holland": "Netherlands",
    "The Netherlands": "Netherlands",
    "U.S.A": "United States",
    "England": "United Kingdom",
    "Srael": "Israel",
    "Span": "Spain",
    "Itlay": "Italy",
    "Narway": "Norway",
    "Kingdom Of Bahrain": "Bahrain",
    "Polan": "Poland",
    "S, Denmark": "Denmark",
    "Nertherlands": "Netherlands",
    "Eu": "",
    "Israel Or Vitamed Ph. Industries Ltd, Binyamina Plant": "Israel",
}


def country(c):
    c = re.sub(r"(?i)\s+or pharmacare.*", "", c).strip(" .")
    c = re.sub(r"\s+", " ", c).title()
    return CT.get(c, c)


out = []
byname = defaultdict(list)
first = lambda n: next(iter(re.findall(r"[A-Za-z][A-Za-z\-]{3,}", n)), "").lower()
brand = defaultdict(Counter)
for r in pr:
    k = key_of(r["scientific_name"])
    if k:
        brand[first(r["name"])][k] += 1
    en, ar = company(r["company"])
    loc = r["origin"] == "local"
    row = dict(
        product="P" + r["id"],
        name=re.sub(r"\s+", " ", r["name"]).strip(),
        scientific_name=re.sub(r"\s+", " ", r["scientific_name"]).strip(),
        ingredient_key=k or "",
        company=en if loc else "",
        company_ar=ar if loc else "",
        country="Palestine" if loc else "",
        agent="" if loc else r["company"],
        form=form(r["name"], r["pack"], r["scientific_name"]),
        pack=r["pack"],
        origin=r["origin"],
        registered="",
        listed="yes",
        linked_by="list" if k else "",
    )
    out.append(row)
    byname[norm(r["name"])].append(row)
matched = linked = 0
for i, n, mk, fo, cat, ori in reg:
    m, _, c = mk.rpartition("/") if "/" in mk else (mk, "", "")
    en, ar = company(m.strip())
    c = country(c)
    loc = ori.startswith("Local")
    n = re.sub(r"\s+", " ", n)
    hit = [x for x in byname.get(norm(n), []) if x["origin"] == ("local" if loc else "imported") and not x["registered"]]
    if hit:
        for x in hit:
            x["registered"] = i
            x["company"] = en
            x["company_ar"] = ar
            x["country"] = "Palestine" if loc else c
            x["form"] = form(fo) or x["form"]
        matched += 1
        continue
    # the brand's ingredient, where every product of that brand on the ministry list has the same one
    f = first(n)
    k = ""
    rest = re.sub(W, " ", re.sub(r"\d+(\.\d+)?|[^A-Za-z ]", " ", n).lower()).split()
    if (
        f in brand
        and len(brand[f]) == 1
        and sum(brand[f].values()) >= 1
        and [
            w
            for w in rest
            if len(w) > 3
            and w != f
            and w
            not in (
                "teva",
                "taro",
                "accord",
                "sandoz",
                "cutaneous",
                "vaginal",
                "drops",
                "lotion",
                "powder",
                "spray",
                "chewable",
                "suppositories",
                "suppository",
                "effervescent",
                "eyedrops",
                "paediatric",
                "infusion",
                "concentrate",
                "sachets",
                "prefilled",
                "syringe",
            )
        ]
        == []
    ):
        k = next(iter(brand[f]))
    out.append(
        dict(
            product="R" + i,
            name=n,
            scientific_name="",
            ingredient_key=k,
            company=en,
            company_ar=ar,
            country="Palestine" if loc else c,
            agent="",
            form=form(fo, n),
            pack="",
            origin="local" if loc else "imported",
            registered=i,
            listed="",
            linked_by="brand" if k else "",
        )
    )
    linked += bool(k)
K = {x["ingredient_key"] for x in out if x["ingredient_key"] and "+" not in x["ingredient_key"]}
gen = 0
for x in out:  # generics named after their ingredient: PAZOPANIB PHARMACARE 400 MG
    if not x["ingredient_key"]:
        k = key_of(first(x["name"]))
        if k in K and not re.search(
            r"[/&+]|\bplus\b|\bco\b|\bcomp|\bcold\b|\bflu\b|\bhct\b|\bhydrochlorothiazide|,| and ",
            x["name"].lower().replace("mg/ml", "").replace("mg/5ml", "").replace("i/v", ""),
        ):
            x["ingredient_key"] = k
            x["linked_by"] = "name"
            gen += 1
print(
    len(out),
    "matched",
    matched,
    "linked brand",
    linked,
    "linked generic",
    gen,
    "no key",
    sum(not x["ingredient_key"] for x in out),
    "no form",
    sum(not x["form"] for x in out),
    Counter(x["origin"] for x in out),
)
var = defaultdict(Counter)
simple = lambda c: re.sub(
    r"[^a-z0-9]+", " ", re.sub(r"\b(ltd|limited|gmbh|s ?\.? ?p ?\.? ?a|s ?\.? ?a|co|inc|plc|company|industries|kg|kgaa|ag)\b\.?", "", c.lower())
).strip()
for x in out:
    var[simple(x["company"])][x["company"]] += 1
best = {k: max(v, key=lambda c: (c != c.lower(), v[c])) for k, v in var.items()}
for x in out:
    if x["company"]:
        c = best[simple(x["company"])]
        x["company"] = c.title() if c == c.lower() else c
out.sort(key=lambda x: (x["name"].lower(), x["product"]))
csvw = csv.DictWriter(open(D + "products.csv", "w", encoding="utf-8", newline=""), out[0].keys(), lineterminator="\n")
csvw.writeheader()
csvw.writerows(out)
