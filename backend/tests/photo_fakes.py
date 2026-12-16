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
