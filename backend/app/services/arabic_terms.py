"""What people type in Arabic, beyond `pharma_api.name_aliases`: brand names as they are pronounced,
needs such as `صداع` or `حموضة`, well-known medicines the catalogue does not have, and spelling that
only sounds right. Everything is matched after `names.normalize`."""

import csv
import re
from difflib import SequenceMatcher
from pathlib import Path

# English search term -> names people use for it. Brands here have that active ingredient.
BRANDS: dict[str, str] = {
    "acetaminophen": "بنادول، بانادول، باندول، أكامول، اكمول، أدول، سيتامول، ريفانين، فيفادول، تايلينول، تيلينول، باراسيتامول، بارسيتامول، براسيتمول",
    "ibuprofen": "بروفين، بروفن، بروفين 400، بروفين 600، أدفيل، نوروفين، تروفين، أرتوفين، ايبوفين، موترين، ايبوبروفين، ايبروفين",
    "naproxen": "نابروكسين، نابروسين، نكسين، أليف، ناروسين",
    "aspirin": "أسبرين، اسبيرين، أسبرين بروتكت، كارديو أسبرين، ميكروبيرين، اسبوسيد، جوسبرين",
    "amoxicillin and clavulanate potassium": "أوغمنتين، اوجمنتين، اوقمنتين، اوغمانتين، أموكسيكلاف، اموكلان، كلافامكس",
    "amoxicillin": "أموكسيسيلين، اموكسيل، موكسيبين",
    "azithromycin": "أزيثروميسين، زيثروماكس، زيتروماكس، أزيميكس، ازينيل، أزي ونس",
    "cephalexin": "سيفالكسين، كفلكس، كيفلكس، سيفوريل، اوسبكسين",
    "doxycycline": "دوكسيسايكلين، فيبراميسين، دوكسي، دوكسيلين",
    "omeprazole": "أوميبرازول، لوسيك، أومبراديكس، اوميبرادكس، جاسترازول، ريسك، اوميز",
    "pantoprazole": "بانتوبرازول، كونترولوك، كنترولوك، بروتونكس، بانتوزول",
    "famotidine": "فاموتيدين، بيبسيد، فاموتين، فامودين",
    "cetirizine": "سيتيريزين، زيرتك، زرتك، زيرتيك، سيتريزين، هستازين، زودك",
    "loratadine": "لوراتادين، كلاريتين، كلارتين، لوراتين، لوراستين، لوريداي",
    "fexofenadine": "فيكسوفينادين، تلفاست، تيلفاست، اليجرا، أليغرا",
    "diphenhydramine": "ديفينهيدرامين، بينادريل، بنادريل",
    "albuterol": "فنتولين، فينتولين، سالبوتامول، بخاخ فنتولين، بخاخ الازرق، البخاخ الازرق",
    "amlodipine": "أملوديبين، نورفاسك، املور، املوديبين",
    "losartan": "لوسارتان، كوزار، لوتار، اوكاسار",
    "lisinopril": "ليسينوبريل، زستريل، زيستريل، تنسوبريل",
    "valsartan": "فالسارتان، ديوفان",
    "telmisartan": "تيلميسارتان، ميكارديس",
    "olmesartan": "أولميسارتان، اولمتك",
    "atorvastatin": "أتورفاستاتين، ليبيتور، ليبتور",
    "rosuvastatin": "روزوفاستاتين، كريستور، كرستور، روسوفاستاتين",
    "clopidogrel": "كلوبيدوغريل، بلافيكس، بلافكس، كلوبيدوجرل",
    "warfarin": "وارفارين، كومادين، كومدين، وورفارين",
    "metformin": "ميتفورمين، جلوكوفاج، غلوكوفاج، قلوكوفاج، جلوكوفاج اكس ار، سيدوفاج، ميتفورال",
    "sitagliptin": "سيتاغليبتين، جانوفيا",
    "sitagliptin and metformin hydrochloride": "جانوميت، جانومت",
    "glipizide": "غليبيزيد، مينيدياب",
    "levothyroxine": "ليفوثيروكسين، التروكسين، ألتروكسين، يوثيروكس، ثيروكسين، تيروكسين",
    "sertraline": "سيرترالين، زولوفت، لوسترال",
    "fluoxetine": "فلوكسيتين، بروزاك، بروزك، فلوتين",
    "gabapentin": "غابابنتين، جابابنتين، نيورونتين، نيرونتين، قابابنتين، جابتين",
    "ondansetron": "أوندانسيترون، زوفران، زوفرن، دانسيت",
    "prednisone": "بريدنيزون",
    "pseudoephedrine": "سودوإيفيدرين، سودافيد",
    "dextromethorphan": "ديكستروميثورفان",
    "guaifenesin": "غوايفينيسين، ميوسينكس",
}

# A need -> the words people use, and the ingredients whose labels name that use
NEEDS: list[tuple[str, str, tuple[str, ...]]] = [
    ("الصداع", "صداع، وجع راس، الم راس، راسي بوجعني، راسي يوجعني، شقيقه، صداع نصفي، headache, migraine", ("acetaminophen", "ibuprofen", "naproxen", "aspirin")),
    ("الألم", "مسكن، مسكنات، مسكن الم، وجع، الم، الام، pain, pain relief, painkiller", ("acetaminophen", "ibuprofen", "naproxen", "aspirin")),
    ("ألم الأسنان", "وجع اسنان، الم اسنان، وجع سن، ضرسي بوجعني، وجع ضرس، toothache", ("ibuprofen", "acetaminophen", "naproxen")),
    ("ألم الظهر والعضلات", "وجع ظهر، الم ظهر، وجع عضلات، الم عضلات، شد عضلي، وجع مفاصل، الم مفاصل، back pain, muscle pain", ("ibuprofen", "naproxen", "acetaminophen")),
    ("آلام الدورة", "وجع الدوره، الم الدوره، الام الدوره، مغص الدوره، دوره شهريه، period pain, menstrual cramps", ("ibuprofen", "naproxen", "acetaminophen")),
    ("الحرارة", "حراره، سخونه، سخونيه، حمى، خافض حراره، خافض للحراره، fever", ("acetaminophen", "ibuprofen")),
    ("الرشح والإنفلونزا", "رشح، زكام، انفلونزا، نزله برد، برد، فلو، cold, flu, cold and flu", ("dextromethorphan", "pseudoephedrine", "acetaminophen")),
    ("السعال", "سعال، كحه، قحه، سعله، بلغم، شراب كحه، cough", ("dextromethorphan", "guaifenesin")),
    ("احتقان الأنف", "احتقان، انف مسدود، انسداد الانف، جيوب، جيوب انفيه، congestion, sinus", ("pseudoephedrine", "phenylephrine")),
    ("الحساسية", "حساسيه، عطس، عطاس، حكه، شرى، ارتكاريا، حساسيه الربيع، allergy, hives, itching", ("cetirizine", "loratadine", "fexofenadine", "diphenhydramine")),
    ("الحموضة والارتجاع", "حموضه، حرقه، حرقان، حرقه معده، حرقان معده، ارتجاع، ارتداد مريء، معده، قرحه، قرحه معده، heartburn, acid reflux, reflux", ("omeprazole", "famotidine", "pantoprazole")),
    ("الغثيان والتقيؤ", "غثيان، استفراغ، تقيؤ، قيء، ترجيع، لعيان، دوخه وغثيان، nausea, vomiting", ("ondansetron",)),
    ("ضغط الدم", "ضغط، ضغط الدم، ضغط دم، ارتفاع الضغط، ضغط مرتفع، blood pressure, hypertension", ("amlodipine", "losartan", "lisinopril", "valsartan")),
    ("السكري", "سكري، سكر، سكر الدم، السكر، سكري النوع الثاني، diabetes, blood sugar", ("metformin", "sitagliptin", "glipizide")),
    ("الكوليسترول", "كوليسترول، كولسترول، كلسترول، كسترول، كولستيرول، دهون، دهون الدم، دهنيات، cholesterol", ("atorvastatin", "rosuvastatin")),
    ("الالتهابات البكتيرية", "مضاد حيوي، مضادات حيويه، انتيبيوتيك، التهاب بكتيري، antibiotic, infection", ("amoxicillin", "azithromycin", "cephalexin", "doxycycline")),
    ("الربو وضيق النفس", "ربو، ضيق نفس، ضيق تنفس، ازمه، بخاخ، بخاخ ربو، asthma, wheezing", ("albuterol",)),
    ("الغدة الدرقية", "غده، الغده، غده درقيه، خمول الغده، قصور الغده، thyroid, hypothyroidism", ("levothyroxine",)),
    ("الجلطات", "مميع، مميع دم، مميعات، جلطه، جلطات، تجلط، blood thinner, blood clots", ("warfarin", "clopidogrel", "aspirin")),
    ("الاكتئاب والقلق", "اكتئاب، قلق، وسواس، هلع، توتر، depression, anxiety", ("sertraline", "fluoxetine")),
    ("ألم الأعصاب والصرع", "اعصاب، الم اعصاب، وجع اعصاب، التهاب اعصاب، صرع، حزام ناري، nerve pain, seizures", ("gabapentin",)),
    ("الكورتيزون", "كورتيزون، كورتزون، كرتيزون، cortisone, steroid", ("prednisone",)),
    ("النوم", "نوم، ارق، منوم، مش عارف انام، قله نوم، insomnia, sleep", ("diphenhydramine",)),
    ("الإسهال", "اسهال، معي اسهال، diarrhea, diarrhoea", ("loperamide", "bismuth subsalicylate")),
    ("الإمساك", "امساك، ملين، ملينات، مسهل، constipation, laxative", ("bisacodyl",)),
    ("الفطريات", "فطريات، فطر، التهاب فطري، fungal infection", ("fluconazole", "terbinafine")),
    ("ديدان الأمعاء", "ديدان، دود، دودة، worms", ("mebendazole",)),
    ("النقرس", "نقرس، نقرص، داء الملوك، يوريك، gout, uric acid", ("allopurinol",)),
    ("لدغات الحشرات والحكة الموضعية", "لدغه، لدغات، قرصه، قرصه حشره، كريم حكه، insect bites", ("diphenhydramine hcl and zinc acetate",)),
]

# Names people know that no US label carries. Read as their ingredient when the catalogue has a label of it,
# and otherwise said plainly instead of "nothing found"
MISSING: dict[tuple[str, str], str] = {
    ("Nexium", "esomeprazole"): "نيكسيوم، نكسيوم، نيكسوم، إيسوميبرازول، ايزوميبرازول",
    ("Voltaren", "diclofenac"): "فولتارين، فولترين، ديكلوفيناك، كتافلام، كاتافلام",
    ("Flagyl", "metronidazole"): "فلاجيل، فلاجل، ميترونيدازول",
    ("Optalgin", "metamizole (dipyrone)"): "اوبتالجين، أوبتلجين، نوفالجين، نوفلجين",
    ("Buscopan", "hyoscine butylbromide"): "بوسكوبان، باسكوبان",
    ("Motilium", "domperidone"): "موتيليوم، موتليوم، دومبيريدون",
    ("Cipro", "ciprofloxacin"): "سيبرو، سيبروفلوكساسين، سبروفلوكساسين",
    ("Concor", "bisoprolol"): "كونكور، بيسوبرولول",
    ("Lasix", "furosemide"): "لازكس، لاسيكس، فوروسيميد",
    ("Xanax", "alprazolam"): "زاناكس، زانكس، البرازولام",
    ("Lyrica", "pregabalin"): "ليريكا، لاريكا، بريجابالين",
    ("Tramal", "tramadol"): "ترامال، ترامادول",
    ("Celebrex", "celecoxib"): "سيليبركس، سلبركس",
    ("Aerius", "desloratadine"): "ايريوس، اريوس، ديسلوراتادين",
    ("Singulair", "montelukast"): "سنجولير، سينجولير، مونتيلوكاست",
    ("Imodium", "loperamide"): "ايموديوم، اموديوم، لوبراميد",
    ("Insulin", "insulin"): "انسولين، أنسولين، لانتوس، نوفورابيد",
    ("Zinnat", "cefuroxime"): "زينات، سيفوروكسيم",
    ("Viagra", "sildenafil"): "فياجرا، فياغرا، سيلدينافيل",
}

# Words around the name in a search such as "بدي دواء للصداع" or "شو بدائل بروفين"
FILLER = frozenset("""دواء دوا ادويه علاج علاجات حبوب حبه حبات شراب كريم اريد بدي بدنا عايز ابغى ابي احتاج شو ما ماهو ماهي هو هي هل اسم اسماء
عن معلومات سعر استخدام استخدامات استعمال استعمالات فوائد اضرار اثار الاثار الجانبيه جانبيه بديل بدائل جرعه كيف في من مع على ممكن احسن افضل
نوع انواع شي اشي اعطيني اعطني لو سمحت عندي عنده عندها عند معي وجعني ابحث بحث دور دورلي لقيلي شديد قوي خفيف كثير كتير للكبار للاطفال اطفال طفل""".split())

_SPLIT = re.compile(r"\s*[،,]\s*")


def terms(text: str) -> list[str]:
    return [t for t in _SPLIT.split(text) if t]


# Brands sold in Palestine, each with the source that names it. `catalogue_term` is what its labels are
# searched by; `names` checks whether the catalogue has one.
def _table(file: str) -> list[dict[str, str]]:
    with (Path(__file__).parents[3] / "data" / "palestine" / file).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


LOCAL_BRANDS = _table("brands.csv")
LEAFLET_BRANDS = frozenset(re.split(r"[ \-]", row["name"].lower())[0] for row in _table("leaflets.csv"))     # their company publishes a leaflet


def ingredient_names() -> list[tuple[str, list[str]]]:
    """Each single ingredient's key with its names in the national formulary and in Arabic."""
    from .medicine_keys import key_of
    out = [(key_of(r["name_en"]), [r["name_en"], r["name_ar"]]) for r in _table("ingredients.csv")]
    out += [(r["ingredient_key"], [r["ingredient_key"], r["name_ar"]]) for r in _table("names_ar.csv")]
    return [(key, [w for word in words if (w := re.sub(r"\s*\(.*?\)", "", word).strip().lower()) and len(w) >= 4]) for key, words in out if key and "+" not in key]


WELL_KNOWN = frozenset(brand.lower() for brand, _ in MISSING)

# What a medicine without a label here is for, in a few words: its general group, not advice
GROUPS: dict[str, tuple[str, str]] = {ingredient: (english, arabic) for ingredients, english, arabic in (
    ("bisacodyl", "Laxative for constipation", "ملين للإمساك"),
    ("loperamide", "For diarrhoea", "للإسهال"),
    ("bismuth subsalicylate", "For upset stomach and diarrhoea", "لاضطراب المعدة والإسهال"),
    ("sulfamethoxazole and trimethoprim|ofloxacin|cefuroxime|ciprofloxacin|clarithromycin|erythromycin|cefdinir",
     "Antibiotic for bacterial infections", "مضاد حيوي للالتهابات البكتيرية"),
    ("metronidazole", "For some bacterial and parasite infections", "لبعض الالتهابات البكتيرية والطفيلية"),
    ("fluconazole|ketoconazole|terbinafine", "For fungal infections", "للالتهابات الفطرية"),
    ("mebendazole", "For intestinal worms", "لديدان الأمعاء"),
    ("enalapril|captopril|valsartan|candesartan|valsartan and hydrochlorothiazide", "For high blood pressure", "لارتفاع ضغط الدم"),
    ("atenolol|bisoprolol|propranolol|carvedilol", "Beta blocker for blood pressure and the heart", "من حاصرات بيتا لضغط الدم والقلب"),
    ("furosemide|spironolactone|amiloride hydrochloride and hydrochlorothiazide", "Diuretic (water tablet)", "مدر للبول"),
    ("amiodarone", "For irregular heartbeat", "لعدم انتظام ضربات القلب"),
    ("isosorbide mononitrate", "To prevent angina (chest pain)", "للوقاية من الذبحة الصدرية"),
    ("dexamethasone", "Corticosteroid", "من الكورتيزونات"),
    ("haloperidol", "Antipsychotic", "مضاد للذهان"),
    ("betahistine", "For Ménière's disease and vertigo", "لداء منيير والدوار"),
    ("lorazepam|alprazolam", "Sedative for anxiety", "مهدئ للقلق"),
    ("glimepiride|glyburide|sitagliptin", "For type 2 diabetes", "للسكري من النوع الثاني"),
    ("insulin", "For diabetes", "للسكري"),
    ("esomeprazole", "Lowers stomach acid", "لتقليل حموضة المعدة"),
    ("diclofenac|celecoxib", "Anti-inflammatory painkiller", "مسكن ومضاد للالتهاب"),
    ("metamizole (dipyrone)", "For pain and fever", "للألم والحرارة"),
    ("hyoscine butylbromide", "For stomach cramps", "لمغص البطن"),
    ("domperidone", "For nausea and vomiting", "للغثيان والتقيؤ"),
    ("pregabalin", "For nerve pain and epilepsy", "لألم الأعصاب والصرع"),
    ("tramadol", "Opioid painkiller", "مسكن أفيوني"),
    ("desloratadine", "For allergies", "للحساسية"),
    ("montelukast", "For asthma and allergies", "للربو والحساسية"),
    ("sildenafil", "For erectile dysfunction", "لضعف الانتصاب"),
) for ingredient in ingredients.split("|")}


# --- names that sound alike -------------------------------------------------------------------
_AR_SOUND = {**dict.fromkeys("بپ", "b"), **dict.fromkeys("تطث", "t"), **dict.fromkeys("جغقكگ", "k"), **dict.fromkeys("سصزش", "s"),
             **dict.fromkeys("دضذظ", "d"), **dict.fromkeys("فڤ", "f"), "ل": "l", "م": "m", "ن": "n", "ر": "r", "خ": "k", "ح": "h"}
_LATIN_PAIRS = (("ph", "f"), ("th", "t"), ("ch", "k"), ("ck", "k"), ("sh", "s"), ("ce", "s"), ("ci", "s"), ("cy", "s"), ("x", "ks"))
_LATIN_SOUND = {**dict.fromkeys("bp", "b"), "t": "t", **dict.fromkeys("ckqgj", "k"), **dict.fromkeys("sz", "s"), "d": "d",
                **dict.fromkeys("fv", "f"), "l": "l", "m": "m", "n": "n", "r": "r"}


def sound(text: str) -> str:
    """The consonants as they are heard, so `نيكسيوم` and `Nexium` (or `جلوكوفاج` and `غلوكوفاج`) meet."""
    text = text.lower()
    if re.search(r"[a-z]", text):
        for a, b in _LATIN_PAIRS:
            text = text.replace(a, b)
        out = "".join(_LATIN_SOUND.get(c, "") for c in text)
    else:
        out = "".join(_AR_SOUND.get(c, "") for c in text)
    return re.sub(r"(.)\1+", r"\1", out)


def closeness(a: str, b: str) -> float:
    return SequenceMatcher(None, a, b).ratio()


_LETTERS = {"ا": "a", "أ": "a", "إ": "i", "آ": "a", "ب": "b", "ت": "t", "ث": "th", "ج": "g", "ح": "h", "خ": "kh", "د": "d", "ذ": "d", "ر": "r", "ز": "z", "س": "s", "ش": "sh",
            "ص": "s", "ض": "d", "ط": "t", "ظ": "z", "ع": "a", "غ": "g", "ف": "f", "ق": "k", "ك": "k", "ل": "l", "م": "m", "ن": "n", "ه": "h", "ة": "a", "و": "o", "ي": "i", "ى": "a",
            "ء": "", "ئ": "i", "ؤ": "o"}


def spelled_alike(arabic: str, latin: str) -> float:
    """How closely an Arabic word spells a trade name, vowels included: أركوكسيا and Arcoxia give 1.0."""
    arabic = re.sub("^[اأإ](?=[يو])", "", arabic)         # the alif only carries the vowel: ايبمول is Ibumol
    written = "".join(_LETTERS.get(c, "") for c in arabic)
    name = latin.lower()
    for a, b in (("ch", "k"), ("ph", "f"), ("ck", "k"), ("x", "ks"), ("ce", "se"), ("ci", "si"), ("cy", "si"), ("c", "k"), ("q", "k"), ("p", "b"), ("v", "f"), ("j", "g"),
                 ("y", "i"), ("ee", "i"), ("u", "o"), ("e", "i")):
        name = name.replace(a, b)
    return closeness(re.sub(r"(.)\1", r"\1", written), re.sub(r"(.)\1", r"\1", name))
