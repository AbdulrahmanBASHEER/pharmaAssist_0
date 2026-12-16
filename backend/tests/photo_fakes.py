"""Stand-in photo models for the photo search tests (IMAGE_RECOGNIZER=tests.photo_fakes:Name)."""

from app.services.image_search import Candidate, Recognition


class NamesModel:
    """Answers like a trained classifier: product names with confidences."""

    name = "test-classifier"

    def recognize(self, image: bytes, content_type: str):
        return [("Zzqx Unknown Brand", 0.7), ("Tylenol Extra Strength", 0.2)]


class TextModel:
    """Answers like OCR: the box's print, biggest first."""

    name = "test-ocr"

    def recognize(self, image: bytes, content_type: str):
        return Recognition(text="TYLENOL\nExtra Strength\nAcetaminophen 500 mg\nPain reliever / fever reducer")


class CandidatesModel:
    def recognize(self, image: bytes, content_type: str):
        return Recognition(names=[Candidate("Advil", 0.88)])


class BrokenModel:
    def recognize(self, image: bytes, content_type: str):
        raise ValueError("model crashed")


def make_nothing():
    return object()   # no recognize method


class ArabicBoxModel:
    """OCR of an Arabic box of a regional brand, with packaging words underneath."""

    def recognize(self, image: bytes, content_type: str):
        return "بنادول\nاكسترا\nباراسيتامول 500 ملغم\n24 caplets\nPain reliever"


class _FixedNames:
    def __init__(self, names):
        self._names = names

    def names(self, image):
        return [Candidate(n, 0.9) for n in self._names]


class _FixedText:
    def __init__(self, text):
        self._text = text

    def recognize(self, image, content_type):
        return Recognition(text=self._text)


def classifier_knows_the_pack():
    """ClassifierWithOcr whose classifier is sure: a regional brand, then its ingredient."""
    from app.services.photo_models import ClassifierWithOcr
    model = ClassifierWithOcr.__new__(ClassifierWithOcr)
    model.classifier, model.ocr = _FixedNames(["Brufen", "Ibuprofen"]), _FixedText("BRUFEN 400\nIbuprofen")
    return model


def classifier_does_not_know_the_pack():
    """ClassifierWithOcr on a pack it wasn't trained on: only the OCR text helps."""
    from app.services.photo_models import ClassifierWithOcr
    model = ClassifierWithOcr.__new__(ClassifierWithOcr)
    model.classifier, model.ocr = _FixedNames([]), _FixedText("TYLENOL\nExtra Strength\nAcetaminophen 500 mg")
    return model
