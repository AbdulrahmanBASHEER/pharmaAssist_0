"""An Arabic summary read from a label's own English sections, for medicines that have none written by hand.

Each sentence is compared with the terms in `data/palestine/terms.csv`, the same ones the national formulary
and the companies' leaflets are read with, and the Arabic names of the terms found are listed. No sentence is
translated, no dose is read, and no pharmacist has reviewed the result. Where no term is found the summary
says so and sends the person to the English text and the pharmacist."""

import csv
import re
from functools import lru_cache

from ..config import REPO_DIR
from .medicine_keys import key_of, key_for_label

DATA = REPO_DIR / "data" / "palestine"
NOT_A_USE = re.compile(r"\b(limitations? of use|not (be )?(indicated|recommended|effective|useful|used|appropriate|for|been (established|studied))|should not|must not|contra-?indicated|avoid|does not|do not|never)\b", re.I)
WHO = re.compile(r"\b(with|and) (one or more |at least one |additional |other )*risk factors?[^.;]*|\b(without|if allerg\w*|other than|except|resistant to|intoleran\w* (of|to)|inadequate\w* (response|controlled)[^,.;]*)\b[^,;.]*", re.I)
NOT_AN_EFFECT = re.compile(r"\b(no (evidence|known|reports?|significant|effect)|not (been )?(cause|reported|observed|associated)|does not|do not|less (likely|frequent))\b|over-?dos", re.I)
HISTORY = re.compile(r"\b(clinical (trials|studies)|were (treated|enrolled)|baseline|exposure to|patients with [a-z ]+ (were|received))\b", re.I)
NOT_AN_INTERACTION = re.compile(r"\b(no (known|significant|clinically|effect|dos\w+ adjust)|does not|not (appreciably|significantly|expected))\b", re.I)
SEE_LABEL = "تذكر النشرة هذا القسم بالإنجليزية ولم نستطع تلخيصه. اقرأ النص الإنجليزي أو اسأل الصيدلي."
_NONE = re.compile(r"\W*(\d+ )?(contraindications?|drug interactions?)?\W*none( known| reported)?\b", re.I)


@lru_cache
def _terms() -> dict[str, list[tuple[str, str, re.Pattern]]]:
    out: dict[str, list] = {}
    with (DATA / "terms.csv").open(encoding="utf-8", newline="") as handle:
        for r in csv.DictReader(handle):
            out.setdefault(r["kind"], []).append((r["term"], r["name_ar"].replace(" (الأعمار في الدليل)", ""), re.compile(r["pattern"] or "(?!)", re.I)))
    return out


@lru_cache
def _names() -> dict[str, str]:
    from .arabic_leaflets import NAMES_AR
    out = dict(NAMES_AR)
    for file, english in ((DATA / "names_ar.csv", "ingredient_key"), (DATA.parent / "israel" / "names_ar.csv", "ingredient_key"), (DATA / "ingredients.csv", "name_en")):
        with file.open(encoding="utf-8", newline="") as handle:
            for r in csv.DictReader(handle):
                out.setdefault(key_of(r[english]) or r[english], re.sub(r"\s*\(.*?\)", "", r["name_ar"]))
    return out


def _sentences(text: str, size: int) -> list[str]:
    return re.split(r"(?<=[a-z)\]])[.;]\s+(?=[A-Z•])|\n+|\s*[•·]\s*", re.sub(r"\[see[^\]]*\]|\(\s*[\d., ]+\)", " ", text[:size]))


def _found(kind: str, text: str | None, limit: int, size: int = 6000, skip: re.Pattern | None = None, names: str = "", without: frozenset = frozenset()) -> list[str]:
    """The Arabic names of the terms in a text, in the order the label gives them."""
    at: dict[str, tuple[int, int]] = {}
    limits = False
    for i, sentence in enumerate(_sentences(text or "", size)):
        if limits:                                        # "Limitations of use" is about what it is not for
            break
        if kind == "use":
            stop = NOT_A_USE.search(sentence)
            sentence = WHO.sub("", sentence[:stop.start()] if stop else sentence)
            limits = bool(stop and re.match("limitation", stop[0], re.I))
        elif skip and skip.search(sentence):
            continue
        for term, name, pattern in _terms().get(kind, []):
            if name not in at and term not in without and (m := pattern.search(sentence)) and not (kind == "interacts" and pattern.search(names)):
                at[name] = (i, m.start())
    specific = [n for n in at if n.startswith("السكري ") or n.startswith("النوع")]
    return [n for n in sorted(at, key=at.get) if not (n == "السكري" and specific)][:limit]


# Uses that no Palestinian source names, so `terms.csv` has no term for them
_MORE_USES = [(re.compile(pattern, re.I), name) for pattern, name in (
    (r"glycemic control|diabetes mellitus", "السكري"), (r"glioblastoma|astrocytoma", "السرطان"), (r"proctitis", "التهاب المستقيم"), (r"precocious puberty", "البلوغ المبكر"),
    (r"presbyopia", "ضعف القراءة عن قرب"), (r"methemoglobin", "زيادة الميتهيموغلوبين في الدم"), (r"hepatorenal", "قصور الكلى مع مرض الكبد"), (r"hypophosphat", "نقص الفوسفات"),
    (r"miosis|mydria", "عمليات العين"), (r"angiograph|angioscop", "تصوير أوعية العين"), (r"replenish|hydration", "تعويض السوائل والأملاح"), (r"musculo-? ?skeletal", "ألم العضلات"),
    (r"smoking cessation", "الإقلاع عن التدخين"), (r"strongyloid|onchocerc", "الديدان"), (r"urea cycle|hyperammon", "ارتفاع الأمونيا الوراثي في الدم"), (r"covid", "كوفيد-19"),
    (r"huntington", "الحركات اللاإرادية في مرض هنتنغتون"), (r"inflammatory conditions of the [a-z ]*conjunctiva", "التهاب العين غير الجرثومي"), (r"central venous access", "فتح القسطرة الوريدية المسدودة"),
    (r"emphysema", "انتفاخ الرئة الوراثي"), (r"cystin", "داء السيستين"), (r"elevations? in iop|post-?surgical", "ارتفاع ضغط العين بعد عمليات الليزر"), (r"challenge test", "فحص حساسية القصبات"),
    (r"frostbite", "قضمة الصقيع الشديدة"), (r"claudication", "ألم الساقين عند المشي بسبب ضعف الدورة الدموية"), (r"fibromyalgia", "ألم العضلات الليفي"), (r"triglycerid", "ارتفاع الدهون الثلاثية"))]


def _uses(text: str) -> str:
    return _list("", _found("use", text, 8) or [name for pattern, name in _MORE_USES if pattern.search(text[:1500])])


def _list(title: str, names: list[str]) -> str:
    return f"{title and title + ': '}{'، '.join(names)}." if names else SEE_LABEL


_NO_ILLNESS = frozenset(("tests", "driving", "stop-suddenly"))
_NOT_CHRONIC = _NO_ILLNESS | {"children", "pregnancy", "breastfeeding", "older-adults", "allergy-to-it", "surgery", "infection"}


def _avoid(text: str, own: str) -> str:
    if _NONE.match(text):
        return "لا موانع محددة في النشرة. اسأل الصيدلي مع ذلك."
    text = re.sub(r"(potentiat|hypotensive effect)[^.;•]*", " ", text, flags=re.I) if re.search("nitrate", text, re.I) else text
    states, others = _found("state", text, 12, without=_NO_ILLNESS), _found("interacts", text, 8, names=own)
    if states or others:
        return "، ".join([*states, *([f"تناول {others[0]}", *others[1:]] if others else [])]) + "."
    return "حساسية من الدواء أو أحد مكوناته." if re.search(r"hypersensitiv|allerg", text, re.I) else SEE_LABEL


def _pregnancy(text: str) -> str:
    if re.search(r"contraindicated|fetal (harm|toxicity)|harm to (the|a|an unborn) ?(fetus|baby)|teratogen|birth defect|embryo-?fetal", text, re.I):
        return "قد يضر الجنين حسب النشرة. لا تستعمليه أثناء الحمل أو عند التخطيط له قبل سؤال الطبيب، واسأليه عن الرضاعة."
    return "تذكر النشرة معلومات عن الحمل أو الرضاعة. اسألي الطبيب قبل استعماله."


def _children(text: str) -> str:
    if re.search(r"not (been )?(established|recommended|indicated|studied)|contraindicated", text, re.I):
        return "لم تثبت سلامته أو فعاليته عند الأطفال أو عند بعض أعمارهم حسب النشرة. لا يُعطى لطفل إلا بقرار الطبيب."
    return "تذكر النشرة معلومات عن الأطفال. اسأل الطبيب قبل إعطائه لطفل."


def for_label(summary: dict) -> dict | None:
    """The same shape as a summary written by hand (`arabic_leaflets.for_label`)."""
    from .arabic_leaflets import _forms
    key = key_for_label(summary)
    if not key:
        return None
    own = " ".join(summary["ingredients"] or []) or summary["generic_name"] or ""
    names = [_names().get(k) for k in key.split("+")]
    fields = {
        "uses": _uses,
        "side_effects": lambda t: _list("", _found("side", t, 14, 9000, NOT_AN_EFFECT)),
        "contraindications": lambda t: _avoid(t, own),
        "warnings": lambda t: _list("انتبه وأخبر الطبيب عن", _found("state", t, 12, 9000, HISTORY)),
        "ask_before_use": lambda t: _list("إذا كان لديك أو ينطبق عليك", _found("state", t, 12)),
        "stop_use": lambda t: _list("", _found("side", t, 12)),
        "interactions": lambda t: _list("", _found("interacts", t, 14, 9000, NOT_AN_INTERACTION, own)),
    }
    out = {field: make(summary[field]) if summary.get(field) else None for field, make in fields.items()}
    if summary["has_boxed_warning"]:                      # `warnings` starts with the boxed warning when the label has one
        serious = list(dict.fromkeys(_found("side", summary["warnings"], 6, 1800) + _found("state", summary["warnings"], 6, 1800, without=_NO_ILLNESS)))
        out["boxed_warning"] = ("في النشرة تحذير مؤطر، وهو أشد تحذير. " + (f"يذكر: {'، '.join(serious)}. " if serious else "") + "اسأل الطبيب عنه قبل الاستعمال.")
    out["dosage_forms"] = _forms(summary["dosage_forms"])
    excerpts = {g: " ".join(e["text"] for e in part["excerpts"]) for g, part in summary["safety"].items()}
    chronic = _found("state", excerpts["chronic"], 8, without=_NOT_CHRONIC)
    safety = {"pregnancy": _pregnancy(excerpts["pregnancy"]), "children": _children(excerpts["children"]),
              "older_adults": "تذكر النشرة معلومات عن كبار السن. اسأل الطبيب، فقد يحتاجون إلى متابعة أو جرعة مختلفة.",
              "chronic": f"أخبر الطبيب إذا كان لديك: {'، '.join(chronic)}." if chronic else "أخبر الطبيب بكل أمراضك المزمنة قبل استعماله."}
    return {"ingredients": [n for n in names if n] or [summary["name"]], "fields": out, "safety": {g: text for g, text in safety.items() if excerpts[g]}}
