# Box classifier files

Put the two files exported by `model/train_box_classifier.ipynb` here:

- `model.onnx`
- `labels.json`

Then set `IMAGE_RECOGNIZER=app.services.photo_models:ClassifierWithOcr` in `backend/.env`, install `requirements-photo.txt`, and restart the API. `GET /api/health` should report `"photo_search": "box-classifier+ocr"`. Another folder can be used with `PHOTO_MODEL_DIR`.
