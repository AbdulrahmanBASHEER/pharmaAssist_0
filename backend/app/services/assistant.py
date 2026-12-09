"""The chatbot pipeline: find the medicine in the approved catalogue first, then explain only what
its label says. Ambiguous or approximate matches are confirmed with the person before answering."""

import json
import re
from uuid import UUID

from fastapi import HTTPException, status
from psycopg import Connection

from . import catalogue, llm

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

_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9•])")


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


def _fallback_answer(summary: dict, sources: list[dict], groups: list[str], intents: list[str],
                     language: str) -> str:
    """A deterministic answer quoting the approved label, used without a language model."""
    by_section = {s["section"]: s for s in sources}
    name = summary["name"] or "This medicine"
    generic = summary["generic_name"]
    lines: list[str] = []
    ar = language == "ar"

    def cite(section: str) -> str:
        return f" [{by_section[section]['n']}]" if section in by_section else ""

    if ar:
        lines.append(f"{name}" + (f" ({generic})" if generic and generic.lower() != name.lower() else "")
                     + ": هذا ما تقوله النشرة المعتمدة (نص النشرة بالإنجليزية).")
    else:
        lines.append(f"{name}" + (f" ({generic})" if generic and generic.lower() != name.lower() else "")
                     + ", from its approved label:")

    uses_section = "indications_and_usage" if "indications_and_usage" in by_section else "purpose"
    uses = _first_sentences(summary["uses"])
    if uses:
        lines.append(("الاستخدامات: " if ar else "Uses: ") + uses + cite(uses_section))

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
            lines.append(f"{group_titles[group]}: {first['text']}" + (f" [{n}]" if n else ""))
        else:
            lines.append(f"{group_titles[group]}: " + (
                "لا تذكر النشرة المعتمدة معلومات خاصة بهذه الحالة. اسأل الصيدلي قبل الاستخدام." if ar else
                "The approved label has no specific information for this situation. Ask a pharmacist before use."))

    if "dose" in intents:
        forms_section = "dosage_forms_and_strengths" if "dosage_forms_and_strengths" in by_section else "active_ingredient"
        forms = _first_sentences(summary["dosage_forms"], 1)
        lines.append(("لا أستطيع تحديد جرعة شخصية. اتبع النشرة واسأل الصيدلي عن الكمية المناسبة لك."
                      if ar else "I can't give a personal dose. Follow your leaflet and ask your pharmacist how much is right for you.")
                     + ((" " + ("الأشكال والتراكيز في النشرة: " if ar else "The label lists: ") + forms + cite(forms_section))
                        if forms else ""))
    if "side_effects" in intents:
        text = _first_sentences(summary["side_effects"], 2)
        lines.append(("الآثار الجانبية: " if ar else "Side effects: ") + (text + cite("adverse_reactions") if text else (
            "غير متوفرة في النشرة المعتمدة." if ar else "not listed in the approved label.")))
    if "interactions" in intents:
        text = _first_sentences(summary["interactions"], 2)
        lines.append(("التداخلات الدوائية: " if ar else "Drug interactions: ") + (text + cite("drug_interactions") if text else (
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
            lines.append(("لا تستخدمه إذا: " if ar else "Do not use: ") + text + cite(section))
    if summary["has_boxed_warning"]:
        lines.append(("لهذا الدواء تحذير مؤطر (أعلى مستوى تحذير)." if ar else
                      "This medicine carries a boxed warning, the label's most serious warning.") + cite("boxed_warning"))
    lines.append(DISCLAIMER["ar" if ar else "en"])
    return "\n\n".join(lines)


def _candidate_view(conn: Connection, candidates: list[dict]) -> list[dict]:
    out = []
    for c in candidates:
        row = catalogue.get_medicine(conn, c["medicine_id"])
        if row is not None:
            out.append({**catalogue.brief(row), "matched_name": c["matched_name"], "match_kind": c["match_kind"]})
    return out


def answer(conn: Connection, *, message: str, language: str, medicine_id: UUID | None,
           context_medicine_id: UUID | None, history: list[dict]) -> dict:
    groups, intents = detect(message)
    base = {"detected": {"groups": groups, "intents": intents}, "medicine": None, "candidates": [],
            "warnings": [], "sources": [], "disclaimer": DISCLAIMER[language]}

    if URGENT.search(message):
        return {**base, **_urgent_answer(message, language)}

    row, resolution = _resolve(conn, message, medicine_id, context_medicine_id)
    ar = language == "ar"
    if row is None:
        how = resolution["how"]
        candidates = _candidate_view(conn, resolution.get("candidates", []))
        if how == "ambiguous":
            text = ("وجدت أكثر من منتج بهذا الاسم. اختر المنتج الموجود على علبتك حتى أشرح نشرته." if ar else
                    "I found more than one product with that name. Pick the one on your pack and I'll explain its label.")
            return {**base, "status": "needs_selection", "text": text, "mode": "clarification",
                    "confidence": "medium", "candidates": candidates}
        if how == "approximate":
            names = ", ".join(dict.fromkeys(c["name"] for c in candidates[:3] if c["name"]))
            text = (f"لم أجد تطابقًا دقيقًا. هل تقصد: {names}؟ اختر المنتج الصحيح." if ar else
                    f"I couldn't find an exact match. Did you mean: {names}? Pick the right product to continue.")
            return {**base, "status": "needs_confirmation", "text": text, "mode": "clarification",
                    "confidence": "low", "candidates": candidates}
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

    mode = "llm"
    try:
        context = "\n\n".join(f"[{s['n']}] {s['title']}:\n{s['text']}" for s in sources)
        context = f"Medicine: {summary['name']} (generic: {summary['generic_name']})\n\n" + context
        text = llm.generate(language, context, history, message)
    except llm.LLMUnavailable:
        mode = "label_excerpt"
        text = _fallback_answer(summary, sources, groups, intents, language)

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
    }


def _follow_ups(summary: dict, language: str) -> list[str]:
    name = summary["name"] or ""
    if language == "ar":
        return [f"ما الآثار الجانبية لـ {name}؟", f"هل {name} آمن أثناء الحمل؟", f"ما بدائل {name}؟"]
    return [f"What are the side effects of {name}?", f"Is {name} safe in pregnancy?", f"What are alternatives to {name}?"]


def as_json(value) -> str:
    return json.dumps(value, default=str)
