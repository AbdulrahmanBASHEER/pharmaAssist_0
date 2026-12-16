"""The team's box classifier, and the classifier with OCR as a fallback.

Use with ``IMAGE_RECOGNIZER``:

- ``app.services.photo_models:ClassifierWithOcr``: the classifier names the pack when it is sure,
  and Tesseract reads the print as well, so a pack the classifier was never trained on can still be
  found by its text. Recommended.
- ``app.services.photo_models:BoxClassifier``: the classifier alone.

The model folder (``PHOTO_MODEL_DIR``, default ``backend/models/box-classifier``) holds what the
training notebook in ``model/`` exports:

- ``model.onnx``: takes ``1 x 3 x H x W`` float32 images, returns one score per class
- ``labels.json``: ``{"input": {"size": 224, "mean": [...], "std": [...]},
  "classes": [{"label": "Brufen 30 tablets", "names": ["Brufen", "Ibuprofen"]}, ...]}``

``names`` are what the search tries in the catalogue, in order. ``backend/models/pack_names.json``
(or a ``pack_names.json`` beside the model, which wins) overrides them per pack with the active
ingredients first, so a regional brand that is missing from the US catalogue still finds its
medicine. Fix a name there; no retraining is needed. Needs ``pip install -r requirements-photo.txt`` (onnxruntime, numpy, Pillow).
"""

from __future__ import annotations

import io
import json
import logging
import re
from pathlib import Path

from ..config import get_settings
from .image_search import Candidate, NotConfigured, Recognition, RecognizerFailed, TesseractRecognizer

logger = logging.getLogger("pharmaassist")

DEFAULT_DIR = Path(__file__).resolve().parents[2] / "models" / "box-classifier"
PACK_NAMES = DEFAULT_DIR.parent / "pack_names.json"

_FORM_WORDS = {"tablets", "tablet", "tabs", "caplets", "capsules", "capsule", "syrup", "cream", "ointment", "gel",
               "sachets", "sachet", "vial", "vials", "ampoules", "drops", "spray", "solution", "suspension", "oral",
               "mouth", "wash", "elixir", "lotion", "nan", "usp", "film", "coated", "tape", "emulgel", "powder"}


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def brand_of(label: str) -> str:
    """The brand part of a pack label: the words before the first number or dosage form."""
    words = []
    for word in label.split():
        if re.search(r"\d", word) or word.lower() in _FORM_WORDS:
            break
        words.append(word)
    return " ".join(words) or label.split()[0]


def load_pack_names(*files: Path) -> tuple[dict, dict]:
    """Search names per pack label and per brand, from the pack_names.json files that exist.
    Later files win."""
    by_label, by_brand = {}, {}
    for file in files:
        if not file or not Path(file).is_file():
            continue
        try:
            packs = json.loads(Path(file).read_text(encoding="utf-8")).get("packs", {})
        except (ValueError, AttributeError) as exc:
            logger.warning("Photo search: %s is not valid JSON (%s); ignoring it", file, exc)
            continue
        for label, entry in packs.items():
            names = [n for n in (entry.get("names") or []) if isinstance(n, str) and n.strip()]
            if not names:
                continue
            by_label[_key(label)] = names
            by_brand.setdefault(_key(entry.get("brand") or brand_of(label)), names)
    return by_label, by_brand


def apply_pack_names(classes: list[dict], by_label: dict, by_brand: dict) -> int:
    """Give each class the names listed for its label, or else for its brand. Returns how many changed."""
    changed = 0
    for entry in classes:
        names = by_label.get(_key(entry["label"])) or by_brand.get(_key(brand_of(entry["label"])))
        if names:
            entry["names"] = list(names)
            changed += 1
    return changed


class BoxClassifier:
    name = "box-classifier"

    def __init__(self, model_dir: str | Path | None = None, session=None):
        settings = get_settings()
        folder = Path(model_dir or settings.photo_model_dir or DEFAULT_DIR)
        labels_file = folder / "labels.json"
        if not labels_file.is_file():
            raise NotConfigured(f"No labels.json in {folder}. Train the model with model/train_box_classifier.ipynb")
        meta = json.loads(labels_file.read_text(encoding="utf-8"))
        self.classes = meta["classes"]
        changed = apply_pack_names(self.classes, *load_pack_names(PACK_NAMES, folder / "pack_names.json"))
        logger.info("Photo search: %d of %d packs take their names from pack_names.json", changed, len(self.classes))
        spec = meta.get("input", {})
        self.size = int(spec.get("size", 224))
        self.mean = spec.get("mean", [0.485, 0.456, 0.406])
        self.std = spec.get("std", [0.229, 0.224, 0.225])
        self.min_confidence = settings.photo_min_confidence
        try:
            import numpy as np
            from PIL import Image, ImageOps
        except ImportError as exc:
            raise NotConfigured("Install the photo model packages: pip install -r requirements-photo.txt") from exc
        self._np, self._Image, self._ImageOps = np, Image, ImageOps
        if session is None:
            if not (folder / "model.onnx").is_file():
                raise NotConfigured(f"No model.onnx in {folder}")
            try:
                import onnxruntime as ort
            except ImportError as exc:
                raise NotConfigured("Install the photo model packages: pip install -r requirements-photo.txt") from exc
            session = ort.InferenceSession(str(folder / "model.onnx"), providers=["CPUExecutionProvider"])
        self.session = session
        self.input_name = session.get_inputs()[0].name

    def _tensor(self, image: bytes):
        np = self._np
        try:
            picture = self._Image.open(io.BytesIO(image))
            picture = self._ImageOps.exif_transpose(picture).convert("RGB")
        except Exception as exc:
            raise RecognizerFailed("The photo could not be opened") from exc
        picture = picture.resize((self.size, self.size), self._Image.BILINEAR)   # as in training: the whole photo
        x = (np.asarray(picture, dtype=np.float32) / 255.0 - np.array(self.mean, np.float32)) / np.array(self.std, np.float32)
        return x.transpose(2, 0, 1)[None].astype(np.float32)

    def predict(self, image: bytes, top: int = 3) -> list[tuple[dict, float]]:
        np = self._np
        scores = np.asarray(self.session.run(None, {self.input_name: self._tensor(image)})[0], dtype=np.float64).reshape(-1)
        if scores.shape[0] != len(self.classes):
            raise RecognizerFailed(f"The model gives {scores.shape[0]} scores for {len(self.classes)} labels")
        p = np.exp(scores - scores.max())
        p /= p.sum()
        order = p.argsort()[::-1][:top]
        return [(self.classes[i], float(p[i])) for i in order]

    def names(self, image: bytes) -> list[Candidate]:
        """The pack's names when the model is sure enough; nothing otherwise."""
        best = self.predict(image)
        if not best or best[0][1] < self.min_confidence:
            return []
        out: list[Candidate] = []
        for entry, prob in best:
            if prob < max(0.1, self.min_confidence / 3):
                break
            for name in entry.get("names") or [entry["label"]]:
                if name and all(c.name.lower() != name.lower() for c in out):
                    out.append(Candidate(name, round(prob, 3)))
        return out

    def recognize(self, image: bytes, content_type: str) -> Recognition:
        return Recognition(names=self.names(image))


class ClassifierWithOcr:
    name = "box-classifier+ocr"

    def __init__(self):
        self.classifier = BoxClassifier()
        try:
            self.ocr = TesseractRecognizer()
        except NotConfigured:
            logger.warning("Photo search: Tesseract is not installed, so packs the classifier doesn't know can't be read")
            self.ocr = None

    def recognize(self, image: bytes, content_type: str) -> Recognition:
        names = self.classifier.names(image)
        text = ""
        if self.ocr is not None:
            try:
                text = self.ocr.recognize(image, content_type).text
            except RecognizerFailed:
                if not names:
                    raise
        return Recognition(names=names, text=text)
