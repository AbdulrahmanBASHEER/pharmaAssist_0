# Search by photo

On the Medication search page, **Search by photo** lets someone take or choose a photo of a medicine box instead of typing its name. They can also drop a photo on the search bar or paste one into the search field.

```
photo ──▶ the app shrinks it to 1600 px (JPEG) ──▶ POST /api/medicines/search-by-image
      ──▶ the reader finds the lines of print ──▶ they are compared with the names we know
      ──▶ the app puts the name in the search field and shows the normal results
```

On the demo page there is no server, so the same reader runs in the browser (`frontend/prototype/photo.js`). It also takes over when the server answers `503`. The photo then never leaves the device. The first photo downloads about 15 MB, which the browser keeps.

The server only holds the photo in memory for the request. Nothing stores it.

## How a box is read

1. **The print.** PP-OCRv6 small finds each line and reads it, with its height and how sure it is. A photo turned on its side or upside down is turned back.
2. **The name.** `backend/app/services/box_text.py` compares the lines with every trade name and ingredient in the Palestinian and Israeli lists and the US catalogue. Bigger print counts more, one or two misread letters are allowed in a long name, and packaging words ("tablets", "pain relief") never count.
3. **The check.** The ingredients printed on the box are read too. When they are those of the name, the page says that the two agree.

When no name is found, the page says so and asks for a clearer photo or the name in words. It does not guess.

`photo.js` does steps 2 and 3 in the same way. `database/palestine/build_demo.py` writes the names it uses (`photo/names.json`), so run it after a change to the data or to `box_text.py`.

### How well it works

Measured on 31 December 2026:

| Photos | Before (Tesseract) | Server | Browser |
| --- | --- | --- | --- |
| 100 pictures of packs changed to look like phone photos (tilt, blur, shadow, background) | 27 right | 95 right, 5 with no answer | 93 right, 6 with no answer |
| 100 drawn boxes with Palestinian and Israeli names | not measured | 99 right | 97 right, 3 with only the ingredient right |

These are not real phone photos of boxes bought here, so expect less on curved, shiny or worn packs. Handwriting and Arabic or Hebrew print are not read: the Latin name on the box is what counts. The next step is a test on a few dozen real photos.

## Learning a box that was not known

When no name is found, or the person says that the name is wrong, the page asks for the name on the box. If they also tick that they agree, the photo is kept:

```
photo + name + consent ──▶ app.box_photos (waiting) ──▶ review.html: someone with a pharmacist account checks it
      ──▶ the name and its ingredient go to app.learned_names: the search, the assistant and the box reader know them
      ──▶ the photo is remembered: the same box is suggested next time, also when its print cannot be read
```

- **Nothing is kept without consent**, and nothing is learned without a review: a wrong name on a medicine can harm someone. A refused photo is deleted. A photo goes with the account of the person who gave it. The place and time that a phone writes into a photo are taken out first.
- **The review page** is `prototype/review.html`, also in the account menu of a pharmacist or admin. It uses `/api/staff/box-photos`.
- **Knowing the box again.** The box classifier turns a photo into 150 numbers, and photos of one box give nearly the same numbers, also a box it was not trained on. Measured on 31 December 2026 with changed pictures of 200 packs, from one photo each: 45% were known again and none was named wrongly, and none of 200 other packs was taken for one of them. So the page shows it as a suggestion to compare with the box, never as an answer. It needs `requirements-photo.txt`.
- **Training with the photos.** `python -m app.cli export-photos --to photos` writes the approved photos in one folder for each name, as step 2b of `model/train_box_classifier.ipynb` takes them. Train again after 20 or more photos of a box.

The public demo has no server, so it cannot keep photos.

## Choosing what reads the photo

`IMAGE_RECOGNIZER` decides:

| Value | What reads the photo |
| --- | --- |
| `auto` (default) | The print reader and the trained box classifier together, once `requirements-photo.txt` is installed. Without it, Tesseract |
| `ocr` | The print reader alone, or Tesseract when `requirements-photo.txt` is not installed |
| `none` | Photo search is off on the server |
| `package.module:Name` | **Your model.** See below |

`GET /api/health` reports which one is working in `photo_search`.

`pip install -r backend/requirements-photo.txt` installs the reader (rapidocr, onnxruntime, OpenCV, numpy and Pillow). Its networks come inside the package, so nothing more is downloaded. If neither it nor Tesseract is there, the server answers `503` and the page reads the photo in the browser.

## The trained box classifier

`model/train_box_classifier.ipynb` trains an EfficientNet-B0 classifier in Google Colab on 3,900 phone photos of 150 packs sold in Egypt (*Mobile-Captured Pharmaceutical Medication Packages*, Cairo University, CC BY 4.0), and exports `model.onnx` and `labels.json`. The trained model is in `backend/models/box-classifier/` (99.1% top-1, 100% top-3 on held-out test photos). To use it:

1. `pip install -r backend/requirements-photo.txt`.
2. Restart the API with `IMAGE_RECOGNIZER=auto` (the default). Health shows `box-classifier+ocr`.

To retrain, run the notebook (see [model/README.md](../model/README.md)) and replace the two files with its output.

The print decides. The classifier knows 150 packs, and on photos of other packs it was at least half sure of a wrong one 30 times in 300. So it names a pack by itself only when it is at least 0.9 sure and the print named nothing. When both name the same medicine, the answer says so (`basis: both`). `backend/models/pack_names.json` gives each of the 150 packs the names to search, active ingredients first. It overrides the names in `labels.json`, so a wrong name is fixed by editing that file and restarting the API, without retraining (`model/PACK_NAMES.md` has the same list with sources, for review). `PHOTO_MODEL_DIR` points at another model folder, and `app.services.photo_models:BoxClassifier` uses the classifier alone.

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
  "recognizer": "box-classifier+ocr",
  "read_text": "TYLENOL\nExtra Strength\nAcetaminophen 500 mg",
  "candidates": [],
  "query": "Tylenol Extra Strength",
  "basis": "print",
  "ingredient": "acetaminophen",
  "ingredients_agree": true,
  "alternatives": ["Acetaminophen"],
  "count": 7,
  "results": [{ "display_name": "Tylenol Extra Strength", "match_kind": "exact_name", "...": "..." }]
}
```

`query` is null when nothing on the photo matched a medicine. `results` can be empty when `query` is not: many products here have no US label, and the page then shows what the Palestinian and Israeli lists have. `basis` says what named it: `print`, `model` or `both`. `candidates` lists the names a product model returned. Errors: `400` empty body, `413` too large, `415` not a JPEG, PNG or WebP, `422` the recognizer failed on this photo, `429` too many photos, `503` photo search not set up.

## Tests

`backend/tests/test_photo_search.py` runs the whole path with stand-in models from `tests/photo_fakes.py` (a classifier, OCR text, an Arabic box, the classifier with OCR on a known and an unknown pack, a model that crashes and models that fail to load), `tests/test_photo_models.py` checks the ONNX classifier's preprocessing and labels with a stand-in session when `requirements-photo.txt` is installed, `tests/test_box_text.py` checks which medicine the lines of print name, plus the real reader on `tests/fixtures/box-tylenol-extra-strength.png` when it is installed. To test your model the same way, add a test that sets `IMAGE_RECOGNIZER` to it and posts a few real box photos.
