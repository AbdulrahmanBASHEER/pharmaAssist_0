from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status

from ..schemas import (AlternativesResponse, InteractionResponse, MedicineDetail, OffersResponse,
                       SearchResponse)
from ..security import Db, OptionalUser
from ..services import catalogue

router = APIRouter(prefix="/api", tags=["catalogue"])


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
    suggestions. Signed-in users with history on get the search saved."""
    results = catalogue.search(conn, q, limit)
    approximate_only = bool(results) and all(r["match_kind"] == "similar_name" for r in results)
    search_id = None
    if user and user["save_history"]:
        search_id = conn.execute(
            """INSERT INTO app.search_history (user_id, query, result_count, top_medicine_id)
               VALUES (%s, %s, %s, %s) RETURNING search_id""",
            (user["user_id"], q.strip(), len(results), results[0]["medicine_id"] if results else None),
        ).fetchone()["search_id"]
    return {
        "query": q, "count": len(results), "results": results, "approximate_only": approximate_only,
        "did_you_mean": results[0]["matched_name"].title() if approximate_only else None, "search_id": search_id,
    }


@router.get("/medicines/{medicine_id}", response_model=MedicineDetail, summary="Approved label for a medicine")
def medicine_detail(conn: Db, medicine_id: UUID):
    row = _medicine_or_404(conn, medicine_id)
    return {**row, "summary": catalogue.summarize(row)}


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


@router.get("/medicines/{medicine_id}/offers", response_model=OffersResponse)
def medicine_offers(conn: Db, medicine_id: UUID):
    _medicine_or_404(conn, medicine_id)
    offers = catalogue.offers(conn, medicine_id)
    return {"medicine_id": medicine_id, "status": "available" if offers else "unavailable", "offers": offers}


@router.get("/interactions", response_model=InteractionResponse, summary="Reviewed interaction for a pair")
def interaction(conn: Db, first: UUID, second: UUID):
    if first == second:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Choose two different medicines")
    _medicine_or_404(conn, first)
    _medicine_or_404(conn, second)
    found = catalogue.interactions(conn, first, second)
    return {
        "first_medicine_id": min(first, second), "second_medicine_id": max(first, second),
        "status": "checked" if found else "unavailable", "interactions": found,
        "note": "A reviewed interaction record exists for this pair." if found else
                "No reviewed interaction information is available for this pair. That does not mean they are "
                "safe together: ask your pharmacist.",
    }
