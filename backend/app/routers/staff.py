"""Pharmacist and admin workflows. The frontend has no staff screens yet; these routes let the
team review and publish labels through the API docs or future screens. Every action derives
the actor from the signed-in account, and the database functions enforce the roles again."""

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from psycopg import Connection
from psycopg.errors import InsufficientPrivilege, RaiseException

from ..db import get_staff_db
from ..schemas import (Feedback, FeedbackReplyRequest, NotesRequest, PublishRequest, ReviewQueueItem,
                       ReviewRequest, StaffMemberRequest)
from ..security import require_staff
from ..services import catalogue

router = APIRouter(prefix="/api/staff", tags=["staff"])
StaffDb = Annotated[Connection, Depends(get_staff_db)]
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
