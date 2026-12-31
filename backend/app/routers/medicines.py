from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request, status
from fastapi.concurrency import run_in_threadpool

from ..config import get_settings
from ..ratelimit import RateLimiter, client_key
from ..schemas import (AlternativesResponse, ArabicLeaflet, BoxPhotoRequest, ImageSearchResponse, InteractionResponse, Language,
                       LocalInformation, MedicineDetail, MessageResponse, OffersResponse, SearchResponse, Suggestion, TranslationResponse)
from ..security import Db, OptionalUser
from ..services import arabic_leaflets, box_photos, catalogue, image_search, interactions, names, palestine, translate

router = APIRouter(prefix="/api", tags=["catalogue"])
image_limiter = RateLimiter("image", get_settings().image_rate_per_minute)
given_limiter = RateLimiter("given-photo", 6)


def _medicine_or_404(conn, medicine_id: UUID) -> dict:
    row = catalogue.get_medicine(conn, medicine_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Medicine not found in the approved catalogue")
    return row


@router.get("/medicines/search", response_model=SearchResponse, summary="Search approved medicines")
def search_medicines(
    conn: Db,
    user: OptionalUser,
    q: Annotated[str, Query(min_length=1, max_length=120, description="Brand name, generic name or ingredient")],
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
):
    """Exact names first, then normalized names and brand variants, ingredients, and spelling
    suggestions. Arabic names (`بروفين`), international names (`paracetamol`) and regional brands
    (`Panadol`) are searched by their English ingredient, shown in `interpreted_as`. Signed-in users
    with history on get the search saved."""
    results, interpreted = names.search(conn, q, limit)
    approximate_only = bool(results) and all(r["match_kind"] == "similar_name" for r in results)
    search_id = None
    if user and user["save_history"]:
        search_id = conn.execute(
            """INSERT INTO app.search_history (user_id, query, result_count, top_medicine_id)
               VALUES (%s, %s, %s, %s) RETURNING search_id""",
            (user["user_id"], q.strip(), len(results), results[0]["medicine_id"] if results else None),
        ).fetchone()["search_id"]
    return {
        "query": q, "interpreted_as": interpreted, "count": len(results), "results": results, "approximate_only": approximate_only,
        "did_you_mean": results[0]["matched_name"].title() if approximate_only else None, "search_id": search_id,
    }


@router.get("/medicines/suggest", response_model=list[Suggestion], summary="Suggestions while typing")
def suggest_medicines(conn: Db, q: Annotated[str, Query(min_length=1, max_length=120)],
                      limit: Annotated[int, Query(ge=1, le=12)] = 6):
    """Arabic or English names and needs that start like `q`, then names that sound like it."""
    return names.suggest(conn, q, limit)


@router.post("/medicines/search-by-image", response_model=ImageSearchResponse, summary="Search from a photo of the box",
             openapi_extra={"requestBody": {"required": True, "content": {
                 t: {"schema": {"type": "string", "format": "binary"}} for t in sorted(image_search.IMAGE_TYPES)}}})
async def search_by_image(request: Request, conn: Db, limit: Annotated[int, Query(ge=1, le=50)] = 20):
    """Send the photo itself as the request body, with `Content-Type: image/jpeg`, `image/png` or
    `image/webp`. The recognizer set by `IMAGE_RECOGNIZER` reads the box (Tesseract OCR by default,
    or your own model), and what it reads is searched in the approved catalogue. `query` is the
    search to show; run `/medicines/search?q=` with it for the full result list. The photo is not
    stored; `/medicines/box-photos` takes one that someone agrees to give. 503 means photo search is not set up on this server."""
    image_limiter.check(client_key(request))
    content_type = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if content_type not in image_search.IMAGE_TYPES:
        raise HTTPException(status.HTTP_415_UNSUPPORTED_MEDIA_TYPE, "Send a JPEG, PNG or WebP photo")
    max_bytes = get_settings().image_max_bytes
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > max_bytes:
        raise HTTPException(413, f"The photo is over {max_bytes // 1_000_000} MB")
    image = await request.body()
    if len(image) > max_bytes:
        raise HTTPException(413, f"The photo is over {max_bytes // 1_000_000} MB")
    if not image:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The request has no photo")
    try:
        return await run_in_threadpool(image_search.search, conn, image, content_type, limit)
    except image_search.NotConfigured as exc:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "Photo search is not set up on this server") from exc
    except image_search.RecognizerFailed as exc:
        raise HTTPException(422, "This photo could not be read. Try a sharper photo of the front of the box.") from exc


@router.post("/medicines/box-photos", response_model=MessageResponse, status_code=status.HTTP_201_CREATED, summary="Give the photo of a box that was not known")
def give_box_photo(body: BoxPhotoRequest, request: Request, conn: Db, user: OptionalUser):
    """Kept for a pharmacist to check, without the place and time a phone writes into a photo. Nothing is learned
    from it before that. It is deleted with the account of the person who gave it."""
    given_limiter.check(client_key(request))
    try:
        new = box_photos.give(conn, body.photo, body.name, body.ingredient, body.read_text, user and user["user_id"])
    except box_photos.NotAPhoto as exc:
        raise HTTPException(422, str(exc)) from exc
    return {"detail": "Saved for review" if new else "This photo is here already"}


@router.get("/medicines/{medicine_id}", response_model=MedicineDetail, summary="Approved label for a medicine")
def medicine_detail(conn: Db, medicine_id: UUID):
    row = _medicine_or_404(conn, medicine_id)
    return {**row, "summary": catalogue.summarize(row)}


@router.get("/medicines/{medicine_id}/arabic", response_model=ArabicLeaflet, summary="Plain Arabic summary of a label")
def medicine_arabic(conn: Db, medicine_id: UUID):
    """A short Arabic summary of the sections this label has, written per active ingredient. It needs no
    translation service, holds no doses, and is not pharmacist-reviewed yet. 404 when an ingredient is
    not covered."""
    leaflet = arabic_leaflets.for_label(catalogue.summarize(_medicine_or_404(conn, medicine_id)))
    if leaflet is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No Arabic summary for this medicine")
    return {"medicine_id": medicine_id, **leaflet, "note": arabic_leaflets.NOTE}


@router.get("/medicines/{medicine_id}/alternatives", response_model=AlternativesResponse)
def medicine_alternatives(conn: Db, medicine_id: UUID):
    """`verified` holds pharmacist-approved alternatives with evidence. `same_ingredient` lists approved
    products with the same ingredient list, for discussion with a pharmacist only."""
    row = _medicine_or_404(conn, medicine_id)
    return {
        "medicine_id": medicine_id,
        "verified": catalogue.curated_alternatives(conn, medicine_id),
        "same_ingredient": catalogue.same_ingredient(conn, row),
        "note": "Never switch medicines without your pharmacist's approval. Same-ingredient products can "
                "differ in strength, form and inactive ingredients.",
    }


@router.get("/medicines/{medicine_id}/offers", response_model=OffersResponse, summary="Pharmacy availability")
def medicine_offers(conn: Db, medicine_id: UUID):
    """The latest report from each pharmacy in the last OFFER_MAX_AGE_DAYS days, entered by staff
    with the page or source where the price or stock was seen."""
    _medicine_or_404(conn, medicine_id)
    days = get_settings().offer_max_age_days
    offers = catalogue.offers(conn, medicine_id, days)
    return {
        "medicine_id": medicine_id, "status": "listed" if offers else "none", "offers": offers, "max_age_days": days,
        "note": (f"Reported in the last {days} days. Prices and stock change, so call the pharmacy before you go."
                 if offers else f"No pharmacy has reported this medicine in the last {days} days."),
    }


@router.get("/medicines/{medicine_id}/local", response_model=LocalInformation, summary="This medicine in Palestine")
def medicine_local(conn: Db, medicine_id: UUID, limit: Annotated[int, Query(ge=1, le=60)] = 12):
    """What the Palestinian national formulary and universities say about its active ingredients, and
    the products here with the same ones, local ones first. Strength and form can differ from the label."""
    summary = catalogue.summarize(_medicine_or_404(conn, medicine_id))
    return palestine.for_label(conn, summary, limit)


@router.get("/local/medicines", response_model=LocalInformation, summary="Search medicines in Palestine")
def local_medicines(conn: Db, q: Annotated[str, Query(min_length=1, max_length=120)], limit: Annotated[int, Query(ge=1, le=60)] = 12):
    """The Palestinian database by trade name, active ingredient or formulary name, in English or Arabic:
    information from the national formulary, products sold here, their companies' leaflets, and university study
    findings."""
    return palestine.find(conn, q, names.target_of(conn, q), limit)


@router.get("/medicines/{medicine_id}/translation", response_model=TranslationResponse,
            summary="Machine translation of the label summary")
def medicine_translation(conn: Db, medicine_id: UUID, language: Language = "ar",
                         field: Annotated[str | None, Query(max_length=40)] = None):
    """Translates the label summary with the configured translation provider: the start of every
    section and all safety excerpts, or with `field` one whole section. The English label stays the
    reference. 503 when no provider is configured."""
    if language == "en":
        raise HTTPException(422, "The labels are already in English")
    if translate.provider() == "none":
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            "Translation is not configured. Set LIBRETRANSLATE_URL or OPENAI_API_KEY.")
    row = _medicine_or_404(conn, medicine_id)
    summary = catalogue.summarize(row)
    keys = ["uses", "dosage_forms", "side_effects", "contraindications", "warnings", "ask_before_use",
            "stop_use", "interactions"]
    source = {k: summary[k] or "" for k in keys}
    source["boxed_warning"] = catalogue.section_text(row["sections"], "boxed_warning") or ""
    if field and field not in source:
        raise HTTPException(422, "Unknown label section")
    keys = [field] if field else list(source)
    texts = [source[k] if field else translate.brief(source[k]) for k in keys]
    safety_keys = [] if field else [(g, i) for g, group in summary["safety"].items() for i, _ in enumerate(group["excerpts"])]
    texts += [summary["safety"][g]["excerpts"][i]["text"] for g, i in safety_keys]
    try:
        translated = translate.translate_texts(conn, texts, language)
    except translate.TranslationUnavailable as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, "The translation service did not answer. Try again later.") from exc
    fields = {k: (translated[i] if source[k] else None) for i, k in enumerate(keys)}
    safety: dict[str, list[str]] = {g: [] for g in summary["safety"]}
    for (g, _), text in zip(safety_keys, translated[len(keys):]):
        safety[g].append(text)
    return {
        "medicine_id": medicine_id, "label_id": row["label_id"], "language": language,
        "provider": translate.provider(), "fields": fields, "safety": safety,
        "note": "Machine translation of the approved English label. The English text is the reference; "
                "check anything important with your pharmacist.",
    }


@router.get("/interactions", response_model=InteractionResponse, summary="Check two medicines together")
def interaction(conn: Db, first: UUID, second: UUID, language: Language = "en"):
    """Pharmacist-reviewed records first, then passages in either approved label that name the other
    medicine, its ingredient or its drug class, and shared active ingredients. Not a clinical
    assessment: a `none_found` result does not mean the pair is safe. With `language=ar` the passages
    are machine-translated when a provider is set (`translated: true`)."""
    result = interactions.check(conn, first, second)
    passages = [*result["reviewed"], *result["mentions"]]
    if language == "ar" and passages and translate.provider() != "none":
        keys = ["summary"] * len(result["reviewed"]) + ["text"] * len(result["mentions"])
        try:
            texts = translate.translate_texts(conn, [p[k] for p, k in zip(passages, keys)], language)
        except translate.TranslationUnavailable:
            return result
        for passage, key, text in zip(passages, keys, texts):
            passage[key] = text
        result["translated"] = True
    return result
