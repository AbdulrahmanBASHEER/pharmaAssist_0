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

``names`` are what the search tries in the catalogue, in order: the brand as printed, then the
active ingredient, so a regional brand that is missing from the US catalogue still finds its
ingredient. Needs ``pip install -r requirements-photo.txt`` (onnxruntime, numpy, Pillow).
"""

from __future__ import annotations

import io
import json
import logging
from pathlib import Path

from ..config import get_settings
from .image_search import Candidate, NotConfigured, Recognition, RecognizerFailed, TesseractRecognizer

logger = logging.getLogger("pharmaassist")

DEFAULT_DIR = Path(__file__).resolve().parents[2] / "models" / "box-classifier"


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
