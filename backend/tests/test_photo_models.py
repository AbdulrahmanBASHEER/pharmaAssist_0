"""The ONNX box classifier's preprocessing and label handling, with a stand-in ONNX session.
Skipped where the photo model packages (requirements-photo.txt) are not installed."""

import io
import json

import pytest

np = pytest.importorskip("numpy")
Image = pytest.importorskip("PIL.Image")

from app.services.image_search import NotConfigured, RecognizerFailed  # noqa: E402
from app.services import photo_models  # noqa: E402
from app.services.photo_models import BoxClassifier  # noqa: E402

CLASSES = [{"label": "Adol 24 caplets", "names": ["Adol", "Acetaminophen"]},
           {"label": "Brufen 30 tablets", "names": ["Brufen", "Ibuprofen"]},
           {"label": "Cataflam 20 tablets", "names": ["Cataflam", "Diclofenac"]}]


class Session:
    def __init__(self, logits):
        self.logits, self.seen = np.array([logits], dtype=np.float32), None

    def get_inputs(self):
        return [type("Input", (), {"name": "image"})()]

    def run(self, outputs, feeds):
        self.seen = feeds["image"]
        return [self.logits]


def photo(w=640, h=480):
    buf = io.BytesIO()
    Image.new("RGB", (w, h), (200, 30, 40)).save(buf, "JPEG")
    return buf.getvalue()


@pytest.fixture(autouse=True)
def no_shipped_names(monkeypatch, tmp_path_factory):
    """These tests check labels.json alone; test_pack_names.py covers the shipped names file."""
    monkeypatch.setattr(photo_models, "PACK_NAMES", tmp_path_factory.mktemp("none") / "pack_names.json")


@pytest.fixture
def folder(tmp_path):
    (tmp_path / "labels.json").write_text(json.dumps({"input": {"size": 160}, "classes": CLASSES}), encoding="utf-8")
    return tmp_path


def test_sure_prediction_gives_brand_then_ingredient(folder):
    session = Session([0.0, 6.0, 1.0])
    model = BoxClassifier(folder, session=session)
    names = model.names(photo())
    assert [c.name for c in names] == ["Brufen", "Ibuprofen"]
    assert names[0].confidence > 0.9
    assert session.seen.shape == (1, 3, 160, 160) and session.seen.dtype == np.float32


def test_unsure_prediction_gives_nothing(folder):
    assert BoxClassifier(folder, session=Session([1.0, 1.1, 1.05])).names(photo()) == []


def test_second_class_is_offered_when_close(folder):
    model = BoxClassifier(folder, session=Session([2.0, 2.4, -3.0]))
    model.min_confidence = 0.4
    names = model.names(photo())
    assert [c.name for c in names] == ["Brufen", "Ibuprofen", "Adol", "Acetaminophen"]


def test_wrong_model_or_photo(folder, tmp_path_factory):
    with pytest.raises(RecognizerFailed):
        BoxClassifier(folder, session=Session([1.0, 2.0])).names(photo())
    with pytest.raises(RecognizerFailed):
        BoxClassifier(folder, session=Session([0.0, 6.0, 1.0])).names(b"not an image")
    with pytest.raises(NotConfigured):
        BoxClassifier(tmp_path_factory.mktemp("empty"))
    with pytest.raises(NotConfigured):
        BoxClassifier(folder)   # labels but no model.onnx


def test_names_file_beside_the_model_wins(folder, monkeypatch):
    shipped = folder / "shipped.json"
    shipped.write_text(json.dumps({"packs": {"Brufen 30 tablets": {"names": ["Ibuprofen", "Brufen"]}}}))
    monkeypatch.setattr(photo_models, "PACK_NAMES", shipped)
    (folder / "pack_names.json").write_text(json.dumps({"packs": {
        "Cataflam 20 tablets": {"names": ["Diclofenac potassium"]}}}))
    model = BoxClassifier(folder, session=Session([0.0, 6.0, 1.0]))
    assert [c.name for c in model.names(photo())] == ["Ibuprofen", "Brufen"]
    assert model.classes[2]["names"] == ["Diclofenac potassium"]
    assert model.classes[0]["names"] == ["Adol", "Acetaminophen"]   # not listed: labels.json stays
