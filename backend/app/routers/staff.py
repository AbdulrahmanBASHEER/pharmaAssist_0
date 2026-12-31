"""Pharmacist and admin workflows. The frontend has no staff screens yet; these routes let the
team review and publish labels through the API docs or future screens. Every action derives
the actor from the signed-in account, and the database functions enforce the roles again."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from psycopg import Connection
from psycopg.errors import InsufficientPrivilege, IntegrityError, RaiseException

from ..db import get_staff_db
from ..schemas import (BoxPhoto, BoxPhotoReview, CurationDecisionRequest, CurationProposal, CurationRequest, Feedback, FeedbackReplyRequest,
                       NotesRequest, OfferRequest, PublishRequest, ReviewQueueItem, ReviewRequest,
                       StaffMemberRequest, StaffOffer)
from ..security import require_staff
from ..services import box_photos, catalogue

router = APIRouter(prefix="/api/staff", tags=["staff"])
StaffDb = Annotated[Connection, Depends(get_staff_db, scope="function")]
Pharmacist = Annotated[dict, Depends(require_staff("pharmacist"))]
Admin = Annotated[dict, Depends(require_staff("admin"))]
AnyStaff = Annotated[dict, Depends(require_staff("pharmacist", "admin"))]


def _call(conn: Connection, sql: str, params: tuple):
    try:
        return conn.execute(sql, params).fetchone()
    except InsufficientPrivilege as exc:
        raise HTTPException(status.HTTP_403_FORBIDDEN, exc.diag.message_primary) from exc
    except RaiseException as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, exc.diag.message_primary) from exc
    except IntegrityError as exc:
        raise HTTPException(422,
                            "The data breaks a database rule: " + (exc.diag.constraint_name or exc.diag.message_primary)) from exc


@router.get("/review-queue", response_model=list[ReviewQueueItem])
def review_queue(
    staff: AnyStaff, conn: StaffDb,
    status_filter: Annotated[Literal["pending_review", "accepted", "needs_changes", "rejected", "published"] | None,
                             Query(alias="status")] = None,
    batch_id: int | None = None,
    q: Annotated[str | None, Query(max_length=120)] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
):
    return conn.execute(
        """SELECT DISTINCT ON (r.label_id) r.batch_id, r.dataset_key, r.source_order, r.medicine_id, r.label_id,
                  r.version, r.effective_date, r.market, r.review_id, r.decision, r.reviewed_at, r.review_status,
                  (SELECT a.value FROM pharma.label_attributes a WHERE a.label_id = r.label_id
                     AND a.attribute IN ('brand_name', 'generic_name') ORDER BY a.attribute, a.position LIMIT 1)
                     AS display_name
           FROM pharma.review_queue r
           WHERE (%(status)s::text IS NULL OR r.review_status = %(status)s)
             AND (%(batch)s::bigint IS NULL OR r.batch_id = %(batch)s)
             AND (%(q)s::text IS NULL OR EXISTS (
                  SELECT 1 FROM pharma.label_attributes a WHERE a.label_id = r.label_id
                  AND a.attribute IN ('brand_name', 'generic_name', 'substance_name') AND a.value ILIKE %(like)s))
           ORDER BY r.label_id, r.batch_id DESC
           LIMIT %(limit)s OFFSET %(offset)s""",
        {"status": status_filter, "batch": batch_id, "q": q, "like": f"%{q}%", "limit": limit, "offset": offset},
    ).fetchall()


@router.get("/labels/{label_id}", summary="Any label version, published or not")
def label_detail(label_id: UUID, staff: AnyStaff, conn: StaffDb):
    row = conn.execute(
        """SELECT d.*, (SELECT json_agg(r ORDER BY r.review_id DESC) FROM pharma.label_reviews r
                        WHERE r.label_id = d.label_id) AS reviews,
                  EXISTS (SELECT 1 FROM pharma.label_publications p WHERE p.label_id = d.label_id) AS live
           FROM pharma.label_details d WHERE d.label_id = %s""",
        (label_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Label not found")
    return {**row, "summary": catalogue.summarize(row), "reviews": row["reviews"] or []}


@router.post("/labels/{label_id}/review", status_code=status.HTTP_201_CREATED)
def review_label(label_id: UUID, body: ReviewRequest, pharmacist: Pharmacist, conn: StaffDb):
    row = _call(conn, "SELECT pharma.review_label(%s, %s, %s, %s) AS review_id",
                (label_id, str(pharmacist["user_id"]), body.decision, body.notes.strip()))
    return {"review_id": row["review_id"], "label_id": label_id, "decision": body.decision}


@router.post("/labels/{label_id}/publish")
def publish_label(label_id: UUID, body: PublishRequest, admin: Admin, conn: StaffDb):
    row = _call(conn, "SELECT pharma.publish_label(%s, %s, %s, %s) AS changed",
                (label_id, body.review_id, str(admin["user_id"]), body.notes.strip()))
    return {"label_id": label_id, "published": True, "changed": row["changed"]}


@router.post("/labels/{label_id}/withdraw")
def withdraw_label(label_id: UUID, body: NotesRequest, admin: Admin, conn: StaffDb):
    row = _call(conn, "SELECT pharma.withdraw_label(%s, %s, %s) AS removed",
                (label_id, str(admin["user_id"]), body.notes.strip()))
    if not row["removed"]:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This label version is not live")
    return {"label_id": label_id, "withdrawn": True}


@router.get("/publication-events")
def publication_events(staff: AnyStaff, conn: StaffDb, limit: Annotated[int, Query(ge=1, le=200)] = 50):
    return conn.execute(
        """SELECT event_id, label_id, review_id, admin_id, action, notes, recorded_at
           FROM pharma.publication_events ORDER BY event_id DESC LIMIT %s""", (limit,)).fetchall()


@router.put("/members", summary="Grant, change or deactivate a staff role")
def set_staff_member(body: StaffMemberRequest, admin: Admin, conn: StaffDb):
    user = conn.execute("SELECT user_id FROM app.users WHERE email = %s", (body.email.lower(),)).fetchone()
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No account with this email")
    if user["user_id"] == admin["user_id"] and (body.role != "admin" or not body.active):
        raise HTTPException(status.HTTP_409_CONFLICT, "You cannot remove your own admin role")
    conn.execute(
        """INSERT INTO pharma.staff_members (actor_id, staff_role, active) VALUES (%s, %s, %s)
           ON CONFLICT (actor_id) DO UPDATE SET staff_role = EXCLUDED.staff_role, active = EXCLUDED.active""",
        (str(user["user_id"]), body.role, body.active),
    )
    return {"user_id": user["user_id"], "email": body.email.lower(), "role": body.role, "active": body.active}


@router.get("/feedback", response_model=list[Feedback])
def feedback_queue(staff: AnyStaff, conn: StaffDb,
                   status_filter: Annotated[Literal["open", "in_review", "resolved"] | None,
                                            Query(alias="status")] = None):
    return conn.execute(
        """SELECT feedback_id, category, message, medicine_id, search_id, message_id, status, staff_response,
                  created_at, updated_at FROM app.feedback
           WHERE %s::text IS NULL OR status = %s ORDER BY created_at""", (status_filter, status_filter)).fetchall()


@router.patch("/feedback/{feedback_id}", response_model=Feedback)
def reply_feedback(feedback_id: int, body: FeedbackReplyRequest, staff: AnyStaff, conn: StaffDb):
    row = conn.execute(
        """UPDATE app.feedback SET status = %s, staff_response = COALESCE(%s, staff_response), updated_at = now()
           WHERE feedback_id = %s
           RETURNING feedback_id, category, message, medicine_id, search_id, message_id, status, staff_response,
                     created_at, updated_at""",
        (body.status, body.staff_response, feedback_id),
    ).fetchone()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Feedback not found")
    return row


# ---- curated interactions and alternatives: a pharmacist proposes, a different admin approves -----
_PROPOSAL_SELECT = """
    SELECT p.proposal_id, p.kind, a.set_id AS first_medicine_id,
           coalesce(an.value, ag.value) AS first_name, b.set_id AS second_medicine_id,
           coalesce(bn.value, bg.value) AS second_name, p.severity, p.statement, p.evidence_url, p.pharmacist_id,
           p.proposed_at, p.status, p.admin_id, p.decided_at, p.decision_notes
    FROM pharma.curation_proposals AS p
    JOIN pharma.label_versions AS a ON a.label_id = p.first_label_id
    JOIN pharma.label_versions AS b ON b.label_id = p.second_label_id
    LEFT JOIN pharma.label_attributes AS an ON an.label_id = a.label_id AND an.attribute = 'brand_name' AND an.position = 0
    LEFT JOIN pharma.label_attributes AS ag ON ag.label_id = a.label_id AND ag.attribute = 'generic_name' AND ag.position = 0
    LEFT JOIN pharma.label_attributes AS bn ON bn.label_id = b.label_id AND bn.attribute = 'brand_name' AND bn.position = 0
    LEFT JOIN pharma.label_attributes AS bg ON bg.label_id = b.label_id AND bg.attribute = 'generic_name' AND bg.position = 0
"""


@router.post("/curation", response_model=CurationProposal, status_code=status.HTTP_201_CREATED,
             summary="Propose a reviewed interaction or alternative")
def propose_curation(body: CurationRequest, staff: Pharmacist, conn: StaffDb):
    """A pharmacist proposes a pair with a summary (interaction, with severity) or a rationale
    (alternative), and an https evidence link. It goes live only after a different admin approves."""
    if body.kind == "interaction" and body.severity is None:
        raise HTTPException(422, "An interaction needs a severity")
    row = _call(conn, "SELECT pharma.propose_curation(%s, %s, %s::uuid, %s::uuid, %s, %s, %s) AS proposal_id",
                (str(staff["user_id"]), body.kind, body.first_medicine_id, body.second_medicine_id,
                 body.severity, body.statement, body.evidence_url))
    return conn.execute(_PROPOSAL_SELECT + " WHERE p.proposal_id = %s", (row["proposal_id"],)).fetchone()


@router.get("/curation", response_model=list[CurationProposal])
def list_curation(staff: AnyStaff, conn: StaffDb,
                  status_filter: Annotated[Literal["pending", "approved", "rejected"] | None, Query(alias="status")] = "pending",
                  limit: Annotated[int, Query(ge=1, le=200)] = 50):
    where, params = ("WHERE p.status = %s", [status_filter]) if status_filter else ("", [])
    return conn.execute(_PROPOSAL_SELECT + f" {where} ORDER BY p.proposed_at DESC LIMIT %s", (*params, limit)).fetchall()


@router.post("/curation/{proposal_id}/decision", response_model=CurationProposal, summary="Approve or reject a proposal")
def decide_curation(proposal_id: int, body: CurationDecisionRequest, staff: Admin, conn: StaffDb):
    _call(conn, "SELECT pharma.decide_curation(%s, %s, %s, %s) AS result",
          (str(staff["user_id"]), proposal_id, body.approve, body.notes))
    return conn.execute(_PROPOSAL_SELECT + " WHERE p.proposal_id = %s", (proposal_id,)).fetchone()


@router.delete("/curation/{kind}/{first_medicine_id}/{second_medicine_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_curation(kind: Literal["interaction", "alternative"], first_medicine_id: UUID, second_medicine_id: UUID,
                    staff: Admin, conn: StaffDb):
    row = _call(conn, "SELECT pharma.remove_curation(%s, %s, %s, %s) AS removed",
                (str(staff["user_id"]), kind, first_medicine_id, second_medicine_id))
    if not row["removed"]:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No live record for this pair")


# ---- pharmacy offers -------------------------------------------------------------------------------
_OFFER_SELECT = """SELECT offer_id, set_id AS medicine_id, pharmacy_name, city, country_code, availability, price,
                          currency, source_url, observed_at, entered_by, created_at
                   FROM pharma.market_offers"""


@router.post("/offers", response_model=StaffOffer, status_code=status.HTTP_201_CREATED, summary="Record a pharmacy offer")
def record_offer(body: OfferRequest, staff: AnyStaff, conn: StaffDb):
    """Records the price or stock a pharmacy reported, with the https page where it was seen. Give
    both price and currency, or neither."""
    if (body.price is None) != (body.currency is None):
        raise HTTPException(422, "Give both price and currency, or neither")
    if body.price is None and body.availability is None:
        raise HTTPException(422, "Give a price or an availability")
    row = _call(conn, """SELECT pharma.record_offer(%s, %s::uuid, %s, %s, %s, %s, %s::numeric, %s, %s,
                                                    coalesce(%s::timestamptz, clock_timestamp())) AS offer_id""",
                (str(staff["user_id"]), body.medicine_id, body.pharmacy_name, body.city, body.country_code,
                 body.availability, body.price, body.currency, body.source_url, body.observed_at))
    offer = conn.execute(_OFFER_SELECT + " WHERE offer_id = %s", (row["offer_id"],)).fetchone()
    offer["price"] = float(offer["price"]) if offer["price"] is not None else None
    return offer


@router.get("/offers", response_model=list[StaffOffer])
def list_offers(staff: AnyStaff, conn: StaffDb, medicine_id: UUID | None = None,
                limit: Annotated[int, Query(ge=1, le=500)] = 100):
    where, params = ("WHERE set_id = %s", [medicine_id]) if medicine_id else ("", [])
    rows = conn.execute(_OFFER_SELECT + f" {where} ORDER BY observed_at DESC LIMIT %s", (*params, limit)).fetchall()
    for row in rows:
        row["price"] = float(row["price"]) if row["price"] is not None else None
    return rows


@router.delete("/offers/{offer_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_offer(offer_id: int, staff: AnyStaff, conn: StaffDb):
    """Admins can remove any offer; a pharmacist only the ones they entered."""
    row = _call(conn, "SELECT pharma.remove_offer(%s, %s) AS removed", (str(staff["user_id"]), offer_id))
    if not row["removed"]:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Offer not found, or entered by someone else")


# Photos of boxes the search did not know ------------------------------------------------------------------

@router.get("/box-photos", response_model=list[BoxPhoto], summary="Photos given for boxes that were not known")
def list_box_photos(staff: AnyStaff, conn: StaffDb, status_filter: Annotated[Literal["pending", "approved"], Query(alias="status")] = "pending",
                    limit: Annotated[int, Query(ge=1, le=200)] = 50):
    return box_photos.waiting(conn, status_filter, limit)


@router.get("/box-photos/{photo_id}/image", summary="The photo itself")
def box_photo_image(photo_id: UUID, staff: AnyStaff, conn: StaffDb):
    image = box_photos.picture(conn, photo_id)
    if image is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Photo not found")
    return Response(image, media_type="image/jpeg", headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})


@router.post("/box-photos/{photo_id}/approve", response_model=BoxPhoto, summary="Teach the search a box")
def approve_box_photo(photo_id: UUID, body: BoxPhotoReview, staff: Pharmacist, conn: StaffDb):
    """The name, with its active ingredient, is then found by the search, the assistant and the photo search."""
    row = box_photos.approve(conn, photo_id, body.name, body.ingredient, body.company, str(staff["user_id"]))
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Photo not found")
    conn.commit()                                           # the names are read again from what is saved
    box_photos.forget_cache()
    return row


@router.delete("/box-photos/{photo_id}", status_code=status.HTTP_204_NO_CONTENT, summary="Delete a photo")
def refuse_box_photo(photo_id: UUID, staff: Pharmacist, conn: StaffDb):
    """For a photo that is not of a box, or that shows someone's name. A name learned from it stays."""
    if not box_photos.refuse(conn, photo_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Photo not found")
    conn.commit()
    box_photos.forget_cache()
