from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field

Language = Literal["en", "ar"]


# ---- catalogue ----------------------------------------------------------------------------
class SearchResult(BaseModel):
    medicine_id: UUID
    label_id: UUID
    display_name: str
    matched_name: str
    match_kind: Literal["exact_name", "normalized_name", "brand_variant", "ingredient", "similar_name"]
    level: int = Field(description="Progressive search level: 1 exact, 2 corrected or normalized, 3 ingredient")
    score: float
    generic_name: str | None
    route: str | None
    product_type: str | None
    manufacturer: str | None


class SearchInterpretation(BaseModel):
    query: str = Field(description="The English search that was run")
    alias: str = Field(description="The name the person typed")
    kind: Literal["ingredient_name", "international_name", "regional_brand", "catalogue_brand", "use", "not_available"]
    note: str


class Suggestion(BaseModel):
    text: str = Field(description="What to put in the search box")
    kind: str = Field(description="use: a need such as headache; otherwise the kind of name")
    ingredient: str | None = None


class ArabicLeaflet(BaseModel):
    medicine_id: UUID
    ingredients: list[str]
    fields: dict[str, str | None]
    safety: dict[str, str | None]
    note: str


class SearchResponse(BaseModel):
    query: str
    interpreted_as: SearchInterpretation | None = Field(
        None, description="Set when an Arabic name, international name or regional brand was matched")
    count: int
    results: list[SearchResult]
    approximate_only: bool = Field(description="True when every result is a spelling suggestion")
    did_you_mean: str | None
    search_id: int | None = Field(None, description="Saved search, for signed-in users with history on")


class ImageCandidate(BaseModel):
    name: str
    confidence: float | None = Field(None, description="The model's confidence, 0 to 1, when it gives one")


class ImageSearchResponse(BaseModel):
    recognizer: str = Field(description="What read the photo: ocr, or the name of the plugged-in model")
    read_text: str | None = Field(None, description="Text read from the box, biggest print first (OCR)")
    candidates: list[ImageCandidate] = Field(description="Product names the model recognised, best first")
    query: str | None = Field(None, description="The medicine on the box, to search for; null when nothing was found. `results` can be empty: many products here have no US label")
    basis: Literal["print", "model", "both"] | None = Field(None, description="What named it: the print on the box, the box classifier, or both")
    ingredient: str | None = Field(None, description="Active ingredients of that name, joined with +")
    ingredients_agree: bool = Field(False, description="The active ingredients printed on the box are those of the name")
    resembles: str | None = Field(None, description="When nothing was found: a box learned from an earlier photo that looks the same. A suggestion to compare with the box")
    alternatives: list[str] = Field(description="Other names from the photo that also find medicines")
    count: int
    results: list[SearchResult]


class BoxPhotoRequest(BaseModel):
    """The photo of a box that was not known, given by the person who took it."""
    photo: str = Field(max_length=4_100_000, description="A JPEG in base64")
    name: str = Field(min_length=2, max_length=80, description="The name on the box, as the person typed it")
    ingredient: str | None = Field(None, max_length=160)
    read_text: str | None = Field(None, max_length=4000)
    agreed: Literal[True] = Field(description="The person agreed that the photo is kept and used to teach the search")


class BoxPhoto(BaseModel):
    photo_id: UUID
    sent_at: datetime
    status: Literal["pending", "approved"]
    said_name: str
    said_ingredient: str | None
    read_text: str | None
    name: str | None
    ingredient_key: str | None
    company: str | None
    reviewed_at: datetime | None


class BoxPhotoReview(BaseModel):
    name: str = Field(min_length=2, max_length=80, description="The trade name as printed on the box")
    ingredient: str | None = Field(None, max_length=160, description="Active ingredients, joined by +. Leave it out when the box does not say")
    company: str | None = Field(None, max_length=120)


class MedicineBrief(BaseModel):
    medicine_id: UUID
    label_id: UUID
    name: str | None
    generic_name: str | None
    ingredients: list[str]
    routes: list[str]
    product_type: str | None
    manufacturer: str | None
    effective_date: date
    source_url: str


class SafetyExcerpt(BaseModel):
    section: str
    text: str


class SafetyGroup(BaseModel):
    title: str
    level: Literal["critical", "caution"] | None
    excerpts: list[SafetyExcerpt]


class MedicineSummary(BaseModel):
    name: str | None
    generic_name: str | None
    ingredients: list[str]
    manufacturer: str | None
    routes: list[str]
    product_type: str | None
    uses: str | None
    dosage_forms: str | None
    side_effects: str | None
    contraindications: str | None
    warnings: str | None
    ask_before_use: str | None
    stop_use: str | None
    interactions: str | None
    has_boxed_warning: bool
    safety: dict[str, SafetyGroup]
    available_sections: list[str]


class MedicineDetail(BaseModel):
    medicine_id: UUID
    label_id: UUID
    version: int
    market: str
    effective_date: date
    published_at: datetime
    source_url: str
    attributes: dict[str, list[str]]
    sections: dict[str, list[str]]
    summary: MedicineSummary


class AlternativeItem(MedicineBrief):
    relationship: Literal["verified_alternative", "same_ingredient_unverified"]
    evidence_url: str | None = None
    rationale: str | None = None
    reviewed_at: datetime | None = None


class AlternativesResponse(BaseModel):
    medicine_id: UUID
    verified: list[AlternativeItem]
    same_ingredient: list[AlternativeItem]
    note: str


class Offer(BaseModel):
    offer_id: int
    pharmacy_name: str
    city: str | None
    country_code: str
    availability: Literal["available", "unavailable", "unknown"] | None
    price: float | None
    currency: str | None
    source_url: str
    observed_at: datetime


class OffersResponse(BaseModel):
    medicine_id: UUID
    status: Literal["listed", "none"]
    offers: list[Offer]
    max_age_days: int
    note: str


class LocalProduct(BaseModel):
    id: str
    name: str
    scientific_name: str | None
    ingredient_key: str | None = Field(description="Active ingredients in one spelling, joined by +")
    company: str | None = Field(description="The maker, when the ministry's register names it")
    company_ar: str | None
    country: str | None
    agent: str | None = Field(description="The company that sells an imported product here")
    form: str | None
    form_ar: str | None
    pack: str | None
    origin: Literal["local", "imported", "israel", "learned"] = Field(description="israel: only on the Israeli ministry's price list, not on the lists of the Palestinian ministry. "
                                                                            "learned: from a photo someone gave, checked with a pharmacist account")
    registered: bool = Field(description="Found in the ministry's register of medicines")
    listed: bool = Field(description="On the ministry's list of medicines on the market")
    registered_until: str | None = Field(None, description="When its registration ends or ended, as the register showed it")


class LocalFact(BaseModel):
    name: str
    name_ar: str
    pages: list[int] = Field([], description="Pages of the national formulary")
    leaflets: list[str] = Field([], description="The leaflets that say it, when the formulary does not have the medicine")


class LocalForm(BaseModel):
    text: str
    form: str
    form_ar: str
    page: int


class LocalPage(BaseModel):
    page: int
    chapter: str
    chapter_ar: str


class LocalMedicine(BaseModel):
    """A medicine in the Palestinian National Formulary (2013), or one it does not have, from the leaflets
    of the companies here, the US label of the same ingredient, or the ministry's register. Not reviewed by a pharmacist yet."""

    id: str
    basis: Literal["formulary", "leaflet", "us_label", "register"] = Field(description="Where the facts come from")
    name: str
    name_ar: str
    essential: bool
    birzeit_manual: bool = Field(description="Covered by Birzeit University's primary care manual (2003)")
    pages: list[LocalPage]
    uses: list[LocalFact]
    avoid: list[LocalFact] = Field(description="Who should not take it")
    cautions: list[LocalFact]
    side_effects: list[LocalFact]
    interactions: list[LocalFact]
    forms: list[LocalForm]
    pregnancy_category: str | None = Field(description="The old US letter the formulary prints")
    breastfeeding: LocalFact | None
    storage: list[LocalFact]
    us_label_url: str | None = Field(None, description="The US label its facts were read in, when that is their basis")


class LocalNotice(BaseModel):
    """A letter of the Ministry of Health about a medicine. Only its subject is kept here, not its text."""

    id: str
    published: date
    kind: Literal["recall", "safety", "fake", "unsafe"] = Field(
        description="Taken off the market, a safety letter to health workers, a falsified product, or an unregistered product the ministry warned about")
    subject: str
    subject_ar: str
    about: Literal["name", "ingredient"] = Field(description="About the trade name searched for, or another product with the same ingredients")
    now: bool = Field(description="Recent enough to matter for a box at home")
    batches: list[str] = Field(description="Empty with every_batch false: the numbers are only in the letter")
    every_batch: bool
    company: str | None
    company_ar: str | None
    expires: str | None
    url: str


class LocalControlled(BaseModel):
    ingredient: str
    ingredient_ar: str
    level: Literal["narcotic", "controlled"]


class LocalComponent(BaseModel):
    name: str
    name_ar: str


class LocalLeaflet(BaseModel):
    """A leaflet on the company's own site. Its text is not kept here."""

    id: int
    name: str
    company: str
    company_ar: str
    source: str
    url: str
    languages: list[str]
    revised: str | None = Field(description="Year and month printed on it, when found")


class LocalFinding(BaseModel):
    text: str
    text_ar: str
    source: str


class LocalSource(BaseModel):
    source: str
    kind: Literal["official", "university", "study", "company"]
    title: str
    title_ar: str
    publisher: str
    publisher_ar: str
    year: int | None
    url: str | None
    read_on: str
    read_as: Literal["full", "extract"]


class LocalInformation(BaseModel):
    query: str
    matched: Literal["name", "sound", "ingredient", "similar"] | None = Field(description="similar: no name fits exactly, and this is the nearest one")
    named: int = Field(description="How many of the products match by trade name; they come first")
    near: list[str] = Field([], description="When nothing fits: the trade names nearest to what was typed")
    total: int
    essential: bool = Field(description="On the Palestinian essential medicines list")
    controlled: LocalControlled | None = Field(description="On the ministry's list of narcotic and controlled medicines")
    notices: list[LocalNotice]
    medicine: LocalMedicine | None
    ingredient: LocalComponent | None = Field(None, description="The active ingredients this answer is about. Empty for a product whose ingredients are not confirmed: they are on its box")
    components: list[LocalComponent] = Field(description="The single ingredients of a combination")
    products: list[LocalProduct]
    leaflets: list[LocalLeaflet]
    findings: list[LocalFinding]
    sources: list[LocalSource]


class ReviewedInteraction(BaseModel):
    first_medicine_id: UUID
    second_medicine_id: UUID
    evidence_url: str
    summary: str
    severity: str | None
    reviewed_at: datetime


class LabelMention(BaseModel):
    label_of: Literal["first", "second"]
    medicine_id: UUID
    medicine_name: str | None
    section: str
    title: str
    text: str
    matched: str
    reason: Literal["name", "class", "duplicate"]
    drug_class: str | None = None
    label_id: UUID
    source_url: str


class InteractionResponse(BaseModel):
    first: MedicineBrief
    second: MedicineBrief
    status: Literal["reviewed", "label_mentions", "none_found"]
    reviewed: list[ReviewedInteraction]
    duplicate_ingredients: list[str]
    mentions: list[LabelMention]
    note: str
    translated: bool = False


class TranslationResponse(BaseModel):
    medicine_id: UUID
    label_id: UUID
    language: Language
    provider: str
    fields: dict[str, str | None]
    safety: dict[str, list[str]]
    note: str


# ---- accounts -----------------------------------------------------------------------------
class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    display_name: str = Field(min_length=1, max_length=80)
    language: Language = "en"


class ConfirmEmailRequest(BaseModel):
    email: EmailStr
    code: str = Field(pattern=r"^\s*\d(\s?\d){5}\s*$", max_length=20, description="The six digits from the email")


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=20, max_length=200)
    new_password: str = Field(min_length=8, max_length=128)


class MessageResponse(BaseModel):
    detail: str


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class User(BaseModel):
    user_id: UUID
    email: str
    display_name: str
    language: Language
    save_history: bool
    notify_label_changes: bool
    notify_feedback_replies: bool
    staff_role: Literal["pharmacist", "admin"] | None
    created_at: datetime


class RegisterResponse(BaseModel):
    """A new account: signed in at once, or waiting for the code sent to its email."""
    status: Literal["confirm_email", "signed_in"]
    email: str
    code_minutes: int | None = Field(None, description="How long the code works")
    code_in_window: bool = Field(False, description="No email went out: the code is in the server's window")
    access_token: str | None = None
    token_type: Literal["bearer"] = "bearer"
    expires_in: int | None = None
    user: User | None = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: Literal["bearer"] = "bearer"
    expires_in: int
    user: User


class UpdateUserRequest(BaseModel):
    display_name: str | None = Field(None, min_length=1, max_length=80)
    language: Language | None = None
    save_history: bool | None = None
    notify_label_changes: bool | None = None
    notify_feedback_replies: bool | None = None


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class DeleteAccountRequest(BaseModel):
    password: str = Field(min_length=1, max_length=128)


# ---- chat ---------------------------------------------------------------------------------
class HistoryTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=4000)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    language: Language = "en"
    conversation_id: UUID | None = Field(None, description="Signed-in users: continue a saved conversation")
    medicine_id: UUID | None = Field(None, description="A product the person picked from the candidates")
    context_medicine_id: UUID | None = Field(
        None, description="The medicine of the previous answer, used when the question names none")
    with_medicine_id: UUID | None = Field(
        None, description="Two-medicine questions: the other medicine, from the previous answer's pair_medicine_id")
    history: list[HistoryTurn] = Field(default_factory=list, max_length=12,
                                       description="Guests: recent turns kept by the browser only")


class ChatSource(BaseModel):
    n: int
    section: str
    title: str
    text: str
    label_id: UUID | None = None
    source_url: str
    effective_date: date | None = None
    site: str | None = Field(None, description="openFDA, MedlinePlus or Wikipedia, for a page that was looked up")


class ChatWarning(SafetyGroup):
    group: str


class ChatResponse(BaseModel):
    status: Literal["answered", "needs_selection", "needs_confirmation", "no_match", "urgent"]
    text: str
    mode: Literal["llm", "general", "label_excerpt", "clarification", "safety", "palestine", "web"] = Field(
        description="web: gathered from open medical references for a question our own data does not cover. general: the model's own general knowledge, with no label behind it. palestine: "
                    "from the Palestinian national formulary and Ministry of Health lists")
    confidence: Literal["high", "medium", "low"]
    medicine: MedicineBrief | None
    candidates: list[dict[str, Any]]
    warnings: list[ChatWarning]
    sources: list[ChatSource]
    alternatives: list[AlternativeItem] = []
    follow_up: list[str] = []
    detected: dict[str, list[str]]
    disclaimer: str
    interaction: InteractionResponse | None = Field(None, description="Set when two medicines were compared")
    pair_medicine_id: UUID | None = Field(
        None, description="With needs_selection in a two-medicine question: the medicine already identified")
    translated: bool = Field(False, description="True when quoted label text was machine-translated")
    list_of: Literal["israel"] | None = Field(None, description="israel when the product is on the Israeli prescription list only, not on a Palestinian one")
    ai_busy: bool = Field(False, description="True when a language model is configured but did not answer")
    conversation_id: UUID | None = None
    message_id: int | None = None


# ---- personal data ------------------------------------------------------------------------
class ConversationSummary(BaseModel):
    conversation_id: UUID
    title: str
    created_at: datetime
    updated_at: datetime
    message_count: int
    last_medicine_id: UUID | None


class Message(BaseModel):
    message_id: int
    role: Literal["user", "assistant"]
    content: str
    medicine_id: UUID | None
    label_id: UUID | None
    details: dict[str, Any]
    created_at: datetime


class ConversationDetail(ConversationSummary):
    messages: list[Message]


class CreateConversationRequest(BaseModel):
    title: str = Field("New conversation", min_length=1, max_length=120)


class RenameConversationRequest(BaseModel):
    title: str = Field(min_length=1, max_length=120)


class SearchHistoryItem(BaseModel):
    search_id: int
    query: str
    result_count: int
    top_medicine_id: UUID | None
    searched_at: datetime


class SavedMedicine(BaseModel):
    medicine_id: UUID
    saved_label_id: UUID
    saved_at: datetime
    current: MedicineBrief | None
    status: Literal["current", "label_updated", "withdrawn"]


class SaveMedicineRequest(BaseModel):
    medicine_id: UUID


class Notification(BaseModel):
    kind: Literal["label_updated", "label_withdrawn", "feedback_reply"]
    title: str
    body: str
    medicine_id: UUID | None = None
    feedback_id: int | None = None
    created_at: datetime | None = None


class FeedbackRequest(BaseModel):
    category: Literal["incorrect_information", "missing_information", "answer_quality", "search_result", "other"]
    message: str = Field(min_length=1, max_length=2000)
    medicine_id: UUID | None = None
    search_id: int | None = None
    message_id: int | None = None


class Feedback(BaseModel):
    feedback_id: int
    category: str
    message: str
    medicine_id: UUID | None
    search_id: int | None
    message_id: int | None
    status: Literal["open", "in_review", "resolved"]
    staff_response: str | None
    created_at: datetime
    updated_at: datetime


# ---- staff --------------------------------------------------------------------------------
class ReviewQueueItem(BaseModel):
    batch_id: int
    dataset_key: str
    source_order: int
    medicine_id: UUID
    label_id: UUID
    version: int
    effective_date: date
    market: str
    review_id: int | None
    decision: str | None
    reviewed_at: datetime | None
    review_status: str
    display_name: str | None


class ReviewRequest(BaseModel):
    decision: Literal["accepted", "needs_changes", "rejected"]
    notes: str = Field(min_length=1, max_length=2000)


class PublishRequest(BaseModel):
    review_id: int
    notes: str = Field(min_length=1, max_length=2000)


class NotesRequest(BaseModel):
    notes: str = Field(min_length=1, max_length=2000)


class StaffMemberRequest(BaseModel):
    email: EmailStr
    role: Literal["pharmacist", "admin"]
    active: bool = True


class FeedbackReplyRequest(BaseModel):
    status: Literal["open", "in_review", "resolved"]
    staff_response: str | None = Field(None, max_length=2000)


class CurationRequest(BaseModel):
    kind: Literal["interaction", "alternative"]
    first_medicine_id: UUID = Field(description="For an alternative: the medicine being replaced")
    second_medicine_id: UUID = Field(description="For an alternative: the alternative")
    severity: Literal["contraindicated", "major", "moderate", "minor"] | None = Field(
        None, description="Required for an interaction")
    statement: str = Field(min_length=1, max_length=2000, description="Interaction summary or substitution rationale")
    evidence_url: str = Field(pattern=r"^https://", max_length=500)


class CurationDecisionRequest(BaseModel):
    approve: bool
    notes: str | None = Field(None, max_length=2000)


class CurationProposal(BaseModel):
    proposal_id: int
    kind: str
    first_medicine_id: UUID
    first_name: str | None
    second_medicine_id: UUID
    second_name: str | None
    severity: str | None
    statement: str
    evidence_url: str
    pharmacist_id: str
    proposed_at: datetime
    status: Literal["pending", "approved", "rejected"]
    admin_id: str | None
    decided_at: datetime | None
    decision_notes: str | None


class OfferRequest(BaseModel):
    medicine_id: UUID
    pharmacy_name: str = Field(min_length=1, max_length=120)
    city: str | None = Field(None, max_length=80)
    country_code: str = Field("PS", pattern=r"^[A-Za-z]{2}$")
    availability: Literal["available", "unavailable", "unknown"] | None = "available"
    price: float | None = Field(None, ge=0, le=1_000_000)
    currency: str | None = Field(None, pattern=r"^[A-Za-z]{3}$")
    source_url: str = Field(pattern=r"^https://", max_length=500,
                            description="Where the price or stock was seen, such as the pharmacy's page")
    observed_at: datetime | None = Field(None, description="Defaults to now")


class StaffOffer(Offer):
    medicine_id: UUID
    entered_by: str | None
    created_at: datetime
