# The photo search model

`train_box_classifier.ipynb` trains the classifier behind **Search by photo** in Google Colab and exports `model.onnx` and `labels.json` for `backend/models/box-classifier/`. The names each pack is searched by come from `backend/models/pack_names.json` (reviewed in `PACK_NAMES.md`), not from the notebook, so they can be corrected without training again.

1. Open the notebook in Colab: File → Upload notebook, or open it from GitHub with File → Open notebook → GitHub.
2. Runtime → Change runtime type → T4 GPU, then Runtime → Run all.
3. Check the test accuracy in step 6 and the names table in step 3.
4. Unzip the downloaded `box-classifier.zip` into `backend/models/box-classifier/`, then follow step 9 of the notebook.

It trains on *Mobile-Captured Pharmaceutical Medication Packages* (Abdelmaksoud, Gadallah and Asad, Cairo University; Mendeley Data, doi:10.17632/bjy2svvmn8.1; CC BY 4.0): 3,900 phone photos of 150 packs sold in Egypt. The classifier only knows those packs, plus any you add in step 2b. Everything else is found by reading the print with OCR, so keep Tesseract installed. How the backend uses the model is in [docs/photo-search.md](../docs/photo-search.md).
