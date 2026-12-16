"""Search the catalogue from a photo of a medicine box.

A *recognizer* looks at the photo and says what is on the box. It can answer in one of two ways:

- product names it recognised, best first, each with a confidence (a trained image classifier or
  detector): ``Recognition(names=[Candidate("Tylenol Extra Strength", 0.93), ...])``
- the text it read, one line per line of print, the biggest print first (OCR):
  ``Recognition(text="TYLENOL\\nExtra Strength\\nAcetaminophen 500 mg")``

The search then finds those names in the approved catalogue, so a recognizer never has to know the
catalogue's identifiers. The photo is only held in memory for the request; nothing is stored.

Pick the recognizer with ``IMAGE_RECOGNIZER``:

- ``auto`` (default): the trained box classifier with OCR (``photo_models.ClassifierWithOcr``) when
  its files and ``requirements-photo.txt`` are installed, otherwise ``ocr``.
- ``ocr``: Tesseract OCR, English plus Arabic when installed. Needs the ``tesseract``
  program on the server; without it photo search reports that it is not set up.
- ``none``: photo search is off.
- ``package.module:name``: your own model. ``name`` is a class or a function that takes no
  arguments and returns an object with ``recognize(image: bytes, content_type: str)``. It is
  created once, on the first photo. ``recognize`` may return a ``Recognition``, a list of
  ``(name, confidence)`` pairs or names, or a string of read text. See docs/photo-search.md.
"""

from __future__ import annotations

import csv
import importlib
import io
import logging
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from functools import lru_cache
from threading import Lock

from psycopg import Connection

from ..config import get_settings
from . import catalogue, names

logger = logging.getLogger("pharmaassist")

IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
_MAX_NAMES = 5
_MAX_TEXT = 4000
# words printed on many boxes that never name a medicine by themselves
_PACKAGING = set("""extra strength maximum max plus forte regular junior children childrens adult adults rapid fast
    release extended original advanced liquid gel gels liquigels caplets caplet tablets tablet tabs capsules capsule
    softgels softgel coated film chewable cream ointment syrup suspension drops spray oral mg ml mcg pain reliever
    relief fever reducer reducers nsaid count pack value size new formula sugar free dye night day""".split())


@dataclass
class Candidate:
    name: str
    confidence: float | None = None


@dataclass
class Recognition:
    names: list[Candidate] = field(default_factory=list)
    text: str = ""


class NotConfigured(RuntimeError):
    """Photo search has no working recognizer on this server."""


class RecognizerFailed(RuntimeError):
    """The recognizer raised or returned something unusable."""


# ---------------------------------------------------------------- recognizers


class TesseractRecognizer:
    """OCR baseline: reads the print on the box. Two page layouts are tried (sparse text, which
    suits packaging, and automatic) and their lines merged, tallest print first."""

    name = "ocr"

    def __init__(self, binary: str | None = None, timeout: float = 20.0):
        self.binary = binary or shutil.which("tesseract")
        if not self.binary:
            raise NotConfigured("The tesseract program is not installed on this server")
        self.timeout = timeout
        self.languages = self._languages()

    def _languages(self) -> str:
        try:
            out = subprocess.run([self.binary, "--list-langs"], capture_output=True, text=True,
                                 timeout=self.timeout).stdout
        except (OSError, subprocess.SubprocessError) as exc:
            raise NotConfigured(f"tesseract could not be started: {exc}") from exc
        installed = {line.strip() for line in out.splitlines()[1:]}
        if "eng" not in installed:
            raise NotConfigured("tesseract has no English language data (eng)")
        return "eng+ara" if "ara" in installed else "eng"

    def _lines(self, image: bytes, psm: int) -> list[tuple[str, float]]:
        try:
            run = subprocess.run([self.binary, "stdin", "stdout", "-l", self.languages, "--psm", str(psm), "tsv"],
                                 input=image, capture_output=True, timeout=self.timeout)
        except subprocess.TimeoutExpired as exc:
            raise RecognizerFailed("Reading the photo took too long") from exc
        if run.returncode != 0:
            raise RecognizerFailed("The photo could not be read: " + run.stderr.decode(errors="ignore")[:200])
        lines: dict[tuple, list[tuple[str, int]]] = {}
        reader = csv.DictReader(io.StringIO(run.stdout.decode(errors="ignore")), delimiter="\t",
                                quoting=csv.QUOTE_NONE)
        for row in reader:
            word = (row.get("text") or "").strip()
            try:
                conf, height = float(row.get("conf") or -1), int(row.get("height") or 0)
            except ValueError:
                continue
            if not word or conf < 40 or not re.search(r"[A-Za-z؀-ۿ0-9]", word):
                continue
            key = (row["block_num"], row["par_num"], row["line_num"])
            lines.setdefault(key, []).append((word, height))
        out = []
        for words in lines.values():
            text = " ".join(w for w, _ in words)
            heights = sorted(h for _, h in words)
            out.append((text, heights[len(heights) // 2]))
        return out

    def recognize(self, image: bytes, content_type: str) -> Recognition:
        best: dict[str, tuple[str, float]] = {}
        for psm in (11, 3):
            for text, height in self._lines(image, psm):
                key = re.sub(r"\W+", " ", text.lower()).strip()
                if key and (key not in best or height > best[key][1]):
                    best[key] = (text, height)
        ordered = sorted(best.values(), key=lambda item: -item[1])
        return Recognition(text="\n".join(text for text, _ in ordered))


_recognizer_lock = Lock()


@lru_cache
def _load(spec: str):
    if spec == "none":
        raise NotConfigured("Photo search is switched off (IMAGE_RECOGNIZER=none)")
    if spec == "ocr":
        return TesseractRecognizer()
    if spec == "auto":
        # The trained box classifier (with OCR) when its files and packages are there, else OCR alone
        try:
            from .photo_models import ClassifierWithOcr
            return ClassifierWithOcr()
        except NotConfigured as exc:
            logger.info("Photo search: using OCR alone (%s)", exc)
            return TesseractRecognizer()
    module_name, _, attr = spec.partition(":")
    if not module_name or not attr:
        raise NotConfigured(f"IMAGE_RECOGNIZER must be ocr, none or package.module:name, not {spec!r}")
    try:
        factory = getattr(importlib.import_module(module_name), attr)
        recognizer = factory()
    except Exception as exc:  # the team's model failing to load must not take the API down
        logger.exception("Photo search model %s failed to load", spec)
        raise NotConfigured(f"The photo model {spec} could not be loaded: {exc}") from exc
    if not callable(getattr(recognizer, "recognize", None)):
        raise NotConfigured(f"{spec} has no recognize(image, content_type) method")
    return recognizer


def get_recognizer():
    with _recognizer_lock:
        return _load(get_settings().image_recognizer.strip())


def recognizer_status() -> str:
    """For /api/health: the recognizer's name, or "off" with no working recognizer."""
    try:
        recognizer = get_recognizer()
    except NotConfigured:
        return "off"
    return str(getattr(recognizer, "name", None) or get_settings().image_recognizer)


def _normalize(result) -> Recognition:
    if isinstance(result, Recognition):
        recognition = result
    elif isinstance(result, str):
        recognition = Recognition(text=result)
    elif isinstance(result, (list, tuple)):
        names = []
        for item in result:
            if isinstance(item, Candidate):
                names.append(item)
            elif isinstance(item, str):
                names.append(Candidate(item))
            elif isinstance(item, (list, tuple)) and item and isinstance(item[0], str):
                names.append(Candidate(item[0], float(item[1]) if len(item) > 1 and item[1] is not None else None))
            else:
                raise RecognizerFailed(f"Unexpected item from the photo model: {item!r}")
        recognition = Recognition(names=names)
    else:
        raise RecognizerFailed(f"Unexpected result from the photo model: {type(result).__name__}")
    recognition.names = [c for c in recognition.names if c.name and c.name.strip()][:_MAX_NAMES]
    recognition.text = (recognition.text or "")[:_MAX_TEXT]
    return recognition


# ---------------------------------------------------------------- from what was read to the catalogue


def _from_names(conn: Connection, candidates: list[Candidate], limit: int) -> list[dict]:
    """Every recognised name that finds something, best first."""
    found = []
    for candidate in candidates:
        rows, _ = names.search(conn, candidate.name.strip(), limit)   # regional brands go by their ingredient
        if rows and rows[0]["match_kind"] != "similar_name":   # a spelling guess is too weak here
            found.append({"query": candidate.name.strip(), "confidence": candidate.confidence, "results": rows})
    return found


def _from_text(conn: Connection, text: str, limit: int) -> list[dict]:
    """Names found in the read text. Lines come biggest print first, so a name in the bigger print
    (the brand on the front) ranks above one in the small print, whatever kind of match it is."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return []
    prominence: dict[str, int] = {}
    line_words = [set(re.findall(r"\w+", line.lower())) for line in lines]
    for rank, words in enumerate(line_words):
        for word in words:
            prominence.setdefault(word, len(lines) - rank)
    top_two = line_words[0] | (line_words[1] if len(line_words) > 1 else set())
    typed: dict[str, tuple[str, int]] = {}   # English target -> (name as printed, its prominence)
    for alias in names.terms_in_text(conn, "\n".join(lines)):
        rank = max((prominence.get(w, 0) for w in re.findall(r"\w+", alias["typed"].lower())), default=0)
        target = alias["target"].lower()
        if target not in typed or rank > typed[target][1]:
            typed[target] = (alias["typed"], rank)
    rows = catalogue.resolve_in_text(conn, "\n".join(lines), limit=40)
    terms: dict[str, tuple] = {}
    for row in rows:
        term = row["term"]
        words = re.findall(r"\w+", term.lower())
        if set(words) <= _PACKAGING:
            continue
        if set(words) <= set(prominence) and not (   # (Arabic names arrive as English targets: never skipped)
                any(set(words) <= lw for lw in line_words) or set(words) <= top_two):
            continue   # a name split over two lines only counts for the brand line and the line under it
        if row["match_kind"] == "similar_name" or (
                row["match_kind"] == "brand_variant" and not row["matched_name"].lower().startswith(term.lower())):
            continue   # packaging words ("caplets", "pain reliever") inside other products' names are noise
        shown_rank = max(max((prominence.get(w, 0) for w in words), default=0), typed.get(term.lower(), ("", 0))[1])
        key = (-shown_rank, catalogue._ORDER.index(row["match_kind"]),
               -len(words), -float(row["score"]))
        if term.lower() not in terms or key < terms[term.lower()][0]:
            terms[term.lower()] = (key, term)
    found, taken = [], []
    for _, term in sorted(terms.values()):
        words = set(re.findall(r"\w+", term.lower()))
        if any(words <= earlier for earlier in taken):   # "TYLENOL" adds nothing after "TYLENOL Extra Strength"
            continue
        results = catalogue.search(conn, term, limit)
        if results:
            # an Arabic name or regional brand on the box is shown as printed ("بنادول"); the text
            # search explains which English ingredient it stands for
            word_rank = max((prominence.get(w, 0) for w in words), default=0)
            shown = typed[term.lower()][0] if typed.get(term.lower(), ("", 0))[1] > word_rank else None
            found.append({"query": shown or term, "confidence": None, "results": results})
            taken.append(words)
        if len(found) == 4:
            break
    return found


def search(conn: Connection, image: bytes, content_type: str, limit: int = 20) -> dict:
    recognizer = get_recognizer()
    try:
        recognition = _normalize(recognizer.recognize(image, content_type))
    except (NotConfigured, RecognizerFailed):
        raise
    except Exception as exc:
        logger.exception("The photo model raised while reading a photo")
        raise RecognizerFailed("The photo model could not read this photo") from exc
    found = _from_names(conn, recognition.names, limit) if recognition.names else []
    if not found and recognition.text:
        found = _from_text(conn, recognition.text, limit)
    best = found[0] if found else None
    results = best["results"] if best else []
    return {
        "recognizer": str(getattr(recognizer, "name", None) or get_settings().image_recognizer),
        "read_text": recognition.text.strip() or None,
        "candidates": [{"name": c.name.strip(), "confidence": c.confidence} for c in recognition.names],
        "query": best["query"] if best else None,
        "alternatives": [f["query"] for f in found[1:]],
        "count": len(results),
        "results": results,
    }
