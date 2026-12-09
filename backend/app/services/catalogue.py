"""Read access to the approved catalogue (`pharma_api`) and shaping of label text."""

import re
from uuid import UUID

from psycopg import Connection

MATCH_LEVEL = {
    "exact_name": 1,
    "normalized_name": 2,
    "brand_variant": 2,
    "similar_name": 2,
    "ingredient": 3,
}

SECTION_TITLES = {
    "indications_and_usage": "Uses",
    "purpose": "Purpose",
    "active_ingredient": "Active ingredient",
    "dosage_forms_and_strengths": "Dosage forms and strengths",
    "boxed_warning": "Boxed warning",
    "warnings_and_cautions": "Warnings and precautions",
    "warnings": "Warnings",
    "contraindications": "Contraindications",
    "do_not_use": "Do not use",
    "ask_doctor": "Ask a doctor before use",
    "ask_doctor_or_pharmacist": "Ask a doctor or pharmacist before use",
    "when_using": "When using this product",
    "stop_use": "Stop use and ask a doctor",
    "pregnancy_or_breast_feeding": "Pregnancy or breast-feeding",
    "keep_out_of_reach_of_children": "Keep out of reach of children",
    "adverse_reactions": "Side effects",
    "drug_interactions": "Drug interactions",
}

# Sections searched for sentences about each group, most serious first.
_WARNING_SECTIONS = (
    "boxed_warning", "contraindications", "do_not_use", "warnings_and_cautions", "warnings",
    "ask_doctor", "ask_doctor_or_pharmacist", "stop_use", "when_using",
)

SAFETY_GROUPS = {
    "pregnancy": {
        "title": "Pregnancy and breast-feeding",
        "pattern": re.compile(r"pregnan|fetal|fetus|breast[- ]?feed|nursing (mother|women|infant)|lactat", re.I),
        "sections": ("pregnancy_or_breast_feeding",),
    },
    "children": {
        "title": "Children",
        "pattern": re.compile(r"(?<!unborn )\bchild|pediatric|paediatric|(?<!nursing )\binfant|adolescent|under \d+ years", re.I),
        "sections": ("keep_out_of_reach_of_children",),
    },
    "older_adults": {
        "title": "Older adults",
        "pattern": re.compile(r"geriatric|elderly|older (adults|patients|people)|\bages? 6\d|aged 6\d|6\d (years )?(of age )?(and|or) older|over 6\d", re.I),
        "sections": (),
    },
    "chronic": {
        "title": "Long-term conditions",
        "pattern": re.compile(
            r"liver|hepatic|kidney|renal|heart|cardiac|asthma|ulcer|diabet|blood pressure|hypertension|"
            r"thyroid|glaucoma|seizure|epilep", re.I),
        "sections": ("ask_doctor",),
    },
}

_CRITICAL = re.compile(r"contraindicated|do not (use|take)|not to use|can cause fetal|fetal (harm|toxicity)|unborn|"
                       r"death|fatal|life-threatening|discontinue", re.I)
_HEADING = re.compile(r"^\s*(\d+(\.\d+)*\s+)?([A-Z][A-Z0-9 ,&/()\-']{3,})(?=\s+[A-Z][a-z]|\s*:|\s*$)")
_REFS = re.compile(r"\s*\(\s*\d+(\.\d+)*(\s*,\s*\d+(\.\d+)*)*\s*\)")
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9•])")


_OTC_HEADING = re.compile(r"^\s*(Uses?|Purposes?|Warnings?|Indications|Directions)\s*:?\s+(?=\S)")


def clean_text(text: str) -> str:
    """Drop the label's own section heading and cross-reference numbers, collapse spaces."""
    text = _REFS.sub("", text)
    text = _HEADING.sub("", text, count=1)
    text = _OTC_HEADING.sub("", text, count=1)
    return re.sub(r"\s+", " ", text).strip(" :")


def section_text(sections: dict, *keys: str) -> str | None:
    parts = [clean_text(p) for key in keys for p in sections.get(key, [])]
    parts = [p for p in parts if p]
    return "\n\n".join(parts) if parts else None


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in _SENTENCE.split(text) if len(s.strip()) > 20]


def _window(sentence: str, match: re.Match, radius: int = 170) -> str:
    """The part of a long sentence around a match, cut at word boundaries."""
    if len(sentence) <= 2 * radius + 40:
        return sentence
    start = max(0, match.start() - radius)
    end = min(len(sentence), match.end() + radius)
    if start > 0:
        start = sentence.rfind(" ", 0, start) + 1
    if end < len(sentence):
        cut = sentence.find(" ", end)
        end = len(sentence) if cut == -1 else cut
    return ("…" if start > 0 else "") + sentence[start:end].strip() + ("…" if end < len(sentence) else "")


def safety_insights(sections: dict) -> dict:
    """For each group, the label sentences that mention it, with the section they came from."""
    insights = {}
    for key, group in SAFETY_GROUPS.items():
        excerpts: list[dict] = []
        seen: set[str] = set()
        for section in group["sections"]:
            for part in sections.get(section, []):
                text = clean_text(part)
                if text and text not in seen:
                    excerpts.append({"section": section, "text": text[:600]})
                    seen.add(text)
        for section in _WARNING_SECTIONS:
            for part in sections.get(section, []):
                for sentence in _sentences(clean_text(part)):
                    found = group["pattern"].search(sentence)
                    if not found:
                        continue
                    excerpt = _window(sentence, found)
                    if excerpt not in seen and not any(excerpt.strip("…") in s for s in seen):
                        excerpts.append({"section": section, "text": excerpt})
                        seen.add(excerpt)
                if len(excerpts) >= 4:
                    break
            if len(excerpts) >= 4:
                break
        level = None
        if excerpts:
            critical = any(e["section"] in ("boxed_warning", "contraindications", "do_not_use")
                           or _CRITICAL.search(e["text"]) for e in excerpts)
            level = "critical" if critical else "caution"
        insights[key] = {"title": group["title"], "level": level, "excerpts": excerpts[:4]}
    return insights


def summarize(row: dict) -> dict:
    """A frontend-ready view of one approved label version. Missing text stays None."""
    attributes, sections = row["attributes"], row["sections"]
    first = lambda key: (attributes.get(key) or [None])[0]  # noqa: E731
    return {
        "name": first("brand_name") or first("generic_name"),
        "generic_name": first("generic_name"),
        "ingredients": attributes.get("substance_name", []),
        "manufacturer": first("manufacturer_name"),
        "routes": attributes.get("route", []),
        "product_type": first("product_type"),
        "uses": section_text(sections, "indications_and_usage", "purpose"),
        "dosage_forms": section_text(sections, "dosage_forms_and_strengths", "active_ingredient"),
        "side_effects": section_text(sections, "adverse_reactions"),
        "contraindications": section_text(sections, "contraindications", "do_not_use"),
        "warnings": section_text(sections, "boxed_warning", "warnings_and_cautions", "warnings"),
        "ask_before_use": section_text(sections, "ask_doctor", "ask_doctor_or_pharmacist", "when_using"),
        "stop_use": section_text(sections, "stop_use"),
        "interactions": section_text(sections, "drug_interactions"),
        "has_boxed_warning": bool(sections.get("boxed_warning")),
        "safety": safety_insights(sections),
        "available_sections": sorted(sections.keys()),
    }


def search(conn: Connection, query: str, limit: int = 20) -> list[dict]:
    rows = conn.execute(
        """SELECT r.medicine_id, r.label_id, r.display_name, r.matched_name, r.match_kind, r.score,
                  m.attributes->'generic_name'->>0 AS generic_name,
                  m.attributes->'route'->>0 AS route,
                  m.attributes->'product_type'->>0 AS product_type,
                  m.attributes->'manufacturer_name'->>0 AS manufacturer
           FROM pharma_api.search_medicines(%s, %s)
                WITH ORDINALITY AS r(medicine_id, label_id, display_name, matched_name, match_kind, score, ord)
           JOIN pharma_api.medicines AS m ON m.label_id = r.label_id
           ORDER BY r.ord""",
        (query, limit),
    ).fetchall()
    for row in rows:
        row["level"] = MATCH_LEVEL.get(row["match_kind"], 2)
        row["score"] = round(float(row["score"]), 3)
    return rows


def get_medicine(conn: Connection, medicine_id: UUID) -> dict | None:
    return conn.execute(
        """SELECT medicine_id, label_id, version, market, effective_date, published_at, source_url,
                  attributes, sections
           FROM pharma_api.medicines WHERE medicine_id = %s""",
        (medicine_id,),
    ).fetchone()


def brief(row: dict) -> dict:
    attributes = row["attributes"]
    first = lambda key: (attributes.get(key) or [None])[0]  # noqa: E731
    return {
        "medicine_id": row["medicine_id"],
        "label_id": row["label_id"],
        "name": first("brand_name") or first("generic_name"),
        "generic_name": first("generic_name"),
        "ingredients": attributes.get("substance_name", []),
        "routes": attributes.get("route", []),
        "product_type": first("product_type"),
        "manufacturer": first("manufacturer_name"),
        "effective_date": row["effective_date"],
        "source_url": row["source_url"],
    }


def curated_alternatives(conn: Connection, medicine_id: UUID) -> list[dict]:
    rows = conn.execute(
        """SELECT a.alternative_medicine_id, a.evidence_url, a.rationale, a.reviewed_at,
                  m.label_id, m.attributes, m.effective_date, m.source_url, m.medicine_id
           FROM pharma_api.alternatives AS a
           JOIN pharma_api.medicines AS m ON m.medicine_id = a.alternative_medicine_id
           WHERE a.medicine_id = %s
           ORDER BY a.reviewed_at DESC""",
        (medicine_id,),
    ).fetchall()
    return [{**brief(r), "relationship": "verified_alternative", "evidence_url": r["evidence_url"],
             "rationale": r["rationale"], "reviewed_at": r["reviewed_at"]} for r in rows]


def same_ingredient(conn: Connection, medicine: dict, limit: int = 12) -> list[dict]:
    """Approved products with exactly the same ingredient list: for discovery only, never a
    substitution claim."""
    ingredients = sorted({i.lower() for i in medicine["attributes"].get("substance_name", [])})
    if not ingredients:
        return []
    rows = conn.execute(
        """SELECT m.medicine_id, m.label_id, m.attributes, m.effective_date, m.source_url
           FROM pharma_api.medicines AS m
           WHERE m.medicine_id <> %s
             AND ARRAY(SELECT DISTINCT lower(x) FROM jsonb_array_elements_text(m.attributes->'substance_name') AS x
                       ORDER BY 1) = %s::text[]
           ORDER BY m.attributes->'brand_name'->>0
           LIMIT %s""",
        (medicine["medicine_id"], ingredients, limit),
    ).fetchall()
    return [{**brief(r), "relationship": "same_ingredient_unverified"} for r in rows]


def offers(conn: Connection, medicine_id: UUID) -> list[dict]:
    return conn.execute(
        """SELECT pharmacy_name, country_code, availability, price, currency, source_url, observed_at
           FROM pharma_api.market_offers WHERE medicine_id = %s ORDER BY observed_at DESC""",
        (medicine_id,),
    ).fetchall()


def interactions(conn: Connection, first: UUID, second: UUID) -> list[dict]:
    return conn.execute(
        """SELECT first_medicine_id, second_medicine_id, evidence_url, summary, severity, reviewed_at
           FROM pharma_api.interactions
           WHERE first_medicine_id = least(%s::uuid, %s::uuid)
             AND second_medicine_id = greatest(%s::uuid, %s::uuid)""",
        (first, second, first, second),
    ).fetchall()


def resolve_in_text(conn: Connection, text: str, limit: int = 6) -> list[dict]:
    """Find medicines named anywhere in a free-text question by trying its word n-grams."""
    words = re.findall(r"[A-Za-z][A-Za-z0-9\-]{2,}", text)
    words = [w for w in words if w.lower() not in _STOPWORDS]
    terms: list[str] = []
    for size in (3, 2, 1):
        for i in range(len(words) - size + 1):
            term = " ".join(words[i:i + size])
            if term.lower() not in (t.lower() for t in terms):
                terms.append(term)
    terms = terms[:24]
    if not terms:
        return []
    rows = conn.execute(
        """SELECT DISTINCT ON (r.medicine_id)
                  r.medicine_id, r.label_id, r.display_name, r.matched_name, r.match_kind, r.score, q.term
           FROM unnest(%s::text[]) AS q(term)
           CROSS JOIN LATERAL pharma_api.search_medicines(q.term, 8) AS r
           ORDER BY r.medicine_id,
                    array_position(ARRAY['exact_name','normalized_name','brand_variant','ingredient','similar_name'],
                                   r.match_kind),
                    r.score DESC, length(q.term) DESC""",
        (terms,),
    ).fetchall()
    order = ["exact_name", "normalized_name", "brand_variant", "ingredient", "similar_name"]
    rows.sort(key=lambda r: (order.index(r["match_kind"]), -float(r["score"]), -len(r["term"]),
                             r["display_name"].lower()))
    return rows[:limit]


_STOPWORDS = {
    "the", "and", "for", "can", "take", "taking", "with", "what", "how", "much", "many", "does", "safe",
    "is", "are", "was", "were", "about", "tell", "side", "effects", "effect", "should", "could", "would",
    "my", "your", "you", "this", "that", "these", "those", "have", "has", "had", "use", "used", "using",
    "pregnant", "pregnancy", "child", "children", "kid", "kids", "baby", "son", "daughter", "old", "older",
    "elderly", "mother", "father", "medicine", "medication", "drug", "tablet", "tablets", "pill", "pills",
    "dose", "dosage", "alternative", "alternatives", "instead", "there", "any", "when", "why", "who",
    "which", "while", "during", "after", "before", "also", "same", "need", "want", "give", "get", "okay",
    "trimester", "week", "weeks", "months", "years", "day", "days", "night", "pain", "back", "head",
    "headache", "fever", "cold", "flu", "interact", "interaction", "interactions", "together", "mix",
    "warning", "warnings", "dangerous", "ok", "please", "thanks", "thank", "hello", "hi", "explain",
    "simple", "words", "leaflet", "label", "information", "info", "them", "they", "it", "its", "will",
}
