# Box classifier files

The trained model is here: `model.onnx` and `labels.json`, exported by `model/train_box_classifier.ipynb` (EfficientNet-B0, 150 packs, 99.1% top-1 and 100% top-3 on the 13% of photos held out for testing).

To use it, install the packages and restart the API:

```
pip install -r requirements-photo.txt
```

With the default `IMAGE_RECOGNIZER=auto`, the API then uses the classifier with OCR as a fallback, and `GET /api/health` reports `"photo_search": "box-classifier+ocr"`. Without the packages it uses OCR alone. To use a newly trained model, replace the two files. Another folder can be used with `PHOTO_MODEL_DIR`.

## The names each pack is searched by

`backend/models/pack_names.json` lists, for each of the 150 dataset packs, the names the search tries in the catalogue, active ingredients first (the catalogue uses US names, so `Acetaminophen`, not paracetamol). It replaces the names in `labels.json` for every pack it lists, matched by label, or by brand when the label differs. To fix a name, edit that file and restart the API; no retraining is needed. A `pack_names.json` placed here, beside the model, wins over it.

`model/PACK_NAMES.md` is the same list as a table for review, with the source of each row. Rows marked **confirm** came from general knowledge; have a pharmacist check them.
