"""The chatbot pipeline: find the medicine in the approved catalogue first, then explain only what
its label says. Ambiguous or approximate matches are confirmed with the person before answering. With
a language model set, messages that name no medicine get a general reply, marked as such."""

import json
import re
from uuid import UUID

from fastapi import HTTPException, status
from psycopg import Connection

from ..config import get_settings
from . import arabic_leaflets, arabic_terms, catalogue, interactions, llm, palestine, translate
from .names import _filler, by_need, missing_in, normalize, target_of, terms_in_text

GROUP_PATTERNS = {
    "pregnancy": re.compile(r"pregnan|trimester|expecting a baby|breast[- ]?feed|nursing|حامل|الحمل|حمل|رضاعة|مرضع", re.I),
    "children": re.compile(r"\bchild|\bkids?\b|\bbaby\b|infant|toddler|\bson\b|daughter|\b([1-9]|1[01])[- ]?(years?|yrs?)[- ]old|"
                           r"طفل|أطفال|اطفال|ابني|ابنتي|رضيع", re.I),
    "older_adults": re.compile(r"elderly|older (adult|person|people|parent)|grand(ma|pa|mother|father)|"
                               r"\b([6-9]\d)[- ]?(years?|yrs?)[- ]old|مسن|كبار السن|كبير في السن|جدي|جدتي", re.I),
    "chronic": re.compile(r"diabet|kidney|renal|liver|hepat|heart|asthma|ulcer|blood pressure|hypertension|chronic|"
                          r"epilep|seizure|thyroid|alcohol|مزمن|سكري|السكر|كبد|كلى|كلية|قلب|ربو|ضغط|قرحة", re.I),
}

INTENT_PATTERNS = {
    "dose": re.compile(r"how (much|many|often)|\bdose|dosage|\bmg\b|maximum|max(imum)? per day|how long can|"
                       r"كم (حبة|مرة|ملغ)|جرعة|الجرعة", re.I),
    "side_effects": re.compile(r"side[- ]?effect|adverse|reaction|أعراض جانبية|آثار جانبية|الأعراض الجانبية|الآثار", re.I),
    "interactions": re.compile(r"interact|together with|\bwith (alcohol|another|other)|\bmix|combine|"
                               r"تداخل|مع دواء|مع الكحول", re.I),
    "alternatives": re.compile(r"alternativ|instead|substitut|out of stock|generic|replace|بديل|بدائل|غير متوفر", re.I),
    "warnings": re.compile(r"\bsafe|warning|danger|risk|avoid|can i (take|use|give)|آمن|تحذير|خطر|ممكن آخذ", re.I),
}

URGENT = re.compile(r"overdos|took too many|taken too many|swallowed (a|the|whole)|poison|can'?t breathe|"
                    r"unconscious|seizing|suicid|kill myself|end my life|جرعة زائدة|تسمم|بلع|انتحار|أقتل نفسي", re.I)
SELF_HARM = re.compile(r"suicid|kill myself|end my life|harm myself|انتحار|أقتل نفسي|أؤذي نفسي", re.I)

DISCLAIMER = {
    "en": "General information from the approved label, not medical advice. Confirm with your pharmacist or doctor.",
    "ar": "معلومات عامة من النشرة المعتمدة، وليست نصيحة طبية. تأكد دائمًا مع الصيدلي أو الطبيب.",
}

GENERAL_DISCLAIMER = {
    "en": "General information written by AI, not from an approved label and not medical advice. "
          "Confirm with your pharmacist or doctor.",
    "ar": "معلومات عامة كتبها الذكاء الاصطناعي، ليست من نشرة معتمدة وليست نصيحة طبية. تأكد دائمًا مع الصيدلي أو الطبيب.",
}
ARABIC = re.compile(r"[\u0600-\u06FF]")

_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9•])")

# Two-medicine questions ("Can I take Advil with Tylenol?", "هل آخذ بنادول مع بروفين؟")
PAIR = re.compile(r"\bwith\b|\band\b|together|\bplus\b|combin|interact|\bmix|\bمع\b|معه|معها|تداخل|معا|معًا|سوا", re.I)
PAIR_STRONG = re.compile(r"\bwith\b|together|interact|combin|\bmix|\bمع\b|معه|معها|تداخل|معا|معًا", re.I)
CONTEXT_REF = re.compile(r"\b(it|this|that|them|these|those)\b|هذا|هذه|معه|معها|نفسه", re.I)

_EN_QUOTE_NOTE = "(نص النشرة بالإنجليزية)"
_LEAFLET_NOTE = "(ملخص عربي مبسّط، لم يراجعه صيدلي بعد)"
_MT_NOTE = "(ترجمة آلية لنص النشرة الإنجليزي)"
SECTION_TITLES_AR = {
    "boxed_warning": "التحذير المؤطر", "contraindications": "موانع الاستعمال", "do_not_use": "لا تستخدمه",
    "drug_interactions": "التداخلات الدوائية", "warnings_and_cautions": "التحذيرات والاحتياطات",
    "warnings": "التحذيرات", "ask_doctor_or_pharmacist": "اسأل الطبيب أو الصيدلي قبل الاستخدام",
    "ask_doctor": "اسأل الطبيب قبل الاستخدام", "when_using": "أثناء الاستخدام", "stop_use": "أوقف الاستخدام واسأل الطبيب",
}
SEVERITY_AR = {"contraindicated": "ممنوع الجمع", "major": "شديد", "moderate": "متوسط", "minor": "خفيف"}


class _Quotes:
    """Collects quoted English label text in Arabic answers so it can be machine-translated in one
    call. Without a translation the plain Arabic summary of that section takes its place, and only a
    section without one stays English."""

    def __init__(self, active: bool):
        self.active = active
        self.items: list[str] = []
        self.arabic: list[str | None] = []

    def __call__(self, text: str | None, arabic: str | None = None) -> str | None:
        if not self.active or not text:
            return text
        self.items.append(text)
        self.arabic.append(arabic)
        return f"\x00{len(self.items) - 1}\x00"

    def render(self, conn: Connection, text: str) -> tuple[str, bool]:
        values, translated = self.items, False
        if self.items and translate.provider() != "none":
            try:
                values, translated = translate.translate_texts(conn, self.items, "ar"), True
            except translate.TranslationUnavailable:
                pass
        summarised = not translated and any(self.arabic)
        if summarised:
            values = [plain or english for plain, english in zip(self.arabic, self.items)]
        out = re.sub(r"\x00(\d+)\x00", lambda m: values[int(m.group(1))], text)
        note = _MT_NOTE if translated else _LEAFLET_NOTE if summarised else _EN_QUOTE_NOTE
        if summarised:
            out = out.replace("هذا ما تقوله النشرة المعتمدة", "معلومات من نشرات مادته الفعالة")
        return out.replace(_EN_QUOTE_NOTE, note), translated


def detect(text: str) -> tuple[list[str], list[str]]:
    groups = [g for g, p in GROUP_PATTERNS.items() if p.search(text)]
    intents = [i for i, p in INTENT_PATTERNS.items() if p.search(text)]
    return groups, intents


def _first_sentences(text: str | None, count: int = 2, limit: int = 420) -> str | None:
    if not text:
        return None
    parts = _SENTENCE.split(text.replace("\n\n", " "))
    out = " ".join(parts[:count]).strip()
    return out if len(out) <= limit else out[:limit].rsplit(" ", 1)[0] + "…"


def _urgent_answer(text: str, language: str) -> dict:
    self_harm = bool(SELF_HARM.search(text))
    if language == "ar":
        body = ("قد تكون هذه حالة طارئة. اتصل برقم الطوارئ المحلي الآن أو توجّه إلى أقرب قسم طوارئ. "
                "إذا كنت تفكر في إيذاء نفسك، اطلب المساعدة فورًا من شخص قريب منك أو من خدمات الطوارئ.")
    else:
        body = ("This may be an emergency. Call your local emergency number now or go to the nearest emergency "
                "department. In the US, Poison Help is 1-800-222-1222.")
        if self_harm:
            body += (" If you are thinking about harming yourself, please reach out right now: call your local "
                     "emergency number, or in the US call or text 988.")
    return {"status": "urgent", "text": body, "mode": "safety", "confidence": "high"}


def _resolve(conn: Connection, message: str, medicine_id: UUID | None,
             context_medicine_id: UUID | None) -> tuple[dict | None, dict]:
    """Returns (medicine row or None, resolution info)."""
    if medicine_id:
        row = catalogue.get_medicine(conn, medicine_id)
        if row is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Medicine not found in the approved catalogue")
        return row, {"how": "selected", "confidence": "high"}

    candidates = catalogue.resolve_in_text(conn, message)
    strong = [c for c in candidates if c["match_kind"] != "similar_name"]
    if strong:
        best_kind = strong[0]["match_kind"]
        best = [c for c in strong if c["match_kind"] == best_kind]
        if len(best) == 1:
            confidence = "high" if best_kind in ("exact_name", "normalized_name") else "medium"
            return catalogue.get_medicine(conn, best[0]["medicine_id"]), {"how": best_kind, "confidence": confidence}
        return None, {"how": "ambiguous", "candidates": best[:6]}
    if context_medicine_id:
        row = catalogue.get_medicine(conn, context_medicine_id)
        if row is not None:
            return row, {"how": "context", "confidence": "medium"}
    if candidates:
        return None, {"how": "approximate", "candidates": candidates[:6]}
    return None, {"how": "none"}


def _build_context(row: dict, summary: dict, groups: list[str], intents: list[str],
                   alternatives: list[dict]) -> list[dict]:
    """Numbered label excerpts the answer may use."""
    sources: list[dict] = []

    def add(section: str, text: str | None, limit: int = 1400):
        if text:
            sources.append({"n": len(sources) + 1, "section": section,
                            "title": catalogue.SECTION_TITLES.get(section, section.replace("_", " ").capitalize()),
                            "text": text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + "…"})

    sections = row["sections"]
    add("indications_and_usage" if "indications_and_usage" in sections else "purpose", summary["uses"])
    if "dose" in intents:
        add("dosage_forms_and_strengths" if "dosage_forms_and_strengths" in sections else "active_ingredient",
            summary["dosage_forms"])
    if "side_effects" in intents:
        add("adverse_reactions", summary["side_effects"])
    if "interactions" in intents:
        add("drug_interactions", summary["interactions"])
    for group in groups:
        for excerpt in summary["safety"][group]["excerpts"][:3]:
            add(excerpt["section"], excerpt["text"], 600)
    if summary["has_boxed_warning"]:
        add("boxed_warning", catalogue.section_text(sections, "boxed_warning"), 900)
    if "warnings" in intents or not groups:
        add("contraindications" if "contraindications" in sections else "do_not_use", summary["contraindications"], 900)
        if not summary["has_boxed_warning"]:
            add("warnings_and_cautions" if "warnings_and_cautions" in sections else "warnings", summary["warnings"], 900)
    if "alternatives" in intents and alternatives:
        names = ", ".join(sorted({a["name"] for a in alternatives if a["name"]}))[:600]
        sources.append({"n": len(sources) + 1, "section": "same_ingredient_products",
                        "title": "Approved products with the same ingredients (not verified substitutes)",
                        "text": names})
    return sources


# Left out of the model's context: the assistant never tells a person how much to take
_NOT_FOR_MODEL = {"dosage_and_administration"}
_CONTEXT_CHARS = 14000


def _whole_label(row: dict, sources: list[dict]) -> list[dict]:
    """The sources that fit the question first, then the rest of the label, so the model can answer
    questions the intent patterns do not know."""
    out = list(sources)
    used, size = {s["section"] for s in out}, sum(len(s["text"]) for s in out)
    ordered = [k for k in catalogue.SECTION_TITLES if k in row["sections"]]
    for section in ordered + [k for k in row["sections"] if k not in ordered]:
        if section in used or section in _NOT_FOR_MODEL:
            continue
        text = catalogue.section_text(row["sections"], section)
        if not text:
            continue
        text = text if len(text) <= 1800 else text[:1800].rsplit(" ", 1)[0] + "…"
        if size + len(text) > _CONTEXT_CHARS:
            continue
        size += len(text)
        out.append({"n": len(out) + 1, "section": section, "text": text,
                    "title": catalogue.SECTION_TITLES.get(section, section.replace("_", " ").capitalize())})
    return out


def _only_cited(text: str, sources: list[dict]) -> tuple[str, list[dict]]:
    """Keeps the sources the answer cites, renumbered from 1 in the order they appear. A citation of
    something that was not in the context is removed."""
    text = re.sub(r"\[(\d+(?:\s*[,،]\s*\d+)+)\]", lambda m: "".join(f"[{n}]" for n in re.findall(r"\d+", m.group(1))), text)
    by_n, order = {s["n"]: s for s in sources}, []
    for n in map(int, re.findall(r"\[(\d+)\]", text)):
        if n in by_n and n not in order:
            order.append(n)
    text = re.sub(r"\s?\[(\d+)\]", lambda m: f" [{order.index(int(m.group(1))) + 1}]" if int(m.group(1)) in order else "", text)
    return text, [{**by_n[n], "n": i + 1} for i, n in enumerate(order)]


def _fallback_answer(conn: Connection, summary: dict, sources: list[dict], groups: list[str], intents: list[str],
                     language: str) -> tuple[str, bool]:
    """A deterministic answer quoting the approved label, used without a language model. Returns
    (text, translated)."""
    by_section = {s["section"]: s for s in sources}
    name = summary["name"] or "This medicine"
    generic = summary["generic_name"]
    lines: list[str] = []
    ar = language == "ar"
    q = _Quotes(ar)
    leaflet = (arabic_leaflets.for_label(summary) if ar else None) or {"fields": {}, "safety": {}}
    plain = leaflet["fields"].get

    def cite(section: str) -> str:
        return f" [{by_section[section]['n']}]" if section in by_section else ""

    if ar:
        lines.append(f"{name}" + (f" ({generic})" if generic and generic.lower() != name.lower() else "")
                     + ": هذا ما تقوله النشرة المعتمدة " + _EN_QUOTE_NOTE + ".")
    else:
        lines.append(f"{name}" + (f" ({generic})" if generic and generic.lower() != name.lower() else "")
                     + ", from its approved label:")

    uses_section = "indications_and_usage" if "indications_and_usage" in by_section else "purpose"
    uses = _first_sentences(summary["uses"])
    if uses:
        lines.append(("الاستخدامات: " if ar else "Uses: ") + q(uses, plain("uses")) + cite(uses_section))

    group_titles = {
        "en": {"pregnancy": "Pregnancy", "children": "Children", "older_adults": "Older adults",
               "chronic": "Long-term conditions"},
        "ar": {"pregnancy": "الحمل", "children": "الأطفال", "older_adults": "كبار السن", "chronic": "الأمراض المزمنة"},
    }["ar" if ar else "en"]
    for group in groups:
        excerpts = summary["safety"][group]["excerpts"]
        if excerpts:
            first = excerpts[0]
            n = next((s["n"] for s in sources if s["text"] == first["text"]), None)
            lines.append(f"{group_titles[group]}: {q(first['text'], leaflet['safety'].get(group))}" + (f" [{n}]" if n else ""))
        else:
            lines.append(f"{group_titles[group]}: " + (
                "لا تذكر النشرة المعتمدة معلومات خاصة بهذه الحالة. اسأل الصيدلي قبل الاستخدام." if ar else
                "The approved label has no specific information for this situation. Ask a pharmacist before use."))

    if "dose" in intents:
        forms_section = "dosage_forms_and_strengths" if "dosage_forms_and_strengths" in by_section else "active_ingredient"
        forms = _first_sentences(summary["dosage_forms"], 1)
        lines.append(("لا أستطيع تحديد جرعة شخصية. اتبع النشرة واسأل الصيدلي عن الكمية المناسبة لك."
                      if ar else "I can't give a personal dose. Follow your leaflet and ask your pharmacist how much is right for you.")
                     + ((" " + ("الأشكال والتراكيز في النشرة: " if ar else "The label lists: ") + q(forms, plain("dosage_forms")) + cite(forms_section))
                        if forms else ""))
    if "side_effects" in intents:
        text = _first_sentences(summary["side_effects"], 2)
        lines.append(("الآثار الجانبية: " if ar else "Side effects: ") + (q(text, plain("side_effects")) + cite("adverse_reactions") if text else (
            "غير متوفرة في النشرة المعتمدة." if ar else "not listed in the approved label.")))
    if "interactions" in intents:
        text = _first_sentences(summary["interactions"], 2)
        lines.append(("التداخلات الدوائية: " if ar else "Drug interactions: ") + (q(text, plain("interactions")) + cite("drug_interactions") if text else (
            "غير متوفرة في النشرة المعتمدة." if ar else "not listed in the approved label.")))
    if "alternatives" in intents:
        if "same_ingredient_products" in by_section:
            lines.append(("منتجات معتمدة بنفس المادة الفعالة (ليست بدائل موثقة، اسأل الصيدلي): " if ar else
                          "Approved products with the same ingredients (not verified substitutes, ask a pharmacist): ")
                         + by_section["same_ingredient_products"]["text"] + cite("same_ingredient_products"))
        else:
            lines.append("لا توجد بدائل معتمدة لهذا الدواء في القاعدة." if ar else
                         "No approved alternatives are recorded for this medicine.")
    if "warnings" in intents or not groups:
        text = _first_sentences(summary["contraindications"], 1)
        section = "contraindications" if "contraindications" in by_section else "do_not_use"
        if text:
            lines.append(("لا تستخدمه إذا: " if ar else "Do not use: ") + q(text, plain("contraindications")) + cite(section))
    if summary["has_boxed_warning"]:
        lines.append(("لهذا الدواء تحذير مؤطر (أعلى مستوى تحذير)." if ar else
                      "This medicine carries a boxed warning, the label's most serious warning.") + cite("boxed_warning"))
    lines.append(DISCLAIMER["ar" if ar else "en"])
    return q.render(conn, "\n\n".join(lines))


def _pair_plan(conn: Connection, message: str, medicine_id: UUID | None, with_medicine_id: UUID | None,
               context_medicine_id: UUID | None) -> dict | None:
    """None unless the question is about two medicines. Then either a check of two identified
    medicines, or the next name the person must pick a product for."""
    if not (with_medicine_id or PAIR.search(message)):
        return None
    known = [i for i in (with_medicine_id, medicine_id) if i]
    groups = catalogue.resolve_groups(conn, message)
    remaining = [g for g in groups if not any(c["medicine_id"] in known for c in g["candidates"])]
    if len(known) + len(remaining) < 2:
        refers_back = (context_medicine_id and context_medicine_id not in known and PAIR_STRONG.search(message)
                       and CONTEXT_REF.search(message)
                       and not any(c["medicine_id"] == context_medicine_id for g in remaining for c in g["candidates"]))
        if len(known) + len(remaining) == 1 and refers_back:
            known.insert(0, context_medicine_id)
        else:
            return None
    for group in list(remaining):
        if len(known) >= 2:
            break
        if len(group["candidates"]) == 1:
            known.append(group["candidates"][0]["medicine_id"])
            remaining.remove(group)
    if len(known) >= 2:
        return {"plan": "check", "first": known[0], "second": known[1], "more": len(known) + len(remaining) > 2}
    return {"plan": "select", "group": remaining[0], "known": known[0] if known else None}


def _interaction_answer(conn: Connection, base: dict, plan: dict, message: str, language: str,
                        history: list[dict]) -> dict:
    check = interactions.check(conn, plan["first"], plan["second"])
    a, b = check["first"], check["second"]
    ar = language == "ar"
    sources: list[dict] = []

    def add(section: str, title: str, text: str, brief: dict) -> int:
        sources.append({"n": len(sources) + 1, "section": section, "title": title, "text": text,
                        "label_id": brief["label_id"], "source_url": brief["source_url"],
                        "effective_date": brief["effective_date"]})
        return len(sources)

    reviewed_refs = [(r, add("reviewed_interaction", "Pharmacist-reviewed interaction",
                             f"{r['severity'] or 'unrated'}: {r['summary']}", a)) for r in check["reviewed"]]
    mention_refs = [(m, add(m["section"], f"{m['medicine_name']}: {m['title']}", m["text"],
                            a if m["label_of"] == "first" else b)) for m in check["mentions"][:6]]

    mode, translated = "llm", False
    try:
        facts = [f"Medicines compared: {a['name']} (ingredients: {', '.join(a['ingredients']) or 'not stated'}) and "
                 f"{b['name']} (ingredients: {', '.join(b['ingredients']) or 'not stated'})."]
        if check["duplicate_ingredients"]:
            facts.append("Both contain: " + ", ".join(check["duplicate_ingredients"]) + ".")
        if check["status"] == "none_found":
            facts.append("Neither label mentions the other medicine, its ingredient or its drug class. Say so, and say "
                         "that this does not prove they are safe together.")
        context = "\n".join(facts) + "\n\n" + "\n\n".join(f"[{s['n']}] {s['title']}:\n{s['text']}" for s in sources)
        text = llm.generate(language, context, history, message)
    except llm.LLMUnavailable:
        mode = "label_excerpt"
        q = _Quotes(ar)
        if ar:
            lines = [f"قارنت النشرات المعتمدة لـ {a['name']} و{b['name']} " + _EN_QUOTE_NOTE + "."]
            for r, n in reviewed_refs:
                lines.append(f"تداخل راجعه صيدلي ({SEVERITY_AR.get(r['severity'], 'غير مصنف')}): {q(r['summary'])} [{n}]")
            if check["duplicate_ingredients"]:
                lines.append("كلاهما يحتوي على " + "، ".join(check["duplicate_ingredients"]) + ". تناولهما معًا يعني كمية "
                             "إضافية من المادة نفسها، وقد يتجاوز ذلك الحد المذكور في النشرة.")
            for m, n in mention_refs[:4]:
                lines.append(f"نشرة {m['medicine_name']}، {SECTION_TITLES_AR.get(m['section'], m['title'])}: «{q(m['text'])}» [{n}]")
            if check["status"] == "none_found":
                lines.append("لا تذكر أي من النشرتين الدواء الآخر أو مادته الفعالة أو فئته الدوائية. هذا لا يعني أنهما آمنان معًا.")
            lines.append("اسأل الصيدلي قبل تناولهما معًا.")
            if plan["more"]:
                lines.append("سؤالك يذكر أكثر من دواءين، فقارنت أول دواءين فقط. اسأل عن البقية بشكل منفصل.")
        else:
            lines = [f"I compared the approved labels of {a['name']} and {b['name']}."]
            for r, n in reviewed_refs:
                lines.append(f"Pharmacist-reviewed interaction ({r['severity'] or 'unrated'}): {r['summary']} [{n}]")
            if check["duplicate_ingredients"]:
                lines.append("Both contain " + ", ".join(check["duplicate_ingredients"]) + ". Taking them together adds up "
                             "the same ingredient, which can go over the label's limit.")
            for m, n in mention_refs[:4]:
                lines.append(f"{m['medicine_name']} label, {m['title'].lower()}: “{m['text']}” [{n}]")
            if check["status"] == "none_found":
                lines.append("Neither label mentions the other medicine, its ingredient or its drug class. That does not "
                             "prove they are safe together.")
            lines.append("Ask your pharmacist before taking them together.")
            if plan["more"]:
                lines.append("Your question names more than two medicines, so I compared the first two. Ask about the "
                             "others separately.")
        lines.append(DISCLAIMER["ar" if ar else "en"])
        text, translated = q.render(conn, "\n\n".join(lines))

    follow = ([f"ما الآثار الجانبية لـ {a['name']}؟", f"ما الآثار الجانبية لـ {b['name']}؟"] if ar else
              [f"What are the side effects of {a['name']}?", f"What are the side effects of {b['name']}?"])
    return {**base, "status": "answered", "text": text, "mode": mode, "confidence": "high", "medicine": a,
            "sources": sources, "interaction": check, "follow_up": follow, "translated": translated,
            "ai_busy": mode == "label_excerpt" and get_settings().llm_enabled}


def _candidate_view(conn: Connection, candidates: list[dict]) -> list[dict]:
    out = []
    for c in candidates:
        row = catalogue.get_medicine(conn, c["medicine_id"])
        if row is not None:
            out.append({**catalogue.brief(row), "matched_name": c["matched_name"], "match_kind": c["match_kind"]})
    return out


AVAILABLE = re.compile(r"متوفر|متوفرة|مسجل|مسجلة|(موجود|موجودة|بنباع|يباع|تباع) (في|ب)?\s*فلسطين|(مين|من) (ب?يصنع|بصنع|الشركة|شركة)|شو شركة|أي شركة|اي شركة|الشركة المصنعة|"
                       r"(صناعة|منتج|انتاج|إنتاج|دواء) محلي|available in palestine|sold in palestine|registered|who makes|which company|manufacturer|local (brand|product)", re.I)
_AVAILABLE_FILLER = frozenset("""متوفر متوفرة مسجل مسجلة موجود موجودة بنباع يباع تباع فلسطين بفلسطين في مين من يصنع بيصنع بصنع يصنعه بصنعه الشركة شركة شو أي اي المصنعة صناعة منتج
انتاج إنتاج محلي محلية هل هو هي دواء الدواء عندنا عنا بالضفة غزة وزارة الصحة كم ما
is are the a an in palestine available sold registered who makes which company manufacturer of local brand brands product products medicine there any do you have""".split())
PALESTINE_DISCLAIMER = {
    "en": "From Palestinian sources: the national formulary (2013), the companies' own leaflets and Ministry of Health lists. The facts were sorted by software and no pharmacist has reviewed them yet. Not medical advice.",
    "ar": "من مصادر فلسطينية: دليل الأدوية الوطني (2013) ونشرات الشركات نفسها وقوائم وزارة الصحة. رُتبت المعلومات آليًا ولم يراجعها صيدلي بعد. وليست نصيحة طبية.",
}


US_BASIS_DISCLAIMER = {
    "en": "From the US label of the same ingredient. The strength and advice for the product sold here can differ. Sorted by software, not reviewed by a pharmacist yet. Not medical advice.",
    "ar": "من النشرة الأمريكية للمادة الفعالة نفسها، وقد يختلف التركيز والإرشادات للمنتج الموجود عندنا. رُتبت المعلومات آليًا ولم يراجعها صيدلي بعد. وليست نصيحة طبية.",
}


def _product_lines(rows: list[dict], ar: bool) -> str:
    """One line for each trade name, with its forms and maker."""
    lines: dict[str, dict] = {}
    for r in rows:
        line = lines.setdefault(re.split(r"[\s\d]", r["name"])[0].upper() or r["name"], {"forms": [], "maker": None, "agent": None})
        form = r["form_ar"] if ar else r["form"]
        if form and form not in line["forms"]:
            line["forms"].append(form)
        line["maker"] = line["maker"] or (r["company_ar"] if ar else None) or r["company"]
        line["agent"] = line["agent"] or r["agent"]
    out = []
    for name, line in list(lines.items())[:8]:             # isolates keep the English names in one piece inside Arabic text
        maker = line["maker"] or line["agent"] and f"{'وكيله هنا' if ar else 'sold here by'} {line['agent']}"
        forms = ("، " if ar else ", ").join(line["forms"])
        out.append(f"• \u2068{name}\u2069" + (f": {forms}" if forms else "") + (f" (\u2068{maker}\u2069)" if maker else ""))
    return "\n".join(out)


def _available_answer(conn: Connection, base: dict, message: str, ar: bool) -> dict | None:
    """Whether a named medicine is among the products the Ministry of Health lists, and who makes it."""
    words = re.findall(r"[A-Za-z][A-Za-z0-9\-]*|[ء-ي]+|\d+", message)
    name = " ".join(w for w in words if w.lower() not in _AVAILABLE_FILLER)
    if len(name) < 3:
        return None
    found = palestine.find(conn, name, target_of(conn, name), 40)
    if not found["matched"]:
        return None
    rows = found["products"]
    if found["named"] and not (rows[0]["ingredient_key"] or "").startswith(rows[0]["name"].split()[0].lower()):
        rows = rows[:found["named"]]                       # a brand was asked about, not an ingredient
    if not rows:
        text = (f"لم نجد «{name}» بين المنتجات في قوائم وزارة الصحة الفلسطينية التي قرأناها. اسأل الصيدلي إن كان متوفرًا." if ar else
                f"We did not find “{name}” among the products on the Palestinian Ministry of Health lists we read. Ask a pharmacist whether it is available.")
    else:
        read_on = next(s["read_on"] for s in found["sources"] if s["source"].startswith("moh-") and s["source"] != "moh-essential")
        text = (f"منتجات «{name}» في قوائم وزارة الصحة الفلسطينية كما قُرئت في {read_on}:\n{_product_lines(rows, ar)}\n"
                "وجود الدواء في القائمة لا يعني أنه موجود في كل صيدلية." if ar else
                f"Products for “{name}” on the Palestinian Ministry of Health lists, read on {read_on}:\n{_product_lines(rows, ar)}\n"
                "A listed medicine is not always in stock at every pharmacy.")
    return {**base, "status": "answered", "mode": "palestine", "confidence": "high", "text": text, "disclaimer": PALESTINE_DISCLAIMER["ar" if ar else "en"]}


RECALLED = re.compile(r"(?<![ء-ي])(انسحب|سحب|سحبت|سحبوا|مسحوب|تشغيلة|تشغيله|تشغيلات|مزيف|مزيفة|مغشوش|مغشوشة|تعميم|تعاميم)|\b(recall(ed|s)?|withdrawn|batch(es)?|fake|counterfeit|falsified)\b", re.I)
_RECALLED_FILLER = _AVAILABLE_FILLER | frozenset("""انسحب انسحبت السحب سحب سحبت سحبوا مسحوب مسحوبة المسحوب تشغيلة تشغيله التشغيلة تشغيلات مزيف مزيفة مغشوش مغشوشة تعميم تعاميم تم صار على عن رقم السوق من شي اشي عبوات عبوة علبة
was were has have been being recall recalled recalls withdrawn batch batches fake counterfeit falsified on about number numbers market from box pack packs any""".split())


def notice_line(n: dict, ar: bool) -> str:
    """One letter of the ministry in a sentence, with its batch numbers and address."""
    subject, day = f"\u2068{n['subject_ar'] if ar else n['subject']}\u2069", n["published"].isoformat()
    what = {"recall": ("سحبت وزارة الصحة " + ("كل تشغيلات" if n["every_batch"] else "تشغيلة من"), "The ministry recalled " + ("every batch of" if n["every_batch"] else "a batch of")),
            "safety": ("أرسلت وزارة الصحة تعميم سلامة عن", "The ministry sent a safety letter about"),
            "fake": ("حذّرت وزارة الصحة من عبوات مزيفة من", "The ministry warned about fake packs of"),
            "unsafe": ("حذّرت وزارة الصحة من منتج غير مسجل اسمه", "The ministry warned against an unregistered product,")}[n["kind"]][0 if ar else 1]
    numbers = ("، " if ar else ", ").join(f"\u2068{b}\u2069" for b in n["batches"])
    if n["kind"] == "recall" and not n["every_batch"]:
        numbers = f"{'رقم التشغيلة' if ar else 'batch number'} {numbers}" if numbers else "أرقام التشغيلات في الكتاب" if ar else "the batch numbers are in the letter"
    return f"• {what} {subject} ({day}{('، ' if ar else ', ') + numbers if numbers else ''}): {n['url']}"


def _recall_answer(conn: Connection, base: dict, message: str, ar: bool, asked: bool = True) -> dict | None:
    """Whether the ministry recalled a named medicine or warned about it. When nobody asked about a recall, only
    what it wrote about a product named in the question."""
    words = re.findall(r"[A-Za-z][A-Za-z0-9\-]*|[ء-ي]+|\d+", message)
    name = " ".join(w for w in words if w.lower() not in _RECALLED_FILLER and normalize(w) not in _filler())
    name = name if asked else palestine.noticed_in_text(conn, message) or ""
    if len(name) < 3:
        return None
    found = palestine.find(conn, name, target_of(conn, name), 1)
    own = [n for n in found["notices"] if n["about"] == "name"]
    others = [n for n in found["notices"] if n["about"] != "name" and n["kind"] == "recall"]
    if not own and (not asked or not others and not found["matched"]):
        return None
    lines = [notice_line(n, ar) for n in own[:5]]
    if not own:
        lines = [f"لم نجد سحبًا أو تحذيرًا باسم «{name}» في تعاميم وزارة الصحة التي قرأناها (من 2017 إلى أيار 2025)." if ar else
                 f"We found no recall or warning named “{name}” in the ministry's letters we read (2017 to May 2025)."]
    if others:
        lines += ["منتجات أخرى فيها المادة نفسها:" if ar else "Other products with the same ingredient:", *(notice_line(n, ar) for n in others[:3])]
    if any(n["kind"] == "unsafe" for n in own):
        lines.append("هذا المنتج غير مسجل كدواء عندنا. لا تتناوله، وأخبر طبيبك إذا كنت تناولته." if ar else "It is not registered as a medicine here. Do not take it, and tell your doctor if you did.")
    else:
        lines.append("قارن رقم التشغيلة برقم علبتك، واسأل الصيدلي عن أي تعميم أحدث." if ar else "Compare the batch number with your box, and ask your pharmacist about newer letters.")
    return {**base, "status": "answered", "mode": "palestine", "confidence": "high", "text": "\n".join(lines),
            "disclaimer": "من تعاميم الإدارة العامة للصيدلة في وزارة الصحة الفلسطينية كما قُرئت في 2026-12-30. وليست نصيحة طبية." if ar else
                          "From the letters of the Palestinian Ministry of Health's pharmacy department, read on 2026-12-30. Not medical advice."}


def _formulary_answer(conn: Connection, base: dict, message: str, ar: bool, groups: list[str], intents: list[str]) -> dict | None:
    """A medicine without a label here, explained from the Palestinian national formulary, or from the leaflets
    and register for one the formulary does not have."""
    key, brand = palestine.key_in_text(conn, message)
    info = palestine.medicine(conn, key)
    if info is None:
        return None
    label, comma = ("name_ar", "، ") if ar else ("name", ", ")

    def line(title_ar: str, title_en: str, facts: list[dict], limit: int = 8) -> str | None:
        if not facts:
            return None
        pages = sorted({p for f in facts[:limit] for p in f.get("pages", [])})
        where = f" (ص {'، '.join(map(str, pages))})" if ar else f" (p. {', '.join(map(str, pages))})"
        return f"• {title_ar if ar else title_en}: {comma.join(f[label] for f in facts[:limit])}{where if pages else ''}"

    uses = line("يُستعمل في", "Used for", info["uses"])
    avoid = line("موانع الاستعمال", "Do not use with", info["avoid"])
    careful = line("احتياطات", "Take care with", info["cautions"])
    feeding = info["breastfeeding"] and f"• {'الرضاعة' if ar else 'Breastfeeding'}: {info['breastfeeding'][label]}"
    parts = []
    if "pregnancy" in groups:
        warned = next((f for f in info["avoid"] + info["cautions"] if f["name"] == "Pregnancy"), None)
        if warned:
            page = f" ({'ص' if ar else 'p.'} {warned['pages'][0]})" if warned.get("pages") else ""
            who = ("الدليل يذكره", "the formulary names it among its warnings") if info["basis"] == "formulary" else ("النشرة تذكره", "the leaflet names it among its warnings")
            parts.append(f"• {f'الحمل: {who[0]} ضمن التحذيرات' if ar else f'Pregnancy: {who[1]}'}{page}")
        if info["pregnancy_category"]:
            parts.append(f"• {'فئة الحمل في الدليل (التصنيف الأمريكي القديم)' if ar else 'Pregnancy category in the formulary (the old US letters)'}: {info['pregnancy_category']}")
        parts += [feeding]
        parts.append("لا تأخذي أي دواء أثناء الحمل أو الرضاعة قبل سؤال الطبيب." if ar else "Ask your doctor before taking any medicine while pregnant or breastfeeding.")
    if "side_effects" in intents:
        parts.append(line("آثاره الجانبية المحتملة", "Possible side effects", info["side_effects"], 12))
    if "interactions" in intents:
        parts.append(line("قد يتداخل مع", "May interact with", info["interactions"], 14))
    if "warnings" in intents and "pregnancy" not in groups or {"children", "older_adults", "chronic"} & set(groups):
        parts += [avoid, careful]
    if not any(parts):
        parts = [uses, avoid, line("آثاره الجانبية المحتملة", "Possible side effects", info["side_effects"], 6)]
    if "dose" in intents:
        parts.append("لا نعرض الجرعات. اتبع ما كتبه الطبيب أو الصيدلي لك." if ar else "We do not show doses. Follow what your doctor or pharmacist wrote for you.")
    title = (f"{info['name_ar']} (\u2068{info['name']}\u2069)" if ar else info["name"][:1].upper() + info["name"][1:])
    if brand:
        title = f"\u2068{brand}\u2069، ومادته الفعالة {title}" if ar else f"{brand}, with the active ingredient {info['name']}"
    if info["basis"] == "register":
        parts = [uses, *(p for p in parts if p and p != uses),
                 "لا توجد لدينا نشرة لهذا الدواء تذكر آثاره وموانعه. اسأل الصيدلي أو اقرأ النشرة داخل العلبة." if ar else
                 "We have no leaflet for it that gives its side effects and warnings. Ask a pharmacist, or read the leaflet in the box."]
        title += "، من سجل الأدوية في وزارة الصحة الفلسطينية:" if ar else ", from the Palestinian Ministry of Health register:"
    elif info["basis"] == "leaflet":
        own = palestine.leaflets(conn, key, [brand] if brand else [])
        named = ("، " if ar else ", ").join(f"\u2068{r['name']}\u2069" for r in own[:3])
        title += f"، من نشرات منتجات فلسطينية فيها المادة نفسها ({named}):" if ar else f", from the leaflets of products here with the same ingredient ({named}):"
        parts.append(f"نشرة \u2068{own[0]['name']}\u2069 على موقع الشركة: {own[0]['url']}" if ar else f"The leaflet of {own[0]['name']} on the company's site: {own[0]['url']}")
    elif info["basis"] == "us_label":
        title += "، من النشرة الأمريكية للمادة نفسها لأننا لم نجدها في مصدر فلسطيني:" if ar else ", from the US label of the same ingredient, as no Palestinian source here covers it:"
        parts.append(f"النشرة الأمريكية: {info['us_label_url']}" if ar else f"The US label: {info['us_label_url']}")
    else:
        title += "، من دليل الأدوية الوطني الفلسطيني:" if ar else ", from the Palestinian national formulary:"
    if strict := palestine.controlled(conn, key, brand or ""):
        parts.append(f"• دواء {'خطر' if strict['level'] == 'narcotic' else 'مراقب'}: لا يُصرف إلا بالوصفة الطبية الموحدة من وزارة الصحة." if ar else
                     "• A controlled medicine: it is given only with the ministry's unified prescription.")
    parts += [notice_line(n, ar) for n in palestine.notices(conn, key, brand or "", palestine.by_name(conn, brand)[0] if brand else []) if n["now"]][:2]
    return {**base, "status": "answered", "mode": "palestine", "confidence": "medium", "text": "\n".join([title, *(p for p in parts if p)]),
            "disclaimer": (US_BASIS_DISCLAIMER if info["basis"] == "us_label" else PALESTINE_DISCLAIMER)["ar" if ar else "en"]}


def answer(conn: Connection, *, message: str, language: str, medicine_id: UUID | None,
           context_medicine_id: UUID | None, history: list[dict], with_medicine_id: UUID | None = None) -> dict:
    if ARABIC.search(message):   # reply in the language the person wrote, whatever the page is set to
        language = "ar"
    groups, intents = detect(message)
    base = {"detected": {"groups": groups, "intents": intents}, "medicine": None, "candidates": [],
            "warnings": [], "sources": [], "follow_up": [], "disclaimer": DISCLAIMER[language]}

    if URGENT.search(message):
        return {**base, **_urgent_answer(message, language)}

    ar = language == "ar"
    if RECALLED.search(message):
        recalled = _recall_answer(conn, base, message, ar)
        if recalled:
            return recalled
    if AVAILABLE.search(message):
        available = _available_answer(conn, base, message, ar)
        if available:
            return available
    plan = _pair_plan(conn, message, medicine_id, with_medicine_id, context_medicine_id)
    if plan and plan["plan"] == "check":
        return _interaction_answer(conn, base, plan, message, language, history)
    if plan:
        group = plan["group"]
        other = catalogue.get_medicine(conn, plan["known"]) if plan["known"] else None
        other_name = catalogue.brief(other)["name"] if other else None
        typed = group["alias"] or group["term"]
        if ar:
            text = (f"وجدت أكثر من منتج باسم «{typed}». اختر المنتج الموجود على علبتك"
                    + (f" وسأتحقق منه مع {other_name}." if other_name else "، ثم أكمل مع الدواء الآخر."))
        else:
            text = (f"Several products match “{typed}”. Pick the one on your pack"
                    + (f" and I'll check it with {other_name}." if other_name else ", then I'll check the other medicine."))
        return {**base, "status": "needs_selection", "text": text, "mode": "clarification", "confidence": "medium",
                "candidates": _candidate_view(conn, group["candidates"]), "pair_medicine_id": plan["known"]}

    row, resolution = _resolve(conn, message, medicine_id, context_medicine_id)
    if row is None:
        how = resolution["how"]
        candidates = _candidate_view(conn, resolution.get("candidates", []))
        if how == "ambiguous":
            text = ("وجدت أكثر من منتج بهذا الاسم. اختر المنتج الموجود على علبتك حتى أشرح نشرته." if ar else
                    "I found more than one product with that name. Pick the one on your pack and I'll explain its label.")
            brand = next((t for t in terms_in_text(conn, message) if t["kind"] == "regional_brand"), None)
            if brand:   # say what the name was read as: a brand sold here, or a misspelling of one
                text = (f"«{brand['alias']}» غير موجود في القائمة الأمريكية. هذه منتجات بنفس المادة الفعالة "
                        f"({brand['target']}). تأكد من المادة الفعالة على علبتك، ثم اختر منتجًا لأشرح نشرته." if ar else
                        f"“{brand['alias'].title()}” is not in the US catalogue. These products have the same active "
                        f"ingredient ({brand['target']}). Check the active ingredient on your pack, then pick one and "
                        "I'll explain its label.")
            return {**base, "status": "needs_selection", "text": text, "mode": "clarification",
                    "confidence": "medium", "candidates": candidates}
        if how == "approximate":
            names = ", ".join(dict.fromkeys(c["name"] for c in candidates[:3] if c["name"]))
            text = (f"لم أجد تطابقًا دقيقًا. هل تقصد: {names}؟ اختر المنتج الصحيح." if ar else
                    f"I couldn't find an exact match. Did you mean: {names}? Pick the right product to continue.")
            return {**base, "status": "needs_confirmation", "text": text, "mode": "clarification",
                    "confidence": "low", "candidates": candidates}
        formulary = _formulary_answer(conn, base, message, ar, groups, intents)
        if formulary or (formulary := _recall_answer(conn, base, message, ar, asked=False)):
            return formulary
        if get_settings().llm_enabled:
            try:
                return {**base, "status": "answered", "mode": "general", "confidence": "low",
                        "disclaimer": GENERAL_DISCLAIMER[language],
                        "text": llm.converse(language, history, message)}
            except llm.LLMUnavailable:
                known = _known_request(conn, base, message, ar)
                if known:
                    return {**known, "ai_busy": True}
                text = ("نموذج الذكاء الاصطناعي مشغول الآن. حاول مرة أخرى بعد قليل، أو اكتب اسم الدواء كما هو على العلبة لأعرض "
                        "نشرته." if ar else
                        "The AI model is busy right now. Try again in a moment, or type a medicine name as written on the "
                        "pack to see its label.")
                return {**base, "status": "no_match", "text": text, "mode": "clarification", "confidence": "low",
                        "ai_busy": True}
        known = _known_request(conn, base, message, ar)
        if known:
            return known
        text = ("لم أجد دواءً معتمدًا في سؤالك. اكتب الاسم التجاري أو المادة الفعالة كما هي على العلبة، أو استخدم البحث." if ar else
                "I couldn't find an approved medicine in your question. Type the brand name or active ingredient "
                "as written on the pack, or use the medicine search.")
        return {**base, "status": "no_match", "text": text, "mode": "clarification", "confidence": "low"}

    summary = catalogue.summarize(row)
    alternatives = []
    if "alternatives" in intents:
        alternatives = catalogue.curated_alternatives(conn, row["medicine_id"]) or \
            catalogue.same_ingredient(conn, row, limit=8)
    sources = _build_context(row, summary, groups, intents, alternatives)

    mode, translated = "llm", False
    try:
        label = _whole_label(row, sources)
        context = "\n\n".join(f"[{s['n']}] {s['title']}:\n{s['text']}" for s in label)
        context = f"Medicine: {summary['name']} (generic: {summary['generic_name']})\n\n" + context
        from_context = resolution["how"] == "context"
        text, sources = _only_cited(llm.generate(language, context, history, message, follow_up=from_context), label)
        if from_context and not sources and not groups and not intents:
            # Small talk or a general question after a medicine answer: not about that label
            return {**base, "status": "answered", "text": text, "mode": "general", "confidence": "low",
                    "disclaimer": GENERAL_DISCLAIMER[language]}
    except llm.LLMUnavailable:
        mode = "label_excerpt"
        text, translated = _fallback_answer(conn, summary, sources, groups, intents, language)

    warnings = [{"group": g, **summary["safety"][g]} for g in groups]
    return {
        **base,
        "status": "answered",
        "text": text,
        "mode": mode,
        "confidence": resolution["confidence"],
        "medicine": catalogue.brief(row),
        "warnings": warnings,
        "sources": [{**s, "label_id": row["label_id"], "source_url": row["source_url"],
                     "effective_date": row["effective_date"]} for s in sources],
        "alternatives": alternatives,
        "follow_up": _follow_ups(summary, language),
        "translated": translated,
        "ai_busy": mode == "label_excerpt" and get_settings().llm_enabled,
    }


def _known_request(conn: Connection, base: dict, message: str, ar: bool) -> dict | None:
    """Without a model: a need (`دواء للصداع`) lists labels that name it, and a well-known medicine the
    catalogue lacks is named as such."""
    found = by_need(conn, message, 6)
    if found:
        need, rows = found
        text = (f"هذه أدوية تذكر نشراتها استخدامها في: {need}. هذه ليست توصية، فاسأل الصيدلي أيها يناسبك. اختر دواءً لأشرح نشرته." if ar else
                "The labels of these medicines name this use. This is not a recommendation, so ask a pharmacist which one "
                "suits you. Pick one and I'll explain its label.")
        return {**base, "status": "needs_selection", "text": text, "mode": "clarification", "confidence": "medium",
                "candidates": _candidate_view(conn, rows)}
    missing = missing_in(message)
    if missing:
        brand, ingredient = missing
        group = arabic_terms.GROUPS.get(ingredient)
        text = (f"أعرف هذا الدواء: {brand}، ومادته الفعالة {ingredient}{f' ({group[1]})' if group else ''}، لكن نشرته غير موجودة في قائمتنا، فلا أستطيع شرحها. اسأل الصيدلي عنه." if ar else
                f"I know this medicine: {brand}, with the active ingredient {ingredient}{f' ({group[0]})' if group else ''}. Its label is not in our catalogue, so I "
                "can't explain it. Ask your pharmacist about it.")
        return {**base, "status": "no_match", "text": text, "mode": "clarification", "confidence": "medium"}
    return None


def _follow_ups(summary: dict, language: str) -> list[str]:
    name = summary["name"] or ""
    if language == "ar":
        return [f"ما الآثار الجانبية لـ {name}؟", f"هل {name} آمن أثناء الحمل؟", f"ما بدائل {name}؟"]
    return [f"What are the side effects of {name}?", f"Is {name} safe in pregnancy?", f"What are alternatives to {name}?"]


def as_json(value) -> str:
    return json.dumps(value, default=str)
