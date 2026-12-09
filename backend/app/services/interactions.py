"""Two-medicine check. Pharmacist-reviewed interaction records come first. Then the approved labels
are searched for passages that name the other medicine, its ingredient or its drug class, and shared
active ingredients are flagged. None of this is a clinical interaction assessment: it shows what the
labels themselves say."""

import re
from uuid import UUID

from fastapi import HTTPException, status
from psycopg import Connection

from . import catalogue

SECTIONS = (
    "boxed_warning", "contraindications", "do_not_use", "drug_interactions", "warnings_and_cautions",
    "warnings", "ask_doctor_or_pharmacist", "ask_doctor", "when_using", "stop_use",
)

# Drug classes the labels commonly name instead of single medicines: (members, how labels write it).
CLASSES: dict[str, tuple[set[str], str]] = {
    "NSAIDs": ({"ibuprofen", "naproxen", "aspirin", "diclofenac", "ketoprofen", "meloxicam", "celecoxib",
                "indomethacin"},
               r"\bNSAIDs?\b|non-?steroidal anti-?inflammatory|pain relievers?/fever reducers?|other pain relievers?"),
    "blood thinners (anticoagulants)": ({"warfarin", "apixaban", "rivaroxaban", "dabigatran", "edoxaban", "heparin"},
                                        r"anticoagula\w*|blood[- ]thinn\w*"),
    "antiplatelet medicines": ({"clopidogrel", "aspirin", "prasugrel", "ticagrelor"},
                               r"antiplatelet\w*|platelet (aggregation )?inhibitors?"),
    "antihistamines": ({"diphenhydramine", "chlorpheniramine", "doxylamine", "cetirizine", "loratadine",
                        "fexofenadine"}, r"antihistamines?"),
    "sedatives and sleep aids": ({"diphenhydramine", "doxylamine", "chlorpheniramine", "gabapentin"},
                                 r"sedatives?|tranquili[sz]ers?|sleep(ing)?[- ]aids?|CNS depressants?"),
    "MAO inhibitors": ({"phenelzine", "tranylcypromine", "isocarboxazid", "selegiline", "rasagiline", "linezolid"},
                       r"\bMAOIs?\b|monoamine oxidase inhibitors?"),
    "SSRI antidepressants": ({"fluoxetine", "sertraline", "paroxetine", "citalopram", "escitalopram", "fluvoxamine"},
                             r"\bSSRIs?\b|selective serotonin reuptake inhibitors?|serotonergic (drugs?|medic\w*)|antidepressants?"),
    "diuretics": ({"hydrochlorothiazide", "furosemide", "chlorthalidone", "spironolactone", "bumetanide", "torsemide"},
                  r"diuretics?|water pills?|thiazides?"),
    "ACE inhibitors and ARBs": ({"lisinopril", "benazepril", "enalapril", "ramipril", "captopril", "losartan",
                                 "valsartan", "olmesartan", "telmisartan", "irbesartan", "candesartan"},
                                r"ACE inhibitors?|angiotensin[- ]converting|angiotensin (II )?receptor (blockers?|antagonists?)|\bARBs?\b"),
    "corticosteroids": ({"prednisone", "prednisolone", "methylprednisolone", "dexamethasone", "hydrocortisone"},
                        r"corticosteroids?|steroid drugs?|\bsteroids\b"),
    "decongestants": ({"pseudoephedrine", "phenylephrine"}, r"(nasal )?decongestants?"),
    "statins": ({"atorvastatin", "rosuvastatin", "simvastatin", "pravastatin", "lovastatin"},
                r"\bstatins?\b|HMG-CoA reductase inhibitors?"),
    "antacids": ({"calcium carbonate", "magnesium hydroxide", "aluminum hydroxide", "sodium bicarbonate"},
                 r"antacids?"),
    "proton pump inhibitors": ({"omeprazole", "pantoprazole", "esomeprazole", "lansoprazole", "rabeprazole"},
                               r"proton pump inhibitors?|\bPPIs?\b"),
    "diabetes medicines": ({"metformin", "glipizide", "glyburide", "glimepiride", "sitagliptin", "insulin"},
                           r"antidiabetic\w*|hypoglycemic (agents?|drugs?)|diabetes (medicines?|medications?|drugs?)|sulfonylureas?"),
    "thyroid medicines": ({"levothyroxine", "liothyronine"}, r"thyroid (hormones?|medicines?|medications?|drugs?)"),
    "antibiotics": ({"amoxicillin", "cephalexin", "doxycycline", "azithromycin", "clavulanate"},
                    r"antibiotics?|antibacterials?"),
}
_CLASS_PATTERNS = {name: re.compile(pattern, re.I) for name, (_, pattern) in CLASSES.items()}

_SALTS = {
    "hydrochloride", "hcl", "sodium", "potassium", "sulfate", "besylate", "bisulfate", "calcium", "hyclate",
    "dihydrate", "monohydrate", "trihydrate", "anhydrous", "medoxomil", "succinate", "maleate", "citrate",
    "hydrobromide", "phosphate", "magnesium", "acetate", "bromide", "propylene", "glycol", "solvate",
}
_DUPLICATE = re.compile(r"(any )?other (drugs?|products?|medicines?|medications?)\b[^.]{0,60}\bcontain", re.I)
_MAX_PER_LABEL = 4


def base_names(ingredients: list[str]) -> set[str]:
    """`atorvastatin calcium trihydrate` -> {atorvastatin calcium trihydrate, atorvastatin}."""
    names = set()
    for ingredient in ingredients:
        full = ingredient.lower().strip()
        names.add(full)
        words = full.split()
        while len(words) > 1 and words[-1] in _SALTS:
            words.pop()
        names.add(" ".join(words))
    return {n for n in names if n}


def _name_pattern(name: str) -> re.Pattern:
    body = r"\s+".join(re.escape(part) for part in name.split())
    tail = r"(?!\s+channel)" if name == "calcium" else ""
    return re.compile(rf"\b{body}\b{tail}", re.I)


def _scan(row: dict, patterns: list[tuple[re.Pattern, str, str, str | None]]) -> list[dict]:
    """Label sentences matching any pattern: (pattern, matched label, reason, drug class)."""
    found, seen = [], set()
    for section in SECTIONS:
        for part in row["sections"].get(section, []):
            for sentence in catalogue._sentences(catalogue.clean_text(part)):
                for pattern, matched, reason, drug_class in patterns:
                    hit = pattern.search(sentence)
                    if not hit:
                        continue
                    excerpt = catalogue._window(sentence, hit, radius=120)
                    if excerpt in seen:
                        break
                    seen.add(excerpt)
                    found.append({"section": section, "title": catalogue.SECTION_TITLES.get(section, section),
                                  "text": excerpt, "matched": matched, "reason": reason, "drug_class": drug_class})
                    break
                if len(found) >= _MAX_PER_LABEL:
                    return found
    return found


def _patterns_about(other: dict, own_bases: set[str]) -> list[tuple[re.Pattern, str, str, str | None]]:
    """What to look for in one label when the question is about the other medicine."""
    attributes = other["attributes"]
    bases = base_names(attributes.get("substance_name", []))
    patterns = []
    for name in sorted(bases - own_bases, key=len, reverse=True):
        patterns.append((_name_pattern(name), name, "name", None))
    brand = (attributes.get("brand_name") or [None])[0]
    if brand and len(brand) >= 4 and brand.lower() not in bases:
        patterns.append((_name_pattern(brand.lower()), brand, "name", None))
    for class_name, (members, _) in CLASSES.items():
        if bases & members:
            patterns.append((_CLASS_PATTERNS[class_name], class_name, "class", class_name))
    return patterns


def check(conn: Connection, first_id: UUID, second_id: UUID) -> dict:
    if first_id == second_id:
        raise HTTPException(422, "Choose two different medicines")
    first, second = catalogue.get_medicine(conn, first_id), catalogue.get_medicine(conn, second_id)
    if first is None or second is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Medicine not found in the approved catalogue")

    first_bases = base_names(first["attributes"].get("substance_name", []))
    second_bases = base_names(second["attributes"].get("substance_name", []))
    shared = sorted(i.lower() for i in first["attributes"].get("substance_name", [])
                    if base_names([i]) & second_bases)

    mentions = []
    for which, row, other, own in (("first", first, second, first_bases), ("second", second, first, second_bases)):
        patterns = _patterns_about(other, own)
        if shared:
            patterns.append((_DUPLICATE, "other products with the same ingredient", "duplicate", None))
        for item in _scan(row, patterns):
            mentions.append({"label_of": which, "medicine_id": row["medicine_id"],
                             "medicine_name": catalogue.brief(row)["name"], "label_id": row["label_id"],
                             "source_url": row["source_url"], **item})

    reviewed = catalogue.interactions(conn, first_id, second_id)
    if reviewed:
        state = "reviewed"
        note = ("A pharmacist has reviewed this pair. Read the summary and its evidence, and ask your pharmacist "
                "how it applies to you.")
    elif shared or mentions:
        state = "label_mentions"
        note = ("These are passages from the approved labels that mention the other medicine, its ingredient or "
                "its drug class. They are not a pharmacist-reviewed interaction assessment: ask your pharmacist "
                "before taking both.")
    else:
        state = "none_found"
        note = ("Neither approved label mentions the other medicine, its ingredient or its drug class, and no "
                "pharmacist-reviewed record exists. That does not mean they are safe together: ask your pharmacist.")
    return {
        "first": catalogue.brief(first), "second": catalogue.brief(second), "status": state,
        "reviewed": reviewed, "duplicate_ingredients": shared, "mentions": mentions, "note": note,
    }
