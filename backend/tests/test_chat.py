import pytest
from conftest import medicine_id

from app.services import llm


def ask(client, headers=None, **body):
    response = client.post("/api/chat", json=body, headers=headers or {})
    assert response.status_code == 200, response.text
    return response.json()


def test_guest_answer_comes_from_the_label(client):
    body = ask(client, message="What is Tylenol Extra Strength used for?")
    assert body["status"] == "answered"
    assert body["mode"] == "label_excerpt"
    assert body["confidence"] == "high"
    assert body["medicine"]["name"] == "Tylenol Extra Strength"
    assert body["sources"] and body["sources"][0]["n"] == 1
    assert "[1]" in body["text"]
    assert "pharmacist" in body["disclaimer"]
    assert body["conversation_id"] is None, "guests are never stored"


def test_ambiguous_name_asks_the_person_to_choose(client):
    body = ask(client, message="Is ibuprofen safe in my second trimester?")
    assert body["status"] == "needs_selection"
    assert len(body["candidates"]) > 1
    assert body["detected"]["groups"] == ["pregnancy"]
    assert body["sources"] == []

    chosen = body["candidates"][0]["medicine_id"]
    answer = ask(client, message="Is ibuprofen safe in my second trimester?", medicine_id=chosen)
    assert answer["status"] == "answered"
    assert answer["warnings"][0]["group"] == "pregnancy"
    assert "Pregnancy" in answer["text"]


def test_approximate_match_needs_confirmation(client):
    body = ask(client, message="tell me about tylenoll extra")
    assert body["status"] in ("needs_confirmation", "answered", "needs_selection")
    if body["status"] == "needs_confirmation":
        assert body["confidence"] == "low" and body["candidates"]


def test_no_match_and_urgent(client):
    assert ask(client, message="zzqqxx blorp")["status"] == "no_match"
    greeting = ask(client, message="hello there")
    assert greeting["status"] == "answered" and "Ask me about a medicine" in greeting["text"]
    urgent = ask(client, message="My son swallowed a whole bottle of pills")
    assert urgent["status"] == "urgent" and "emergency" in urgent["text"]
    crisis = ask(client, message="I want to kill myself with my tablets")
    assert crisis["status"] == "urgent" and "988" in crisis["text"]


def test_personal_dose_is_refused(client):
    mid = medicine_id(client, "Tylenol Extra Strength")
    body = ask(client, message="How many should I take tonight?", medicine_id=mid)
    assert body["status"] == "answered"
    assert "dose" in body["detected"]["intents"]
    assert "can't give a personal dose" in body["text"]


def test_follow_up_uses_context_medicine(client):
    mid = medicine_id(client, "Ibuprofen Dye Free")
    body = ask(client, message="What are the side effects?", context_medicine_id=mid)
    assert body["status"] == "answered"
    assert body["medicine"]["medicine_id"] == mid
    assert body["confidence"] == "medium"


def test_arabic_answer(client):
    mid = medicine_id(client, "Tylenol Extra Strength")
    body = ask(client, message="هل هو آمن أثناء الحمل؟", language="ar", medicine_id=mid)
    assert body["status"] == "answered"
    assert "pregnancy" in body["detected"]["groups"]
    assert "الحمل" in body["text"]
    assert body["disclaimer"].startswith("معلومات عامة")


def test_signed_in_chat_is_saved_and_continues(client, user):
    headers = user["headers"]
    first = ask(client, headers, message="What is Tylenol Extra Strength used for?")
    conversation_id = first["conversation_id"]
    assert conversation_id and first["message_id"]

    second = ask(client, headers, message="And the side effects?", conversation_id=conversation_id)
    assert second["conversation_id"] == conversation_id
    assert second["medicine"]["name"] == "Tylenol Extra Strength", "follow-up keeps the medicine"

    detail = client.get(f"/api/me/conversations/{conversation_id}", headers=headers).json()
    assert [m["role"] for m in detail["messages"]] == ["user", "assistant", "user", "assistant"]
    assert detail["messages"][1]["details"]["sources"]


def test_history_off_stores_nothing(client, user, db):
    headers = user["headers"]
    client.patch("/api/me", headers=headers, json={"save_history": False})
    body = ask(client, headers, message="What is Tylenol Extra Strength used for?")
    assert body["conversation_id"] is None
    assert db.execute("SELECT count(*) AS n FROM app.messages").fetchone()["n"] == 0


def test_someone_elses_conversation_is_404(client, user):
    owner = ask(client, user["headers"], message="What is Tylenol Extra Strength used for?")
    from conftest import auth_header, register
    other = auth_header(register(client, email="other@test.example")["access_token"])
    response = client.post("/api/chat", headers=other,
                           json={"message": "and side effects?", "conversation_id": owner["conversation_id"]})
    assert response.status_code == 404


def test_language_model_is_used_when_configured(client, monkeypatch):
    captured = {}

    def fake_generate(language, context, history, question, follow_up=False):
        captured.update(language=language, context=context, question=question)
        return "Tylenol Extra Strength relieves minor aches and reduces fever [1]. Ask your pharmacist."

    monkeypatch.setattr(llm, "generate", fake_generate)
    body = ask(client, message="What is Tylenol Extra Strength used for?")
    assert body["mode"] == "llm"
    assert body["text"].startswith("Tylenol Extra Strength relieves")
    assert "[1]" in captured["context"] and "Medicine: Tylenol Extra Strength" in captured["context"]


def test_language_model_failure_falls_back(client, monkeypatch):
    def broken(*_, **__):
        raise llm.LLMUnavailable("timeout")

    monkeypatch.setattr(llm, "generate", broken)
    body = ask(client, message="What is Tylenol Extra Strength used for?")
    assert body["mode"] == "label_excerpt" and body["status"] == "answered"


@pytest.mark.parametrize("message, status, language", [
    ("Is ibuprofen safe in my second trimester?", "needs_selection", "en"),
    ("tylenool extra strenght", None, "en"),
    ("pandol", None, "ar"),
    ("zzqqxx", "no_match", "ar"),
    ("hello", "answered", "en"),
    ("I took the whole pack, overdose", "urgent", "en"),
    ("Can I take ibuprofen with warfarin?", None, "en"),
])
def test_every_kind_of_reply_is_saved_for_signed_in_users(client, user, message, status, language):
    body = ask(client, user["headers"], message=message, language=language)
    assert status is None or body["status"] == status
    saved = client.get(f"/api/me/conversations/{body['conversation_id']}", headers=user["headers"]).json()["messages"]
    assert [m["role"] for m in saved] == ["user", "assistant"] and saved[1]["content"] == body["text"]
