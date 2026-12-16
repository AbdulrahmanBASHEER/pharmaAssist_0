# Search by photo

On the Medication search page, **Search by photo** lets someone take or choose a photo of a medicine box instead of typing its name. They can also drop a photo on the search bar or paste one into the search field.

```
photo ──▶ the app shrinks it to 1600 px (JPEG) ──▶ POST /api/medicines/search-by-image
      ──▶ the recognizer reads the box ──▶ names are matched in the approved catalogue
      ──▶ the app puts the best name in the search field and shows the normal results
```

The photo is only held in memory for the request. Nothing stores it.

## How the server reads a photo

The *recognizer* is the part that looks at the photo. It is chosen with `IMAGE_RECOGNIZER`:

| Value | What reads the photo |
| --- | --- |
| `auto` (default) | The trained box classifier, with Tesseract for packs it doesn't know, once `requirements-photo.txt` is installed; Tesseract alone until then |
| `ocr` | Tesseract OCR reads the print on the box, in English and Arabic. Needs the `tesseract` program on the server |
| `none` | Photo search is off. The page says it isn't set up |
| `package.module:Name` | **Your model.** See below |

`GET /api/health` reports which one is working in `photo_search` (`ocr`, your model's name, or `off`).

Install Tesseract for the default:

- Ubuntu or Debian: `sudo apt install tesseract-ocr tesseract-ocr-ara`
- macOS: `brew install tesseract tesseract-lang`
- Windows: the installer from UB Mannheim (github.com/UB-Mannheim/tesseract/wiki), with Arabic ticked, then add its folder to `PATH`

OCR is a baseline. It works well on a flat, sharp photo of the front of the box and less well on curved, shiny or tilted packs. That gap is where your own model comes in.

## The trained box classifier (recommended)

`model/train_box_classifier.ipynb` trains an EfficientNet-B0 classifier in Google Colab on 3,900 phone photos of 150 packs sold in Egypt (*Mobile-Captured Pharmaceutical Medication Packages*, Cairo University, CC BY 4.0), and exports `model.onnx` and `labels.json`. The trained model is in `backend/models/box-classifier/` (99.1% top-1, 100% top-3 on held-out test photos). To use it:

1. `pip install -r backend/requirements-photo.txt` (onnxruntime, numpy, Pillow).
2. Restart the API with `IMAGE_RECOGNIZER=auto` (the default). Health shows `box-classifier+ocr`.

To retrain, run the notebook (see [model/README.md](../model/README.md)) and replace the two files with its output.

For each photo the classifier names the pack when it is at least `PHOTO_MIN_CONFIDENCE` sure (0.5). `backend/models/pack_names.json` gives each of the 150 packs the names to search, active ingredients first, so `Brufen` finds ibuprofen even though the US catalogue has no Brufen. It overrides the names in `labels.json`, so a wrong name is fixed by editing that file and restarting the API, without retraining (`model/PACK_NAMES.md` has the same list with sources, for review). Tesseract reads the print of every photo as well, so a pack the classifier was never trained on is still found by its text. The page shows how sure the classifier was. `PHOTO_MODEL_DIR` points at another model folder, and `app.services.photo_models:BoxClassifier` uses the classifier alone.

A classifier only recognises packs it has seen. To add one, give it a folder of 20 or more phone photos in step 2b of the notebook and train again.

## Plugging in your model

Write a class with a `recognize` method, put it anywhere the backend can import it, and point `IMAGE_RECOGNIZER` at it:

```python
# backend/app/photo_model.py
class BoxModel:
    name = "box-classifier-v1"          # shown in /api/health and in each response

    def __init__(self):
        ...                              # load the model once; this runs on the first photo

    def recognize(self, image: bytes, content_type: str):
        ...                              # image is the JPEG, PNG or WebP file's bytes
```

```bash
IMAGE_RECOGNIZER=app.photo_model:BoxModel
```

`recognize` can answer in either of two ways.

**A model that recognises products** (an image classifier or detector trained on box photos) returns names, best first, with confidences from 0 to 1:

```python
return [("Tylenol Extra Strength", 0.91), ("Tylenol 8 HR Arthritis Pain", 0.05)]
```

**A model that reads text** (OCR, such as EasyOCR or PaddleOCR) returns what it read as one string, one line per line of print, the biggest print first:

```python
return "TYLENOL\nExtra Strength\nAcetaminophen 500 mg"
```

You can also return `Recognition(names=[Candidate(name, confidence)])` or `Recognition(text=...)` from `app.services.image_search`.

Your model never needs the catalogue's IDs. The server searches the catalogue for each name it gets (the first name that finds a product wins; spelling-only guesses are ignored), or for the names it finds in the text. In text, the biggest print counts most, packaging words such as "caplets" or "pain reliever" are ignored, and Arabic names and regional brands (`بنادول`, `Panadol`) are kept as printed so the search can explain which ingredient they stand for.

If the model fails to load, photo search answers `503` (not set up) and the error is in the server log. If `recognize` raises, that photo gets `422` (couldn't be read). The rest of the API keeps working either way.

### Example: a classifier exported to ONNX

A template, not a tested part of the project. It needs `onnxruntime`, `numpy` and `Pillow`, and a `labels.txt` with one product name per line in the model's output order. Match the preprocessing to how you trained the model.

```python
import io
from pathlib import Path

import numpy as np
import onnxruntime as ort
from PIL import Image

HERE = Path(__file__).parent


class BoxModel:
    name = "box-classifier-onnx"

    def __init__(self):
        self.session = ort.InferenceSession(str(HERE / "box_model.onnx"))
        self.input = self.session.get_inputs()[0].name
        self.labels = (HERE / "labels.txt").read_text(encoding="utf-8").splitlines()

    def recognize(self, image: bytes, content_type: str):
        picture = Image.open(io.BytesIO(image)).convert("RGB").resize((224, 224))
        x = (np.asarray(picture, dtype=np.float32) / 255 - [0.485, 0.456, 0.406]) / [0.229, 0.224, 0.225]
        x = x.transpose(2, 0, 1)[None].astype(np.float32)
        logits = self.session.run(None, {self.input: x})[0][0]
        p = np.exp(logits - logits.max()); p /= p.sum()
        top = p.argsort()[::-1][:5]
        return [(self.labels[i], float(p[i])) for i in top if p[i] >= 0.05]
```

### Example: EasyOCR for Arabic and English print

```python
import easyocr


class EasyOcr:
    name = "easyocr"

    def __init__(self):
        self.reader = easyocr.Reader(["ar", "en"])

    def recognize(self, image: bytes, content_type: str):
        found = self.reader.readtext(image)                     # [(box, text, confidence), ...]
        height = lambda box: max(y for _, y in box) - min(y for _, y in box)
        lines = sorted((r for r in found if r[2] >= 0.3), key=lambda r: -height(r[0]))
        return "\n".join(text for _, text, _ in lines)
```

## Training data for your own classifier

- Name each class exactly as the product is named in the catalogue (search for it on the Medication search page), so every prediction finds its product.
- Take photos the way people will: phone camera, front of the box, different light, angles, distances and backgrounds. Several dozen photos per product is a sensible start, more for packs that look alike.
- Keep some photos aside for testing, and measure how often the right product is first (top-1) and in the first three (top-3).
- Return only confident predictions. The page shows the first name that finds a product and offers the others as chips, and it always tells the person to check the name against their pack.
- Photos of people's own medicines are personal. Collect training photos with consent; the API itself never keeps them.

## API

`POST /api/medicines/search-by-image?limit=20`, with the photo as the request body and `Content-Type: image/jpeg`, `image/png` or `image/webp`. Up to `IMAGE_MAX_BYTES` (8 MB); `IMAGE_RATE_PER_MINUTE` (20) photos per minute per IP address.

```json
{
  "recognizer": "ocr",
  "read_text": "TYLENOL\nExtra Strength\nAcetaminophen 500 mg",
  "candidates": [],
  "query": "TYLENOL Extra Strength",
  "alternatives": ["Acetaminophen"],
  "count": 7,
  "results": [{ "display_name": "Tylenol Extra Strength", "match_kind": "exact_name", "...": "..." }]
}
```

`query` is null when nothing on the photo matched a medicine. `candidates` lists the names a product model returned. Errors: `400` empty body, `413` too large, `415` not a JPEG, PNG or WebP, `422` the recognizer failed on this photo, `429` too many photos, `503` photo search not set up.

## Tests

`backend/tests/test_photo_search.py` runs the whole path with stand-in models from `tests/photo_fakes.py` (a classifier, OCR text, an Arabic box, the classifier with OCR on a known and an unknown pack, a model that crashes and models that fail to load), `tests/test_photo_models.py` checks the ONNX classifier's preprocessing and labels with a stand-in session when `requirements-photo.txt` is installed, plus real Tesseract on `tests/fixtures/box-tylenol-extra-strength.png` when it is installed. To test your model the same way, add a test that sets `IMAGE_RECOGNIZER` to it and posts a few real box photos.
