"""The language model: what is sent, retries and fallback models, and the conversation built on it."""

import httpx
import pytest

from app.config import get_settings
from app.services import llm


@pytest.fixture
def model(monkeypatch):
    """Turn the model on with a fake provider. Each reply is a text, an HTTP status, or
    (text, finish_reason); the last one repeats. Returns the requests sent."""
    def start(*replies, **env):
        monkeypatch.setenv("OPENAI_API_KEY", "test-key")
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        get_settings.cache_clear()
        llm._resting.clear()
        sent, queue = [], list(replies or ["Take care [1]."])

        def post(url, headers, json, timeout):
            sent.append({"url": url, "json": json, "timeout": timeout})
            reply = queue.pop(0) if len(queue) > 1 else queue[0]
            request = httpx.Request("POST", url)
            if isinstance(reply, int):
                return httpx.Response(reply, request=request, json={})
            text, finish = reply if isinstance(reply, tuple) else (reply, "stop")
            return httpx.Response(200, request=request, json={
                "choices": [{"message": {"content": text}, "finish_reason": finish}]})
        monkeypatch.setattr(llm.httpx, "post", post)
        monkeypatch.setattr(llm.time, "sleep", lambda _: None)
        return sent
    yield start
    monkeypatch.undo()
    get_settings.cache_clear()


def models(sent):
    return [r["json"]["model"] for r in sent]


def test_sends_to_the_configured_provider(model):
    sent = model(OPENAI_BASE_URL="https://ai.test/v1beta/openai/", OPENAI_MODEL="m1", OPENAI_REASONING_EFFORT="low")
    assert llm.generate("ar", "[1] Uses: pain", [], "شو استعمالاته؟") == "Take care [1]."
    assert sent[0]["url"] == "https://ai.test/v1beta/openai/chat/completions"
    body = sent[0]["json"]
    assert (body["model"], body["reasoning_effort"], body["max_tokens"]) == ("m1", "low", 2500)
    assert "Arabic" in body["messages"][0]["content"] and "[1] Uses: pain" in body["messages"][0]["content"]


def test_reasoning_effort_is_left_out_by_default(model):
    sent = model()
    llm.generate("en", "ctx", [], "q")
    assert "reasoning_effort" not in sent[0]["json"]


def test_busy_model_is_replaced_and_rests(model):
    sent = model(503, 429, "Hello", OPENAI_MODEL="a", OPENAI_FALLBACK_MODELS="b, c")
    assert llm.converse("en", [], "hi") == "Hello"
    assert models(sent) == ["a", "b", "c"]
    assert sent[0]["timeout"] == llm.SWITCH_SECONDS and sent[2]["timeout"] > llm.SWITCH_SECONDS
    llm.converse("en", [], "hi again")
    assert models(sent)[3:] == ["c"]   # the two that failed are not waited for again


def test_the_only_model_is_retried_once(model):
    sent = model(503, "Hello", OPENAI_MODEL="a")
    assert llm.converse("en", [], "hi") == "Hello" and models(sent) == ["a", "a"]


def test_gemini_has_fallback_models_without_configuration(model):
    model(OPENAI_BASE_URL="https://generativelanguage.googleapis.com/v1beta/openai", OPENAI_MODEL="gemini-3.8-flash")
    assert get_settings().llm_models == ["gemini-3.8-flash", "gemini-3.5-flash-lite",
                                         "gemini-3.1-flash-lite", "gemini-3.6-flash"]


def test_wrong_key_stops_at_once(model):
    sent = model(401, OPENAI_MODEL="a", OPENAI_FALLBACK_MODELS="b")
    with pytest.raises(llm.LLMUnavailable):
        llm.converse("en", [], "hi")
    assert models(sent) == ["a"]


@pytest.mark.parametrize("reply", [("Never take it wi", "length"), " ", 429, 500])
def test_unusable_replies_raise(model, reply):
    model(reply)
    with pytest.raises(llm.LLMUnavailable):
        llm.generate("en", "ctx", [], "q")


def test_markdown_is_dropped(model):
    model("**Uses:** pain\n* one\n- two")
    assert llm.converse("en", [], "q") == "Uses: pain\n• one\n• two"


def chat(client, message, **extra):
    response = client.post("/api/chat", json={"message": message, "language": "en", **extra})
    assert response.status_code == 200, response.text
    return response.json()


def test_general_questions_get_a_conversation(client, model):
    sent = model("Rest and drink water. See a doctor if it is sudden and severe.")
    history = [{"role": "user", "content": "hi"}, {"role": "assistant", "content": "Hello!"}]
    body = chat(client, "I have a headache, what should I do?", history=history)
    assert (body["status"], body["mode"], body["sources"], body["medicine"]) == ("answered", "general", [], None)
    assert "not from an approved label" in body["disclaimer"]
    messages = sent[0]["json"]["messages"]
    assert [m["content"] for m in messages[1:]] == ["hi", "Hello!", "I have a headache, what should I do?"]
    assert "never diagnose" in messages[0]["content"]


def test_replies_in_the_language_of_the_message(client, model):
    sent = model("أهلًا")
    body = chat(client, "عندي صداع شو أعمل؟")   # the page is set to English
    assert "Arabic" in sent[0]["json"]["messages"][0]["content"] and "نشرة معتمدة" in body["disclaimer"]


def test_emergencies_never_reach_the_model(client, model):
    sent = model()
    assert chat(client, "I took too many pills")["status"] == "urgent" and not sent


def test_busy_model_is_said_plainly(client, model):
    model(503)
    general = chat(client, "What is high blood pressure?")
    assert general["status"] == "no_match" and general["ai_busy"] and "busy" in general["text"]
    label = chat(client, "What is Tylenol Extra Strength used for?")
    assert label["mode"] == "label_excerpt" and label["ai_busy"] and label["sources"]


def test_whole_label_is_offered_and_only_cited_sources_return(client, model):
    sent = model("Keep it away from children [6]. It eases pain [1, 6]. Made up [99].")
    body = chat(client, "Where should I keep Tylenol Extra Strength?")
    context = sent[0]["json"]["messages"][0]["content"].split("\nCONTEXT\n", 1)[1]
    assert "Keep out of reach of children" in context
    assert body["mode"] == "llm"
    assert body["text"] == "Keep it away from children [1]. It eases pain [2] [1]. Made up."
    assert [s["n"] for s in body["sources"]] == [1, 2] and f"[6] {body['sources'][0]['title']}:" in context


def test_small_talk_after_a_medicine_answer(client, model):
    model("It eases pain [1].")
    first = chat(client, "What is Tylenol Extra Strength used for?")
    sent = model("You're welcome!")
    body = chat(client, "thanks a lot", context_medicine_id=first["medicine"]["medicine_id"])
    assert (body["mode"], body["medicine"], body["text"]) == ("general", None, "You're welcome!")
    assert "earlier in the conversation" in sent[0]["json"]["messages"][0]["content"]
