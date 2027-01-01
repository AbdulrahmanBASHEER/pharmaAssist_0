from fastapi import APIRouter, HTTPException, Request, status

from ..config import get_settings
from ..ratelimit import RateLimiter, client_key
from ..schemas import ChatRequest, ChatResponse
from ..security import Db, OptionalUser
from ..services import answer_cache, assistant

router = APIRouter(prefix="/api", tags=["assistant"])
chat_limiter = RateLimiter("chat", get_settings().chat_rate_per_minute)


def _owned_conversation(conn, conversation_id, user_id) -> dict:
    row = conn.execute(
        "SELECT conversation_id, title FROM app.conversations WHERE conversation_id = %s AND user_id = %s",
        (conversation_id, user_id),
    ).fetchone()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found")
    return row


@router.post("/chat", response_model=ChatResponse, summary="Ask the assistant")
def chat(body: ChatRequest, conn: Db, user: OptionalUser, request: Request):
    """Finds the medicine in the approved catalogue and answers from its label only. With a language
    model set, a message that names no medicine gets a general reply (`mode: general`).

    Guests: nothing is stored; send recent turns in `history` and the previous answer's medicine in
    `context_medicine_id`. Signed-in users with history on: the exchange is saved to
    `conversation_id`, or to a new conversation when none is given."""
    chat_limiter.check(str(user["user_id"]) if user else client_key(request))

    history = [turn.model_dump() for turn in body.history]
    context_medicine_id = body.context_medicine_id
    conversation = None
    store = bool(user and user["save_history"])

    if user and body.conversation_id:
        conversation = _owned_conversation(conn, body.conversation_id, user["user_id"])
        rows = conn.execute(
            """SELECT role, content, medicine_id FROM app.messages WHERE conversation_id = %s
               ORDER BY message_id DESC LIMIT 6""",
            (conversation["conversation_id"],),
        ).fetchall()
        history = [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]
        if context_medicine_id is None:
            context_medicine_id = next((r["medicine_id"] for r in rows if r["medicine_id"]), None)

    question = body.message.strip()
    first = not (history or context_medicine_id or body.medicine_id or body.with_medicine_id)
    result = answer_cache.find(question, body.language) if first else None
    if result is None:
        result = assistant.answer(
            conn, message=question, language=body.language, medicine_id=body.medicine_id,
            context_medicine_id=context_medicine_id, history=history, with_medicine_id=body.with_medicine_id,
        )
        if first:
            answer_cache.keep(question, body.language, result)

    if store:
        if conversation is None:
            title = body.message.strip()
            title = title if len(title) <= 60 else title[:57].rsplit(" ", 1)[0] + "…"
            conversation = conn.execute(
                "INSERT INTO app.conversations (user_id, title) VALUES (%s, %s) RETURNING conversation_id, title",
                (user["user_id"], title),
            ).fetchone()
        medicine = result["medicine"]
        conn.execute(
            """INSERT INTO app.messages (conversation_id, role, content, medicine_id, label_id)
               VALUES (%s, 'user', %s, %s, %s)""",
            (conversation["conversation_id"], body.message.strip(),
             medicine["medicine_id"] if medicine else None, medicine["label_id"] if medicine else None),
        )
        details = {key: result[key] for key in ("status", "mode", "confidence", "candidates", "warnings",
                                                "sources", "detected", "follow_up")}
        details.update({key: result[key] for key in ("interaction", "pair_medicine_id", "translated", "ai_busy", "disclaimer")
                        if result.get(key)})
        if medicine:
            details["medicine"] = medicine
        message_id = conn.execute(
            """INSERT INTO app.messages (conversation_id, role, content, medicine_id, label_id, details)
               VALUES (%s, 'assistant', %s, %s, %s, %s::jsonb) RETURNING message_id""",
            (conversation["conversation_id"], result["text"], medicine["medicine_id"] if medicine else None,
             medicine["label_id"] if medicine else None, assistant.as_json(details)),
        ).fetchone()["message_id"]
        conn.execute("UPDATE app.conversations SET updated_at = now() WHERE conversation_id = %s",
                     (conversation["conversation_id"],))
        result["conversation_id"] = conversation["conversation_id"]
        result["message_id"] = message_id
    return result
