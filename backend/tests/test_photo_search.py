import shutil
from pathlib import Path

import pytest

from app.config import get_settings
from app.services import image_search

BOX = (Path(__file__).parent / "fixtures" / "box-tylenol-extra-strength.png").read_bytes()
URL = "/api/medicines/search-by-image"


@pytest.fixture
def recognizer(monkeypatch):
    """Switch IMAGE_RECOGNIZER for one test."""

    def use(spec: str, **env):
        monkeypatch.setenv("IMAGE_RECOGNIZER", spec)
        for key, value in env.items():
            monkeypatch.setenv(key, value)
        get_settings.cache_clear()
        image_search._load.cache_clear()

    yield use
    monkeypatch.undo()
    get_settings.cache_clear()
    image_search._load.cache_clear()


def post(client, body=BOX, content_type="image/png"):
    return client.post(URL, content=body, headers={"Content-Type": content_type})


def test_a_model_that_names_products(client, recognizer):
    recognizer("tests.photo_fakes:NamesModel")
    body = post(client).json()
    assert body["recognizer"] == "test-classifier"
    assert [c["name"] for c in body["candidates"]] == ["Zzqx Unknown Brand", "Tylenol Extra Strength"]
    assert body["query"] == "Tylenol Extra Strength"   # the first name finds nothing, so the second is used
    assert body["results"][0]["display_name"].lower() == "tylenol extra strength"
    assert body["count"] == len(body["results"]) and body["read_text"] is None


def test_a_model_that_returns_candidates(client, recognizer):
    recognizer("tests.photo_fakes:CandidatesModel")
    body = post(client, b"\xff\xd8jpeg", "image/jpeg").json()
    assert body["query"] == "Advil" and body["candidates"] == [{"name": "Advil", "confidence": 0.88}]
    assert "advil" in body["results"][0]["display_name"].lower()


def test_read_text_prefers_the_big_print(client, recognizer):
    recognizer("tests.photo_fakes:TextModel")
    body = post(client).json()
    assert body["recognizer"] == "test-ocr"
    assert body["query"] == "TYLENOL Extra Strength"
    assert body["results"][0]["display_name"].lower() == "tylenol extra strength"
    assert body["read_text"].startswith("TYLENOL")
    assert any(a.lower() == "acetaminophen" for a in body["alternatives"])


@pytest.mark.skipif(shutil.which("tesseract") is None, reason="tesseract is not installed")
def test_ocr_reads_a_box(client, recognizer):
    recognizer("ocr")
    assert client.get("/api/health").json()["photo_search"] == "ocr"
    body = post(client).json()
    assert body["recognizer"] == "ocr"
    assert body["query"].lower() == "tylenol extra strength"
    assert "Acetaminophen" in body["read_text"]


def test_switched_off(client, recognizer):
    recognizer("none")
    assert client.get("/api/health").json()["photo_search"] == "off"
    r = post(client)
    assert r.status_code == 503 and "not set up" in r.json()["detail"]


@pytest.mark.parametrize("spec", ["tests.photo_fakes:make_nothing", "tests.no_such_module:Model", "not-a-spec"])
def test_a_model_that_cannot_load(client, recognizer, spec):
    recognizer(spec)
    assert post(client).status_code == 503


def test_a_model_that_crashes(client, recognizer):
    recognizer("tests.photo_fakes:BrokenModel")
    r = post(client)
    assert r.status_code == 422 and "sharper photo" in r.json()["detail"]


def test_bad_uploads(client, recognizer):
    recognizer("tests.photo_fakes:NamesModel", IMAGE_MAX_BYTES="100000")
    assert post(client, content_type="image/gif").status_code == 415
    assert post(client, content_type="text/plain").status_code == 415
    assert post(client, body=b"").status_code == 400
    assert post(client, body=b"x" * 100_001).status_code == 413


def test_an_arabic_box_shows_the_name_as_printed(client, recognizer):
    recognizer("tests.photo_fakes:ArabicBoxModel")
    body = post(client).json()
    assert body["query"] == "بنادول"   # the text search then explains it is an acetaminophen brand
    assert body["results"][0]["generic_name"].lower() == "acetaminophen"
    assert not any(a.lower() in {"caplets", "pain reliever", "reliever"} for a in body["alternatives"])
    explained = client.get("/api/medicines/search", params={"q": body["query"]}).json()
    assert explained["interpreted_as"]["kind"] == "regional_brand"


def test_classifier_with_ocr_uses_the_classifier_first(client, recognizer):
    recognizer("tests.photo_fakes:classifier_knows_the_pack")
    body = post(client).json()
    assert body["recognizer"] == "box-classifier+ocr"
    assert body["query"] == "Brufen" and body["candidates"][0] == {"name": "Brufen", "confidence": 0.9}
    assert body["results"][0]["generic_name"].lower() == "ibuprofen"
    assert body["read_text"].startswith("BRUFEN")


def test_classifier_with_ocr_falls_back_to_the_print(client, recognizer):
    recognizer("tests.photo_fakes:classifier_does_not_know_the_pack")
    body = post(client).json()
    assert body["candidates"] == [] and body["query"] == "TYLENOL Extra Strength"


@pytest.mark.skipif(not shutil.which("tesseract"), reason="tesseract is not installed")
def test_auto_falls_back_to_ocr_without_the_model(client, recognizer, tmp_path):
    recognizer("auto", PHOTO_MODEL_DIR=str(tmp_path))   # an empty model folder
    assert client.get("/api/health").json()["photo_search"] == "ocr"
    body = post(client).json()
    assert body["recognizer"] == "ocr" and body["results"]
