"""Which medicine a box is, from lines of print as a reader gives them."""

import shutil
from pathlib import Path

import pytest

from app.services import box_text
from app.services.box_text import Line

BOX = Path(__file__).parent / "fixtures" / "box-tylenol-extra-strength.png"


def named(db, *lines):
    return box_text.read(db, [Line(*line) if isinstance(line, tuple) else Line(line) for line in lines])


@pytest.mark.parametrize("lines, name, key", [
    ([("ACAMOL", 90), ("Paracetamol 500 mg", 30), ("20 caplets", 20)], "Acamol", "acetaminophen"),
    ([("AMOXICARE 500", 80), ("Amoxicillin", 30)], "Amoxicare", "amoxicillin"),
    ([("Rosulip20mg", 90), ("Rosuvastatin", 25)], "Rosulip", "rosuvastatin"),                      # printed without a space
    ([("NORLIP", 70), ("Bezafibrate 200 mg", 28), ("Unipharm", 20)], "Norlip", "bezafibrate"),     # only on the Israeli list
    ([("بنادول", 80), ("باراسيتامول 500 ملغم", 30)], "بنادول", "acetaminophen"),
])
def test_a_trade_name_with_its_ingredient(db, lines, name, key):
    best = named(db, *lines)[0]
    assert (best.name, best.key, best.kind, best.agrees) == (name, key, "brand", True)


def test_letters_a_camera_confuses(db):
    best = named(db, ("PANAD0L", 90), ("Paracetamo1 500 mg", 30))[0]
    assert best.name == "Panadol" and best.key == "acetaminophen" and best.agrees


def test_the_ingredient_alone(db):
    best = named(db, ("Omeprazole", 60), ("Delayed Release Tablets, 20 mg", 40))[0]
    assert best.kind == "ingredient" and best.key == "omeprazole"


def test_the_ingredient_decides_between_names_that_look_alike(db):
    assert named(db, ("Omeprazole", 60))[0].key == "omeprazole"
    assert named(db, ("Esomeprazole", 60))[0].key == "esomeprazole"


def test_packaging_names_nothing(db):
    assert named(db, ("Extra Strength", 80), ("Pain Reliever", 60), ("Keep out of reach of children", 20), ("LOT 1234 EXP 05/2027", 10)) == []
    assert named(db) == []


def test_a_doubtful_name_needs_the_ingredient(db):
    assert not [m for m in named(db, ("Dolarix", 60), ("Lisinopril 10 mg", 30)) if m.kind == "brand" and m.score > 0.6]


def test_the_reader_reads_a_turned_photo():
    pytest.importorskip("rapidocr")
    import io

    from PIL import Image

    from app.services.photo_models import PackReader
    reader = PackReader()
    for turn in (0, 90, 180, 270):
        out = io.BytesIO()
        Image.open(BOX).convert("RGB").rotate(turn, expand=True, fillcolor="white").save(out, "JPEG", quality=85)
        text = " ".join(line.text.lower() for line in reader.recognize(out.getvalue(), "image/jpeg").lines)
        assert "tylenol" in text and "acetaminophen" in text, (turn, text)


def test_the_print_decides_when_the_classifier_differs(db):
    """The classifier names one of its 150 packs for any box, so it needs the print, or to be very sure."""
    from app.services.image_search import Candidate, recognised
    lines = [Line("ACAMOL", 90), Line("Paracetamol 500 mg", 30)]
    wrong = recognised(db, lines, [Candidate("Brufen", 0.7), Candidate("Ibuprofen", 0.7)])
    assert wrong["query"] == "Acamol" and wrong["basis"] == "print" and wrong["candidates"] == [] and wrong["ingredients_agree"]
    right = recognised(db, lines, [Candidate("Panadol", 0.7), Candidate("Paracetamol", 0.7)])
    assert right["query"] == "Acamol" and right["basis"] == "both"
    unread = [Line("Zzqx vwk", 90)]
    assert recognised(db, unread, [Candidate("Brufen", 0.6)])["query"] is None
    assert recognised(db, unread, [Candidate("Brufen", 0.97)])["query"] == "Brufen"


def test_a_product_with_no_us_label_is_still_named(db):
    from app.services.image_search import recognised
    found = recognised(db, [Line("KALSINUS", 90), Line("60 mg", 30)], [])
    assert found["query"] == "Kalsinus" and found["results"] == []


def test_tesseract_gives_line_heights():
    if not shutil.which("tesseract"):
        pytest.skip("tesseract is not installed")
    from app.services.image_search import TesseractRecognizer
    lines = TesseractRecognizer().recognize(BOX.read_bytes(), "image/png").lines
    assert lines and lines[0].height >= lines[-1].height
