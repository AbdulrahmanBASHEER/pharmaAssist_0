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


def offers(conn: Connection, medicine_id: UUID, max_age_days: int) -> list[dict]:
    """The latest report from each pharmacy within the age limit: in stock first, then cheapest."""
    rows = conn.execute(
        """SELECT DISTINCT ON (lower(pharmacy_name), coalesce(lower(city), ''))
                  offer_id, pharmacy_name, city, country_code, availability, price, currency, source_url, observed_at
           FROM pharma_api.market_offers
           WHERE medicine_id = %s AND observed_at > now() - make_interval(days => %s)
           ORDER BY lower(pharmacy_name), coalesce(lower(city), ''), observed_at DESC""",
        (medicine_id, max_age_days),
    ).fetchall()
    order = {"available": 0, "unknown": 1, None: 1, "unavailable": 2}
    rows.sort(key=lambda r: (order.get(r["availability"], 1), r["price"] is None, r["price"] or 0,
                             r["pharmacy_name"].lower()))
    for row in rows:
        row["price"] = float(row["price"]) if row["price"] is not None else None
    return rows


def interactions(conn: Connection, first: UUID, second: UUID) -> list[dict]:
    return conn.execute(
        """SELECT first_medicine_id, second_medicine_id, evidence_url, summary, severity, reviewed_at
           FROM pharma_api.interactions
           WHERE first_medicine_id = least(%s::uuid, %s::uuid)
             AND second_medicine_id = greatest(%s::uuid, %s::uuid)""",
        (first, second, first, second),
    ).fetchall()


_ORDER = ["exact_name", "normalized_name", "brand_variant", "ingredient", "similar_name"]


def _question_terms(conn: Connection, text: str) -> list[dict]:
    """Search terms from a question: its English word n-grams, plus the English targets of any Arabic
    name, international name or regional brand it contains. Spans are positions in the word list."""
    from . import names

    words = re.findall(r"[A-Za-z][A-Za-z0-9\-]{2,}", text)
    keep = [w.lower() not in _STOPWORDS for w in words]
    terms: list[dict] = []
    for alias in names.terms_in_text(conn, text):
        terms.append({"term": alias["target"], "span": (1000 + alias["start"], 1000 + alias["end"]),
                      "alias": alias["typed"]})
    seen = {t["term"].lower() for t in terms}
    for size in (3, 2, 1):
        for i in range(len(words) - size + 1):
            if not all(keep[i:i + size]):   # a phrase never spans a stopword ("Advil with Tylenol")
                continue
            term = " ".join(words[i:i + size])
            if size == 1 and len(words) > 1 and names.ordinary(term):      # "sleep" in a question is not a sleep aid
                continue
            if term.lower() not in seen:
                seen.add(term.lower())
                terms.append({"term": term, "span": (i, i + size), "alias": None})
    return terms[:28]


def _term_rows(conn: Connection, terms: list[dict]) -> list[dict]:
    if not terms:
        return []
    return conn.execute(
        """SELECT q.idx::int - 1 AS idx, q.term, r.medicine_id, r.label_id, r.display_name, r.matched_name,
                  r.match_kind, r.score
           FROM unnest(%s::text[]) WITH ORDINALITY AS q(term, idx)
           CROSS JOIN LATERAL pharma_api.search_medicines(q.term, 8) AS r""",
        ([t["term"] for t in terms],),
    ).fetchall()


def resolve_in_text(conn: Connection, text: str, limit: int = 6) -> list[dict]:
    """Find medicines named anywhere in a free-text question by trying its word n-grams."""
    rows = _term_rows(conn, _question_terms(conn, text))
    best: dict = {}
    for row in rows:
        key = (_ORDER.index(row["match_kind"]), -float(row["score"]), -len(row["term"]))
        if row["medicine_id"] not in best or key < best[row["medicine_id"]][0]:
            best[row["medicine_id"]] = (key, row)
    ranked = sorted(best.values(), key=lambda item: (item[0], item[1]["display_name"].lower()))
    return [row for _, row in ranked][:limit]


def resolve_groups(conn: Connection, text: str) -> list[dict]:
    """The separate medicine names in a question, for two-medicine questions. Each group is one name
    (the longest, best-matching phrase) with the products it matches, in the order they appear."""
    terms = _question_terms(conn, text)
    rows = _term_rows(conn, terms)
    by_term: dict[int, list[dict]] = {}
    for row in rows:
        by_term.setdefault(row["idx"], []).append(row)
    options = []
    for idx, matches in by_term.items():
        kind = min((m["match_kind"] for m in matches), key=_ORDER.index)
        if kind == "similar_name":
            continue
        chosen = sorted((m for m in matches if m["match_kind"] == kind), key=lambda m: -float(m["score"]))
        start, end = terms[idx]["span"]
        options.append({"term": terms[idx]["term"], "alias": terms[idx]["alias"], "kind": kind,
                        "start": start, "end": end, "candidates": chosen})
    options.sort(key=lambda g: (_ORDER.index(g["kind"]), -(g["end"] - g["start"]), -len(g["term"]), g["start"]))
    groups, taken = [], set()
    for option in options:
        span = set(range(option["start"], option["end"]))
        if span & taken:
            continue
        ids = {c["medicine_id"] for c in option["candidates"]}
        if any(ids == {c["medicine_id"] for c in g["candidates"]} for g in groups):
            continue
        taken |= span
        groups.append(option)
    groups.sort(key=lambda g: g["start"])
    return groups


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
