# Box classifier files

Put the two files exported by `model/train_box_classifier.ipynb` here:

- `model.onnx`
- `labels.json`

Then set `IMAGE_RECOGNIZER=app.services.photo_models:ClassifierWithOcr` in `backend/.env`, install `requirements-photo.txt`, and restart the API. `GET /api/health` should report `"photo_search": "box-classifier+ocr"`. Another folder can be used with `PHOTO_MODEL_DIR`.

## The names each pack is searched by

`backend/models/pack_names.json` lists, for each of the 150 dataset packs, the names the search tries in the catalogue, active ingredients first (the catalogue uses US names, so `Acetaminophen`, not paracetamol). It replaces the names in `labels.json` for every pack it lists, matched by label, or by brand when the label differs. To fix a name, edit that file and restart the API; no retraining is needed. A `pack_names.json` placed here, beside the model, wins over it.

`model/PACK_NAMES.md` is the same list as a table for review, with the source of each row. Rows marked **confirm** came from general knowledge; have a pharmacist check them.
