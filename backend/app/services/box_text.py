"""Which medicine a box is, from the print a recognizer read on it.

The lines come with their height, so the big print on the front counts most. A trade name is looked up among
the products in Palestine, the regional brands and the names on the US labels, with room for the slips a camera
makes (`PAN0OOL`, `Amoxi care`). The active ingredients printed on the box then have to agree: they settle which
product of a brand it is, and they stop a name that only looks similar.

The public demo does the same in the browser (`frontend/prototype/photo.js`); keep the two alike."""

import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from threading import Lock

from psycopg import Connection

from . import names, palestine
from .medicine_keys import key_of

# Words printed on many boxes that name no medicine
PACKAGING = frozenset("""tablet tablets tab tabs capsule capsules caps caplet caplets coated film filmcoated injection injectable solution suspension syrup cream ointment gel lotion drops
drop spray oral topical ophthalmic nasal eye ear sterile vial vials ampoule ampoules ampules prefilled syringe pen pack package packs strip strips blister box bottle bottles sachet sachets
granules powder suppositories suppository pessaries patch patches inhaler doses dose each contains contain containing content contents composition ingredient ingredients active inactive
strength extra maximum plus forte regular junior infants infant children childrens child kids adult adults baby rapid fast release extended prolonged delayed modified retard relief reliever
reducer pain fever cold flu cough sinus allergy headache antibiotic antihistamine analgesic antipyretic antacid nsaid only professional sample free sale hospital store below keep reach away
light moisture read leaflet label directions warnings warning caution before using made manufactured manufacturer distributed marketed company pharma pharmaceutical pharmaceuticals industries
laboratories laboratory limited ltd inc corp palestine israel jordan egypt india germany usa uk batch lot exp expiry date mfg price barcode reg number ndc usp bp eur rx prescription medicine
medicines drug drugs new formula sugar alcohol lactose flavor flavour flavored orange strawberry cherry mint lemon grape banana value size count easy open non drowsy day night long acting
hour hours action formula advanced original quick dissolve chewable effervescent dispersible soluble enteric gastro resistant hard soft liquid gels softgels liquigels compare unit package
hydrochloride hcl sodium potassium calcium sulfate sulphate phosphate acetate maleate tartrate citrate mesylate fumarate succinate besylate besilate bromide chloride nitrate anhydrous
monohydrate dihydrate trihydrate micronized equivalent base acid for and with the of from per mg mcg ml gm iu units patient patients pharmacist enclosed attention store temperature
susp scrub disk tm dye immune globulin human aid new improved taste compare choice best good sense total care health solutions packaged repackaged relieves treatment therapy sold not all use used intravenous intramuscular subcutaneous infusion recombinant live diluted must""".split())
_NEVER = frozenset("water citric alcohol glycerin glycerol sorbitol mannitol sucrose lactose starch gelatin talc paraffin".split())      # printed as excipients
_RARELY = frozenset(("glucose", "sodium chloride", "potassium chloride", "menthol", "camphor", "zinc oxide", "magnesium stearate", "caffeine", "immunoglobulin"))
_SHAPES = (("0", "o"), ("1", "l"), ("5", "s"), ("8", "b"), ("rn", "m"), ("vv", "w"), ("cl", "d"), ("i", "l"), ("|", "l"), ("ii", "ll"))
_WORD = re.compile(r"[A-Za-z0-9|]*[A-Za-z][A-Za-z0-9|]*|[ء-ي]+")
_TTL = 600
_lock = Lock()
_kept: dict = {"at": 0.0, "of": None, "vocabulary": None}


@dataclass
class Line:
    text: str
    height: float = 1.0             # of the print, in any unit
    sure: float = 1.0               # the recognizer's own score


@dataclass
class Name:
    shown: str                      # as people write it
    keys: set[str] = field(default_factory=set)
    here: bool = False              # on a list of products in Palestine


@dataclass
class Match:
    name: str
    key: str | None
    kind: str                       # brand, or ingredient when no trade name was read
    score: float
    agrees: bool = False            # the ingredients on the box are those of the name
    here: bool = False


def shape(text: str) -> str:
    """The word as a camera may confuse it: PAN0OOL and Panadol differ less this way."""
    text = text.lower()
    for a, b in _SHAPES:
        text = text.replace(a, b)
    return text


def _grams(text: str) -> set[str]:
    padded = f" {text} "
    return {padded[i:i + 3] for i in range(len(padded) - 2)}


class Vocabulary:
    """Every name a box can carry, found by its words or by nearly the same letters."""

    def __init__(self, conn: Connection):
        self.brands: dict[str, Name] = {}
        self.ingredients: dict[str, str] = {}             # as printed -> key
        self._gram: dict[str, set[str]] = defaultdict(set)
        for row in palestine._names(conn).values():
            if "+" not in row["ingredient_key"]:
                for word in (row["name_en"], row["ingredient_key"], row["name_ar"]):
                    self._ingredient(word, row["ingredient_key"])
        aliases = names._aliases(conn)
        for name, generic in names._cache["names"].items():
            key = key_of(generic)
            if not key:
                continue
            if "+" not in key:
                self._ingredient(generic, key)
            self._brand(name, key, False)
        for row in aliases.values():
            if row["kind"] in ("regional_brand", "catalogue_brand"):
                if key := key_of(row.get("ingredient") or row["target"]):
                    self._brand(row["alias"], key, False, whole=True)
        for (brand, ingredient) in set(names._missing().values()):
            self._brand(brand, key_of(ingredient), False, whole=True)
        for row in palestine.products(conn):
            self._brand(row["name"], row["ingredient_key"], True)
        for word in list(self.brands):
            if self.ingredients.get(word):                 # Ibuprofen tablets of a store are ibuprofen
                del self.brands[word]
        self.family = self._families()
        for word in (*self.brands, *self.ingredients, *PACKAGING):
            if len(word) >= 5 and not names.ARABIC.search(word):
                for gram in _grams(shape(word)):
                    self._gram[gram].add(word)

    def _ingredient(self, text: str, key: str) -> None:
        text = re.sub(r"\s*\(.*?\)", "", text or "").lower().strip()
        words = [w for w in _WORD.findall(names.normalize(text)) if w not in PACKAGING] or _WORD.findall(names.normalize(text))
        if words and len(" ".join(words)) >= 4:
            self.ingredients.setdefault(" ".join(words), key)

    def _brand(self, text: str, key: str | None, here: bool, whole: bool = False) -> None:
        every = words = _WORD.findall(names.normalize(text))
        while words and (len(words[0]) < 3 and not whole or re.fullmatch(r"\d.*", words[0])):
            words = words[1:]
        if not words:
            return
        plain = len(words) > 1 and (words[0] in PACKAGING or names.ordinary(words[0]) or words[0] in names._PLAIN)
        found = words if whole else words[:2] if plain else words[:1]
        word = " ".join(found)
        if len(word) < 3 or all(w in PACKAGING for w in found) or (len(found) == 1 and words[0] in names._PLAIN):
            return
        shown = " ".join([*every[:len(every) - len(words)], word])                             # "Q Fen", not "Fen"
        shown = shown if names.ARABIC.search(shown) else shown.title()
        entry = self.brands.setdefault(word, Name(shown))
        entry.shown = min(entry.shown, shown, key=len)
        if key:                                            # a name whose ingredients are not confirmed has none
            entry.keys.add(key)
        entry.here = entry.here or here

    def keys(self, name: str) -> set[str]:
        """The active ingredients a name stands for."""
        words = _WORD.findall(names.normalize(name))
        for size in range(len(words), 0, -1):
            word = " ".join(words[:size])
            if word in self.brands:
                return self.brands[word].keys
            if word in self.ingredients:
                return {self.ingredients[word]}
        return set()

    def _families(self) -> frozenset[str]:
        """Endings many ingredients share, like -prazole: for those nearly the same letters are not enough."""
        ends = defaultdict(int)
        for name in self.ingredients:
            if " " not in name and len(name) >= 8:
                ends[name[-5:]] += 1
        return frozenset(end for end, count in ends.items() if count >= 3)

    def near(self, word: str) -> list[tuple[str, float]]:
        """Names with nearly these letters, best first. None when a packaging word is as near."""
        seen, code = defaultdict(int), shape(word)
        grams = _grams(code)
        for gram in grams:
            for name in self._gram.get(gram, ()):
                seen[name] += 1
        out = []
        for name, shared in seen.items():
            if shared * 5 >= len(grams) * 2 and abs(len(name) - len(word)) <= 2:
                ratio = SequenceMatcher(None, code, shape(name)).ratio()
                least = 0.92 if name in self.ingredients and name[-5:] in self.family else 0.88 if len(word) <= 6 else 0.84
                if ratio >= least:
                    out.append((name, ratio))
        out.sort(key=lambda n: (-n[1], n[0] not in PACKAGING))
        return [] if out and out[0][0] in PACKAGING else [n for n in out if n[0] not in PACKAGING][:4]


def vocabulary(conn: Connection) -> Vocabulary:
    products = palestine.products(conn)
    with _lock:
        if _kept["vocabulary"] and _kept["of"] is products and time.monotonic() - _kept["at"] < _TTL:
            return _kept["vocabulary"]
    built = Vocabulary(conn)
    with _lock:
        _kept.update(at=time.monotonic(), of=products, vocabulary=built)
    return built


def _spans(words: list[str]):
    for size in (3, 2, 1):
        for start in range(len(words) - size + 1):
            yield start, size, words[start:start + size]


def read(conn: Connection, lines: list[Line], limit: int = 4) -> list[Match]:
    """The medicines these lines name, the likeliest first."""
    known = vocabulary(conn)
    lines = [line for line in lines if line.text.strip() and line.sure >= 0.5]
    if not lines:
        return []
    tallest = max(line.height for line in lines) or 1.0
    brands: dict[str, float] = {}
    guessed: set[str] = set()                                # names that were not read letter by letter
    printed: dict[str, float] = {}                          # ingredient key -> how surely it was read
    for i, line in enumerate(lines):
        text = re.sub(r"(?<=[A-Za-z]{4})(?=\d+ ?(?:mg|mcg|ml|g|%))", " ", re.sub(r"['’]s\b", "", line.text))     # Rosulip20mg
        words = [names.normalize(w) for w in _WORD.findall(text) if len(w) > 1]
        size = 0.45 + 0.55 * min(1.0, line.height / tallest)
        for start, count, span in _spans(words):
            for word, joined in {(" ".join(span), 1.0), ("".join(span), 1.0 if count == 1 else 0.96)}:
                if len(word) < 3:
                    continue
                arabic = bool(names.ARABIC.search(word))
                options = [word, *names._bare(word)] if arabic and count == 1 else [word]
                hit = next((w for w in options if w in known.ingredients), None)
                if hit:
                    printed[known.ingredients[hit]] = max(printed.get(known.ingredients[hit], 0), joined * size)
                    continue
                hit = next((w for w in options if w in known.brands), None)
                if hit and len(hit) == 3 and (len(words) > 1 or line.height < 0.8 * tallest):
                    continue                                 # three letters are a name only when they stand alone in big print
                if hit and not (count == 1 and (hit in PACKAGING or names.ordinary(hit) and line.height < 0.6 * tallest)):
                    brands[hit] = max(brands.get(hit, 0), joined * size * (0.8 if names.ordinary(hit) else 1))
                    guessed.discard(hit)
                elif not arabic and len(word) >= 5 and (count == 1 or joined < 1) and not all(w in PACKAGING for w in span) and not names.ordinary(word):
                    for name, ratio in known.near(word):
                        if name in known.ingredients:
                            key = known.ingredients[name]
                            printed[key] = max(printed.get(key, 0), ratio * joined * size)
                        elif not names.ordinary(name):
                            if name not in brands and ratio < 1:
                                guessed.add(name)
                            brands[name] = max(brands.get(name, 0), (ratio - 0.12) * joined * size)
    out: list[Match] = []
    have = {k for k, v in printed.items() if v >= 0.4}
    have = {k for k in have if k not in _NEVER | _RARELY} or have - _NEVER
    for word, score in brands.items():
        name = known.brands[word]
        parts = {key: set(key.split("+")) for key in name.keys}
        key = max(sorted(parts), key=lambda k: (len(parts[k] & have) / max(1, len(parts[k] | have)), -len(parts[k])), default=None)
        agrees = bool(key and parts[key] & have)
        if not agrees and (word in guessed and score < 0.7 or all(w in PACKAGING or names.ordinary(w) for w in word.split()) and " " in word):
            continue                                         # a guess needs the ingredient to back it, and so does "sleep aid"
        if agrees:
            score += 0.35 * len(parts[key] & have) / len(parts[key])
        elif have and key or len(parts) >= 4:
            score *= 0.45                                    # the box names other ingredients, or the name is a shop's own brand
        out.append(Match(name.shown, key if len(name.keys) == 1 or agrees else None, "brand", round(score, 3), agrees, name.here))
    out.sort(key=lambda m: -m.score)
    if have and not (out and out[0].agrees):
        top = max(printed[k] for k in have)
        key = "+".join(sorted(k for k in have if printed[k] >= 0.6 * top and not any(k != o and set(k.split()) < set(o.split()) for o in have)))
        out.append(Match(key.replace("+", " + "), key, "ingredient", round(0.5 + 0.3 * max(printed.values()), 3), True))
        out.sort(key=lambda m: -m.score)
    best = out[0].score if out else 0
    return [m for m in out if m.score >= max(0.42, 0.45 * best)][:limit]
