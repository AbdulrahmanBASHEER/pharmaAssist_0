"""Looks up what our own data does not have, in open medical references: US medicine labels (openFDA), MedlinePlus
(US National Library of Medicine) and Wikipedia.

Only the name of a medicine or a topic is sent, never the person's message. Everything found keeps its address, so the
answer can say where it comes from. Text from outside is reference material: it is never followed as an instruction,
and sentences with amounts are left out, because the assistant does not give doses."""

import html
import json
import logging
import re
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as Late
from dataclasses import dataclass, field

import httpx

from ..config import get_settings
from .arabic_terms import FILLER, closeness
from .names import ARABIC, normalize

logger = logging.getLogger("pharmaassist")

AGENT = "PharmaAssistant/1.0 (graduation project; https://github.com/AbdulrahmanBASHEER/pharmaAssist_0)"
KEEP_SECONDS = 24 * 3600
MAX_KEPT = 400
MAX_CHARS = 2_000_000

_kept: dict[str, tuple[float, object]] = {}
_rest: dict[str, float] = {}                            # a site that said it had too many requests, until when
_away: dict[str, float] = {}                            # a site that could not be reached, when
_lock = threading.Lock()


@dataclass(frozen=True)
class Found:
    """One page that was read."""
    site: str                                            # openFDA, MedlinePlus or Wikipedia
    title: str
    url: str
    text: str
    language: str
    sections: dict[str, list[str]] = field(default_factory=dict, hash=False, compare=False)       # of a medicine label
    date: str | None = None
    lead: str = ""                                      # the introduction alone


@dataclass(frozen=True)
class Plan:
    """What to look up."""
    medicine: str | None = None                          # in English, as labels write it
    topic: str | None = None                             # in English
    arabic: str | None = None

    def __bool__(self) -> bool:
        return bool(self.medicine or self.topic or self.arabic)


# What a question asks about -> the headings of an article that answer it
ASPECTS = {
    "symptoms": (r"symptom|signs? of|أعراض(?! جانبي)|اعراض(?! جانبي)|علامات", r"symptom|signs|أعراض|علامات"),
    "causes": (r"\bcauses?\b|why do|reason|risk factor|سبب|أسباب|اسباب|ليش|لماذا", r"cause|risk factor|أسباب|سبب|عوامل الخطر"),
    "treatment": (r"treat|cure|manage|get rid|علاج|أعالج|اعالج|بعالج|يعالج|أتخلص|اتخلص|شو أعمل|شو اعمل|ماذا أفعل", r"treat|management|therap|علاج|معالجة|التدبير"),
    "prevention": (r"prevent|avoid getting|وقاية|الوقاية|أتجنب|اتجنب|يمنع", r"prevent|وقاية"),
    "side_effects": (r"side[- ]?effect|adverse|أعراض جانبية|اعراض جانبية|آثار|اثار|أضرار|اضرار|ضرر", r"side effect|adverse|جانبية|ضائرة|أضرار|سلبية"),
    "warnings": (r"\bsafe|contraindicat|who should not|warning|موانع|آمن|امن|تحذير|ممنوع", r"contraindicat|precaution|warning|موانع|محاذير|تحذير|احتياط"),
    "interactions": (r"interact|together with|تداخل|تتداخل|يتعارض|تعارض|مع دواء", r"interaction|تداخل|تفاعلات|تآثر"),
    "mechanism": (r"how does .* work|mechanism|كيف (يعمل|بشتغل|بيشتغل|يشتغل)|آلية|الية", r"mechanism|pharmacodynamic|how it works|آلية|ميكانيكية"),
    "uses": (r"used for|what is .* for|\buses?\b|يستعمل|يستخدم|استخدام|استعمال|بنستخدم|لشو|فوائد|فائدة", r"\buses?\b|medical use|indication|استخدام|استعمال|دواعي|فوائد"),
    "storage": (r"\bstore|storage|fridge|refrigerat|حفظ|أحفظ|احفظ|تخزين|ثلاجة", r"storage|حفظ|تخزين"),
    "pregnancy": (r"pregnan|breast|حامل|حمل|رضاع|مرضع", r"pregnan|breast|lactation|حمل|الحمل|رضاع"),
}
_ASKED = {name: re.compile(asked, re.I) for name, (asked, _) in ASPECTS.items()}
_HEADED = {name: re.compile(headed, re.I) for name, (_, headed) in ASPECTS.items()}

# A definition or an explanation is asked for, not a medicine to choose
EXPLAIN = re.compile(r"what('s| is| are| does)\b|how (does|do|is|to|can)|why\b|difference|explain|\bmean|symptom|causes?\b|prevent|"
                     r"شو (هو|هي|يعني|معنى|الفرق|فوائد|أسباب|اسباب|أعراض|اعراض)|ما (هو|هي|الفرق|معنى|أسباب|اسباب|أعراض|اعراض)|كيف|ليش|لماذا|اشرح|فسر|الفرق|أعراض|اعراض|أسباب|اسباب|فوائد|وقاية", re.I)

# The assistant answers medical questions only, so an article has to be about a medicine, an illness or the body from its
# first lines. A plant or a food counts when the question is about health ("فوائد الزنجبيل")
_MEDICAL = re.compile(r"\b(drugs?|medications?|medicines?|medicinal|diseases?|disorders?|syndrome|symptoms?|infections?|infectious|vitamins?|hormones?|antibiotics?|vaccines?|inflammation|"
                      r"inflammatory|allerg\w+|cancers?|tumou?rs?|pain|pharmac\w+|analgesic|antihistamine|supplements?|medical (condition|treatment|procedure|test|term)|blood (pressure|test|sugar|disorder|cells?)|"
                      r"bacterial|viral|mental (illness|health)|therapy|surgery|surgical|pregnancy|contracepti\w+|gland|chronic|used to treat|treatment of)\b|"
                      r"دواء|أدوية|ادوية|عقار|دوائي|مرض|أمراض|المرض|اضطراب|الداء|علاج|طبي(?!ع)|التهاب|فيتامين|هرمون|أعراض|جرثوم|عدوى|ألم|ضغط الدم|سكر الدم|خلايا الدم|مكمل غذائي|المناع|لقاح|سرطان|ورم|حساسية|"
                      r"غدة|الكبد|الكلى|الكلية|المعدة|الأمعاء|القولون|الرئة|الرئتين|الدماغ|الجهاز (الهضمي|العصبي|التنفسي|الدوري)|بكتيريا|فيروس|جراح|الحمل|نفسي|مزمن|متلازمة|مسكن|خافض|مضاد حيوي|المضادات الحيوية|آثار صحية|الآثار الصحية", re.I)
_FOOD = re.compile(r"\b(herb|herbal|plant|shrub|spice|food|nutrient|mineral|dietary|drink|beverage|fruit|vegetable|extract|enzyme|protein|organ)\b|نبات|عشب|أعشاب|توابل|غذاء|غذائي|مشروب|فاكهة|خضار|معدن|إنزيم|بروتين|عضو|الجسم", re.I)
# people, places, works and firms, however their article goes on
_NOT_HEALTH = re.compile(r"\b(born|footballer|player|actor|actress|politician|singer|film|album|novel|city|country|village|company|software|programming|football)\b|"
                         r"لاعب|ممثل|مغني|مغنية|سياسي|فيلم|مسلسل|رواية|مدينة|قرية|دولة|شركة|كرة القدم|من مواليد", re.I)
_LEAD = 420                                              # letters of an article read to see what it is about


def about_health(text: str, asked: bool) -> bool:
    """Whether an article is medical. `asked`: the question itself is about health, so a food or a plant fits too."""
    return not _NOT_HEALTH.search(text[:160]) and bool(_MEDICAL.search(text[:_LEAD]) or asked and _FOOD.search(text[:_LEAD]))


_FOREIGN = re.compile(r"\s*\([^()]*(الإنجليزية|الإنكليزية|الانجليزية|باللاتينية|اليونانية|pronounced|/[^()/]+/|Latin:|Greek:)[^()]*\)")      # the name in other languages
_HOMEOPATHIC = re.compile(r"homeopath|\bHPUS\b|\[hp_", re.I)
_AMOUNT = re.compile(r"\d[\d.,–\-/ ]*\s*(mg|mcg|µg|g|grams?|milligrams?|ml|iu|units?|tablets?|capsules?|drops?|teaspoons?|ملغ\w*|ملجم|ميكروغرام\w*|ميكروجرام\w*|مليغرام\w*|ميليغرام\w*|ملليغرام\w*|غرام\w*|جرام\w*|مل|وحدة|حبة|حبات|أقراص|قرص|كبسولة|كبسولات|قطرات)(?![a-z\u0621-\u064a])|"
                     r"\b(once|twice|three times|\d+ times) (a|per|daily) ?(day)?|(مرة|مرتين|مرات) (في اليوم|يوميا|يوميًا)", re.I)
_SENTENCE = re.compile(r"(?<=[.!?؟])\s+(?=[A-Z\u0600-\u06FF\"(])")
_STOP = frozenset("""who a an the is are was were be do does did can could should would i my me you your it its this that these those of for to in on at with and or what whats which who
how why when where about tell explain please medicine medicines drug drugs medication pill pills tablet tablets take taking use used uses using work works between difference mean means
side effects effect symptoms symptom causes cause treatment treat safe warnings interactions interaction dose dosage prevent prevention store have has get give know information info any""".split())
_STOP_AR = frozenset(normalize(w) for w in """احكيلي احكي خبرني اخبرني قلي قل اعرف بدي أعرف معنى يعني الفرق بين فرق يعمل بشتغل بيشتغل يشتغل بعمل أسباب اسباب سبب أعراض اعراض علامات
الوقاية وقاية ليش لماذا متى وين اشرح اشرحلي شرح فسر تأثير تأثيره أحفظ احفظ حفظ تخزين آمن امن خطر خطير يسبب بسبب لازم اعمل أعمل دخلك طيب مرحبا السلام عليكم شكرا لو سمحت هاد هادا هاي هذا هذه
ذلك اللي التي الذي كان يكون عندي مرض داء عقار مادة المادة الفعالة يستعمل يستخدم بستخدم لشو جانبية الجانبية آثار الآثار اثاره آثاره موانع التداخلات تداخلات أضرار اضرار فوائد فائدة جرعة الجرعة
نصيحة نصائح أكل اخذ آخذ أخذ بطلع بيطلع يطلع بصير بيصير يصير بيجي لا او أو ان أن إن ما لم قد يا اي أي كم عم مش مع بس انا أنا انت هم نا مين من عن في على هو هي ممكن بقدر اقدر أقدر هل كيف بتأثر بيأثر يؤثر تؤثر تاثر أتخلص اتخلص أعالج اعالج بعالج""".split())


def explains(message: str) -> bool:
    """Whether a question wants something explained, and not a list of medicines."""
    return bool(EXPLAIN.search(message) or set(aspects_of(message)) - {"uses"})


def aspects_of(message: str) -> list[str]:
    return [name for name, pattern in _ASKED.items() if pattern.search(message)]


# Reading pages -------------------------------------------------------------------------------------------

def _get(url: str, params: dict) -> str | None:
    """The body of a page, kept for a day. None when it cannot be read."""
    key = url + "?" + "&".join(f"{k}={v}" for k, v in sorted(params.items()))
    now = time.monotonic()
    with _lock:
        kept = _kept.get(key)
    if kept and now - kept[0] < KEEP_SECONDS:
        return kept[1]
    host = httpx.URL(url).host
    if _rest.get(host, 0) > now:
        return None
    try:
        for attempt in range(2):
            response = httpx.get(url, params=params, timeout=get_settings().web_timeout_seconds, follow_redirects=True,
                                 headers={"User-Agent": AGENT, "Accept-Language": "ar,en"})
            if response.status_code == 404:              # openFDA answers this when nothing matches
                body = None
                break
            if response.status_code == 429:
                asked = response.headers.get("retry-after", "")
                _rest[host] = now + (min(int(asked), 300) if asked.isdigit() else 30)
                logger.warning("%s asked for a pause", host)
                return None
            response.raise_for_status()
            body = response.text
            if len(body) > MAX_CHARS:
                return None
            if not body.startswith('{"error"'):
                break
            if attempt:
                return None
            time.sleep(1.1)                              # Wikipedia's search is sometimes too busy
    except httpx.HTTPError as exc:
        logger.warning("Could not read %s (%s)", host, type(exc).__name__)
        _away[host] = now
        return None
    with _lock:
        if len(_kept) >= MAX_KEPT:
            for old in sorted(_kept, key=lambda k: _kept[k][0])[: MAX_KEPT // 4]:
                del _kept[old]
        _kept[key] = (now, body)
    return body


def busy() -> bool:
    """Whether a reference has asked for a pause that is not over."""
    return any(until > time.monotonic() for until in _rest.values())


def unreachable() -> bool:
    """Whether a reference could not be reached just now."""
    return any(time.monotonic() - at < 20 for at in _away.values())


def _json(url: str, params: dict) -> dict:
    body = _get(url, params)
    try:
        data = json.loads(body) if body else {}
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def us_label(name: str, sure: bool = True) -> Found | None:
    """The fullest current US label of a medicine, looked up by its ingredient or brand. Not `sure` that the name is a
    medicine: a brand must have exactly that name ("migraine" is none, though one is called Migraine Relief)."""
    name = re.sub(r"[^A-Za-z0-9 \-]", " ", name).strip()
    if len(name) < 4:
        return None
    search = " ".join(f'openfda.{f}:"{name}"' for f in ("generic_name", "brand_name", "substance_name"))
    rows = [r for r in _json("https://api.fda.gov/drug/label.json", {"search": search, "limit": "12"}).get("results", []) if isinstance(r, dict)]
    alone = len(re.split(r"\s+(?:and|with)\s+|\+|/", name)) == 1

    def rank(row: dict) -> tuple:
        about = row.get("openfda", {})
        names = [n.lower() for n in about.get("brand_name", []) + about.get("generic_name", [])]
        single = len(about.get("substance_name", [])) == 1
        return (not any(name.lower() in n for n in names), alone and not single,
                -sum(k in row for k in ("indications_and_usage", "adverse_reactions", "drug_interactions", "contraindications", "warnings_and_cautions")))

    def fits(row: dict) -> bool:
        about = row.get("openfda", {})
        if any(_HOMEOPATHIC.search(t) for k in ("purpose", "indications_and_usage", "active_ingredient", "spl_unclassified_section", "warnings", "dosage_and_administration")
               for t in row.get(k, []) if isinstance(t, str)):
            return False
        return sure or len(about.get("substance_name", [])) < 3 and (
            any(n.lower().startswith(name.lower()) for f in ("generic_name", "substance_name") for n in about.get(f, [])) or name.lower() in (n.lower() for n in about.get("brand_name", [])))

    for row in sorted(filter(fits, rows), key=rank)[:1]:
        about = row.get("openfda", {})
        sections = {k: [t for t in v if isinstance(t, str)] for k, v in row.items()
                    if isinstance(v, list) and v and not k.startswith("spl_") and not k.endswith("_table")}
        brand, generic = (about.get("brand_name") or [None])[0], (about.get("generic_name") or [name])[0]
        title = f"{brand} ({generic.lower()})" if brand and brand.lower() != generic.lower() else generic.capitalize()
        day = str(row.get("effective_time") or "")
        set_id = str(row.get("set_id") or "")
        if sections and re.fullmatch(r"[0-9a-fA-F-]{36}", set_id):
            return Found("openFDA", title, f"https://dailymed.nlm.nih.gov/dailymed/drugInfo.cfm?setid={set_id}", "", "en", sections,
                         f"{day[:4]}-{day[4:6]}-{day[6:8]}" if len(day) == 8 else None)
    return None


def _plain(text: str) -> str:
    text = re.sub(r"</(p|li|ul|h\d)>", "\n", text, flags=re.I)
    return re.sub(r"[ \t]+", " ", html.unescape(re.sub(r"<[^>]+>", "", text))).strip()


def medlineplus(topic: str) -> Found | None:
    """The health topic of MedlinePlus that fits best."""
    body = _get("https://wsearch.nlm.nih.gov/ws/query", {"db": "healthTopics", "term": topic, "retmax": "3"})
    if not body or "<!DOCTYPE" in body[:500] or "<!ENTITY" in body:
        return None
    try:
        documents = ET.fromstring(body.encode("utf-8")).findall(".//document")
    except ET.ParseError:
        return None
    for document in documents:
        parts = {}
        for content in document.findall("content"):
            parts.setdefault(content.get("name"), "".join(content.itertext()))
        title, text, url = _plain(parts.get("title", "")), _plain(parts.get("FullSummary", "")), document.get("url") or ""
        also = _plain(" ".join("".join(c.itertext()) for c in document.findall("content") if c.get("name") in ("title", "altTitle", "mesh")))
        if len(text) > 80 and url.startswith("https://medlineplus.gov/") and _shares_word(topic, also):
            return Found("MedlinePlus", title, url, text, "en")
    return None


def _shares_word(asked: str, text: str) -> bool:
    words = [w for w in re.findall(r"[a-z]{4,}", asked.lower()) if w not in _STOP]
    return not words or any(w[:6] in text.lower() for w in words)


def wikipedia(term: str, language: str, aspects: list[str] = (), sure: bool = False) -> tuple[Found | None, str | None]:
    """The medical article about a term, with its introduction and the parts the question asks about, and its English
    title. `sure`: the term was chosen by the model, so the title need not repeat it."""
    api = f"https://{language}.wikipedia.org/w/api.php"
    show = {"action": "query", "format": "json", "formatversion": "2", "prop": "extracts|langlinks|info|pageprops", "ppprop": "disambiguation", "explaintext": "1",
            "exsectionformat": "wiki", "lllang": "en" if language == "ar" else "ar", "inprop": "url"}

    def read(**params: str) -> list[dict]:
        pages = _json(api, {**show, **params}).get("query", {}).get("pages", [])
        return sorted((p for p in pages if len(p.get("extract") or "") >= 40 and "disambiguation" not in p.get("pageprops", {}) and about_health(p["extract"], bool(aspects) or sure)),
                      key=lambda p: p.get("index", 99))

    # the article of that name comes whole in one request; otherwise a search, and the page it finds
    page = next(iter(read(titles=term, redirects="1")), None)
    if page is None and language == "ar" and term.startswith("ال") and " " not in term:
        page = next(iter(read(titles=term[2:], redirects="1")), None)
    if page is None:
        asked = [normalize(w) for w in re.findall(r"[^\W\d_]{3,}", term)]
        asked = [w[2:] if w.startswith("ال") and len(w) > 5 else w for w in asked]

        def fits(found: dict) -> bool:
            title, start = normalize(found["title"]), normalize(found["extract"][:260])
            words = [w[2:] if w.startswith("ال") and len(w) > 5 else w for w in re.findall(r"[^\W\d_]{3,}", title)]
            return any(a in title or a in start or any(closeness(a, w) >= 0.75 for w in words) for a in asked)

        few = {"exintro": "1", "exlimit": "4"}
        some = read(generator="search", gsrsearch=term, gsrlimit="4", **few) or read(generator="prefixsearch", gpssearch=term, gpslimit="4", **few)
        page = next((p for p in some if sure or fits(p)), None)
        if page and aspects:
            page = next(iter(read(pageids=str(page["pageid"]))), page)
    if page is None:
        return None, None
    pieces = re.split(r"^(={2,4})\s*(.+?)\s*\1\s*$", page["extract"], flags=re.M)         # introduction, "==", heading, body, "==", heading, body
    other = next((link["title"] for link in page.get("langlinks", []) if link.get("title")), None)
    lead, more = (re.sub(r" {2,}", " ", _FOREIGN.sub("", t)).strip() for t in (pieces[0], _parts(pieces, aspects)))
    return Found("Wikipedia", page["title"], page.get("fullurl") or f"https://{language}.wikipedia.org/?curid={page['pageid']}", f"{lead}\n{more}".strip(), language, lead=lead), \
        other if language == "ar" else page["title"]


def _parts(pieces: list[str], aspects: list[str]) -> str:
    """The parts of an article whose headings fit the question."""
    out = []
    for aspect in aspects:
        levels = [len(level) for level, heading in zip(pieces[1::3], pieces[2::3], strict=False) if _HEADED[aspect].search(heading)]
        top, taking = min(levels, default=0), False                         # the main part, not a smaller one that mentions the word earlier
        for level, heading, body in zip(pieces[1::3], pieces[2::3], pieces[3::3], strict=False):
            body = " ".join(body.split())
            if taking and len(level) > top:                                 # a part below the one that fits
                out[-1] += f" {body}"
                continue
            taking = len(level) == top and bool(_HEADED[aspect].search(heading))
            if taking:
                out.append(f"{heading}: {body}")
    return "\n".join(dict.fromkeys(p[:1500] for p in out if len(p) > 40))


# Finding ------------------------------------------------------------------------------------------------

def subject(message: str) -> list[str]:
    """The words left when the question words are taken away."""
    plan = guess(message)
    return (plan.arabic or plan.topic or "").split()


def guess(message: str) -> Plan:
    """What a question is about, without a model."""
    if ARABIC.search(message):
        skip = {normalize(w) for w in FILLER} | _STOP_AR
        latin = [w for w in re.findall(r"[A-Za-z][A-Za-z\-]{2,}", message) if w.lower() not in _STOP]
        words = []
        for word in re.findall(r"[\u0621-\u064a]+", message):
            plain = normalize(word)
            bare = next((plain[len(p):] for p in ("لل", "بال", "وال", "ال") if plain.startswith(p) and len(plain) > len(p) + 2), plain)
            stem = re.sub(r"(ها|هم|ه|ك)$", "", bare)
            if len(plain) < 2 and not (words and normalize(words[-1]) == "فيتامين"):
                continue
            if {plain, bare, stem} & skip:
                continue
            words.append(word[1:] if word.startswith("لل") else word)
        if latin:
            return Plan(medicine=" ".join(latin[:3]), topic=" ".join(latin[:3]))
        return Plan(arabic=" ".join(words[:4]) or None)
    words = [w for w in re.findall(r"[A-Za-z][A-Za-z0-9\-]*", message) if w.lower() not in _STOP and len(w) > 2]
    phrase = " ".join(words[:4]) or None
    return Plan(medicine=phrase if phrase and len(words) <= 2 else None, topic=phrase)


def gather(plan: Plan, language: str, aspects: list[str] = (), sure: bool = False) -> list[Found]:
    """What the references say, best first. Each is asked at the same time, and the slow ones are left out."""
    if not plan or not get_settings().web_lookup:
        return []
    limit = get_settings().web_timeout_seconds + 2
    aspects = list(aspects)
    pool = ThreadPoolExecutor(max_workers=5)
    until = time.monotonic() + limit

    def wait(job):
        try:
            return job.result(timeout=max(0.05, until - time.monotonic())) if job else None
        except Late:
            return None
        except Exception:                                # an odd page must not lose the others
            logger.exception("A reference could not be read")
            return None

    try:
        english = plan.medicine or plan.topic
        arabic = None
        if plan.arabic and (language == "ar" or not english):
            arabic = pool.submit(wikipedia, plan.arabic, "ar", aspects, sure)
            if not english:                              # the Arabic article names the English one
                found = wait(arabic)
                english = found[1] if found else None
                until = time.monotonic() + limit
        here = wait(arabic)                              # one article is enough, in the language of the question
        jobs = {
            "label": pool.submit(us_label, plan.medicine or english, sure) if english and (plan.medicine or not plan.topic) else None,
            "topic": pool.submit(medlineplus, plan.topic or english) if english else None,
            "english": pool.submit(wikipedia, english, "en", aspects, sure) if english and not (here and here[0]) else None,
        }
        label, topic = wait(jobs["label"]), wait(jobs["topic"])
        first, second = wait(arabic), wait(jobs["english"])
        articles = [f[0] for f in (first, second) if f and f[0]]
        return [f for f in (label, topic, *articles) if f]
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def sentences(text: str, count: int, limit: int = 700) -> str:
    """The first sentences without an amount."""
    out, size = [], 0
    for line in text.split("\n"):
        for sentence in _SENTENCE.split(line.strip()):
            sentence = sentence.strip()
            if len(sentence) < 15 or _AMOUNT.search(sentence):
                continue
            if out and (len(out) >= count or size + len(sentence) > limit):
                return " ".join(out)
            out.append(sentence if len(sentence) <= limit else sentence[:limit].rsplit(" ", 1)[0] + "…")
            size += len(sentence)
    return " ".join(out)


def part(found: Found, aspect: str) -> str | None:
    """The text of an article under the heading that fits one aspect."""
    for line in found.text.split("\n"):
        heading, colon, body = line.partition(": ")
        if colon and len(heading) < 80 and _HEADED[aspect].search(heading) and len(body) > 25:
            return body
    return None
