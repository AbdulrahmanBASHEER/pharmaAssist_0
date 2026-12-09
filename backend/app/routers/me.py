"""Personal data for signed-in users: conversations, search history, saved medicines,
notifications and feedback."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Response, status

from ..schemas import (ConversationDetail, ConversationSummary, CreateConversationRequest, Feedback,
                       FeedbackRequest, Notification, RenameConversationRequest, SavedMedicine,
                       SaveMedicineRequest, SearchHistoryItem)
from ..security import CurrentUser, Db
from ..services import catalogue

router = APIRouter(prefix="/api/me", tags=["personal data"])

_CONVERSATION = """SELECT c.conversation_id, c.title, c.created_at, c.updated_at,
                          (SELECT count(*) FROM app.messages m WHERE m.conversation_id = c.conversation_id)::int
                              AS message_count,
                          (SELECT m.medicine_id FROM app.messages m
                           WHERE m.conversation_id = c.conversation_id AND m.medicine_id IS NOT NULL
                           ORDER BY m.message_id DESC LIMIT 1) AS last_medicine_id
                   FROM app.conversations c"""


def _conversation(conn, user_id, conversation_id) -> dict:
    row = conn.execute(_CONVERSATION + " WHERE c.conversation_id = %s AND c.user_id = %s",
                       (conversation_id, user_id)).fetchone()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found")
    return row


# ---- conversations ------------------------------------------------------------------------
@router.get("/conversations", response_model=list[ConversationSummary])
def list_conversations(user: CurrentUser, conn: Db,
                       q: Annotated[str | None, Query(max_length=120)] = None,
                       limit: Annotated[int, Query(ge=1, le=100)] = 50):
    if q:
        return conn.execute(_CONVERSATION + """ WHERE c.user_id = %s AND (c.title ILIKE %s OR EXISTS (
                                SELECT 1 FROM app.messages m WHERE m.conversation_id = c.conversation_id
                                AND m.content ILIKE %s)) ORDER BY c.updated_at DESC LIMIT %s""",
                            (user["user_id"], f"%{q}%", f"%{q}%", limit)).fetchall()
    return conn.execute(_CONVERSATION + " WHERE c.user_id = %s ORDER BY c.updated_at DESC LIMIT %s",
                        (user["user_id"], limit)).fetchall()


@router.post("/conversations", response_model=ConversationSummary, status_code=status.HTTP_201_CREATED)
def create_conversation(body: CreateConversationRequest, user: CurrentUser, conn: Db):
    conversation_id = conn.execute(
        "INSERT INTO app.conversations (user_id, title) VALUES (%s, %s) RETURNING conversation_id",
        (user["user_id"], body.title.strip()),
    ).fetchone()["conversation_id"]
    return _conversation(conn, user["user_id"], conversation_id)


@router.get("/conversations/{conversation_id}", response_model=ConversationDetail)
def get_conversation(conversation_id: UUID, user: CurrentUser, conn: Db):
    conversation = _conversation(conn, user["user_id"], conversation_id)
    messages = conn.execute(
        """SELECT message_id, role, content, medicine_id, label_id, details, created_at
           FROM app.messages WHERE conversation_id = %s ORDER BY message_id""",
        (conversation_id,),
    ).fetchall()
    return {**conversation, "messages": messages}


@router.patch("/conversations/{conversation_id}", response_model=ConversationSummary)
def rename_conversation(conversation_id: UUID, body: RenameConversationRequest, user: CurrentUser, conn: Db):
    _conversation(conn, user["user_id"], conversation_id)
    conn.execute("UPDATE app.conversations SET title = %s, updated_at = now() WHERE conversation_id = %s",
                 (body.title.strip(), conversation_id))
    return _conversation(conn, user["user_id"], conversation_id)


@router.delete("/conversations/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(conversation_id: UUID, user: CurrentUser, conn: Db):
    _conversation(conn, user["user_id"], conversation_id)
    conn.execute("DELETE FROM app.conversations WHERE conversation_id = %s", (conversation_id,))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---- search history -----------------------------------------------------------------------
@router.get("/searches", response_model=list[SearchHistoryItem])
def list_searches(user: CurrentUser, conn: Db, limit: Annotated[int, Query(ge=1, le=200)] = 50):
    return conn.execute(
        """SELECT search_id, query, result_count, top_medicine_id, searched_at FROM app.search_history
           WHERE user_id = %s ORDER BY searched_at DESC LIMIT %s""",
        (user["user_id"], limit),
    ).fetchall()


@router.delete("/searches", status_code=status.HTTP_204_NO_CONTENT)
def clear_searches(user: CurrentUser, conn: Db):
    conn.execute("DELETE FROM app.search_history WHERE user_id = %s", (user["user_id"],))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete("/searches/{search_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_search(search_id: int, user: CurrentUser, conn: Db):
    deleted = conn.execute("DELETE FROM app.search_history WHERE search_id = %s AND user_id = %s",
                           (search_id, user["user_id"])).rowcount
    if not deleted:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Search not found")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---- saved medicines ----------------------------------------------------------------------
def _saved_rows(conn, user_id, medicine_id=None) -> list[dict]:
    rows = conn.execute(
        """SELECT s.medicine_id, s.label_id AS saved_label_id, s.saved_at,
                  m.label_id AS current_label_id, m.attributes, m.effective_date, m.source_url, m.published_at
           FROM app.saved_medicines s
           LEFT JOIN pharma_api.medicines m ON m.medicine_id = s.medicine_id
           WHERE s.user_id = %s AND (%s::uuid IS NULL OR s.medicine_id = %s::uuid)
           ORDER BY s.saved_at DESC""",
        (user_id, medicine_id, medicine_id),
    ).fetchall()
    out = []
    for r in rows:
        current = None
        if r["current_label_id"]:
            current = catalogue.brief({"medicine_id": r["medicine_id"], "label_id": r["current_label_id"],
                                       "attributes": r["attributes"], "effective_date": r["effective_date"],
                                       "source_url": r["source_url"]})
        state = "withdrawn" if current is None else (
            "current" if r["current_label_id"] == r["saved_label_id"] else "label_updated")
        out.append({"medicine_id": r["medicine_id"], "saved_label_id": r["saved_label_id"],
                    "saved_at": r["saved_at"], "current": current, "status": state,
                    "published_at": r["published_at"]})
    return out


@router.get("/saved-medicines", response_model=list[SavedMedicine])
def list_saved(user: CurrentUser, conn: Db):
    return _saved_rows(conn, user["user_id"])


@router.post("/saved-medicines", response_model=SavedMedicine, status_code=status.HTTP_201_CREATED)
def save_medicine(body: SaveMedicineRequest, user: CurrentUser, conn: Db):
    row = catalogue.get_medicine(conn, body.medicine_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Medicine not found in the approved catalogue")
    conn.execute(
        """INSERT INTO app.saved_medicines (user_id, medicine_id, label_id) VALUES (%s, %s, %s)
           ON CONFLICT (user_id, medicine_id) DO UPDATE SET label_id = EXCLUDED.label_id""",
        (user["user_id"], body.medicine_id, row["label_id"]),
    )
    return _saved_rows(conn, user["user_id"], body.medicine_id)[0]


@router.post("/saved-medicines/{medicine_id}/acknowledge", response_model=SavedMedicine,
             summary="Mark a label change as seen")
def acknowledge_saved(medicine_id: UUID, user: CurrentUser, conn: Db):
    row = catalogue.get_medicine(conn, medicine_id)
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Medicine not found in the approved catalogue")
    updated = conn.execute(
        "UPDATE app.saved_medicines SET label_id = %s WHERE user_id = %s AND medicine_id = %s",
        (row["label_id"], user["user_id"], medicine_id),
    ).rowcount
    if not updated:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This medicine is not saved")
    return _saved_rows(conn, user["user_id"], medicine_id)[0]


@router.delete("/saved-medicines/{medicine_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_saved(medicine_id: UUID, user: CurrentUser, conn: Db):
    deleted = conn.execute("DELETE FROM app.saved_medicines WHERE user_id = %s AND medicine_id = %s",
                           (user["user_id"], medicine_id)).rowcount
    if not deleted:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "This medicine is not saved")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---- notifications ------------------------------------------------------------------------
@router.get("/notifications", response_model=list[Notification])
def notifications(user: CurrentUser, conn: Db):
    """Label changes for saved medicines, and staff replies to the user's feedback."""
    items: list[dict] = []
    if user["notify_label_changes"]:
        for saved in _saved_rows(conn, user["user_id"]):
            if saved["status"] == "label_updated":
                name = saved["current"]["name"]
                items.append({"kind": "label_updated", "title": f"{name}: label updated",
                              "body": "A newer approved label is live. Review its warnings.",
                              "medicine_id": saved["medicine_id"], "created_at": saved["published_at"]})
            elif saved["status"] == "withdrawn":
                items.append({"kind": "label_withdrawn", "title": "A saved medicine was withdrawn",
                              "body": "Its label is no longer in the approved catalogue. Ask your pharmacist.",
                              "medicine_id": saved["medicine_id"], "created_at": None})
    if user["notify_feedback_replies"]:
        for f in conn.execute(
            """SELECT feedback_id, status, staff_response, updated_at FROM app.feedback
               WHERE user_id = %s AND staff_response IS NOT NULL
                 AND (user_seen_at IS NULL OR user_seen_at < updated_at)
               ORDER BY updated_at DESC""", (user["user_id"],)).fetchall():
            items.append({"kind": "feedback_reply", "title": f"Reply to your feedback #{f['feedback_id']}",
                          "body": f["staff_response"], "feedback_id": f["feedback_id"], "created_at": f["updated_at"]})
    return items


# ---- feedback -----------------------------------------------------------------------------
_FEEDBACK = """SELECT feedback_id, category, message, medicine_id, search_id, message_id, status, staff_response,
                      created_at, updated_at FROM app.feedback"""


@router.post("/feedback", response_model=Feedback, status_code=status.HTTP_201_CREATED)
def create_feedback(body: FeedbackRequest, user: CurrentUser, conn: Db):
    if body.search_id is not None and not conn.execute(
            "SELECT 1 FROM app.search_history WHERE search_id = %s AND user_id = %s",
            (body.search_id, user["user_id"])).fetchone():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Search not found")
    if body.message_id is not None and not conn.execute(
            """SELECT 1 FROM app.messages m JOIN app.conversations c USING (conversation_id)
               WHERE m.message_id = %s AND c.user_id = %s""", (body.message_id, user["user_id"])).fetchone():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Message not found")
    if body.medicine_id is not None and not conn.execute(
            "SELECT 1 FROM pharma.label_sets WHERE set_id = %s", (body.medicine_id,)).fetchone():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Medicine not found")
    feedback_id = conn.execute(
        """INSERT INTO app.feedback (user_id, category, message, medicine_id, search_id, message_id)
           VALUES (%s, %s, %s, %s, %s, %s) RETURNING feedback_id""",
        (user["user_id"], body.category, body.message.strip(), body.medicine_id, body.search_id, body.message_id),
    ).fetchone()["feedback_id"]
    return conn.execute(_FEEDBACK + " WHERE feedback_id = %s", (feedback_id,)).fetchone()


@router.get("/feedback", response_model=list[Feedback])
def list_feedback(user: CurrentUser, conn: Db):
    rows = conn.execute(_FEEDBACK + " WHERE user_id = %s ORDER BY created_at DESC", (user["user_id"],)).fetchall()
    conn.execute("UPDATE app.feedback SET user_seen_at = now() WHERE user_id = %s AND staff_response IS NOT NULL",
                 (user["user_id"],))
    return rows
