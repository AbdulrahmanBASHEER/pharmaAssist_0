"""The language model client: what it sends, and when it hands over to label quotes."""

import httpx
import pytest

from app.config import get_settings
from app.services import llm


@pytest.fixture
def model(monkeypatch):
    """Turn the model on with a fake provider. Call it with the reply; it returns the requests sent."""
    def start(content="Take care [1].", finish="stop", status=200, **env):
        monkeypatch.setenv("OPENAI_API_KEY", "test-key")
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        get_settings.cache_clear()
        sent = []

        def post(url, headers, json, timeout):
            sent.append({"url": url, "headers": headers, "json": json})
            return httpx.Response(status, request=httpx.Request("POST", url), json={
                "choices": [{"message": {"content": content}, "finish_reason": finish}]})
        monkeypatch.setattr(llm.httpx, "post", post)
        return sent
    yield start
    monkeypatch.undo()
    get_settings.cache_clear()


def test_sends_to_the_configured_provider(model):
    sent = model(OPENAI_BASE_URL="https://ai.test/v1beta/openai/", OPENAI_MODEL="m1", OPENAI_REASONING_EFFORT="low")
    assert llm.generate("ar", "[1] Uses: pain", [], "شو استعمالاته؟") == "Take care [1]."
    assert sent[0]["url"] == "https://ai.test/v1beta/openai/chat/completions"
    body = sent[0]["json"]
    assert (body["model"], body["reasoning_effort"], body["max_tokens"]) == ("m1", "low", 2500)
    assert "Reply in Arabic" in body["messages"][0]["content"]


def test_reasoning_effort_is_left_out_by_default(model):
    sent = model()
    llm.generate("en", "ctx", [], "q")
    assert "reasoning_effort" not in sent[0]["json"]


@pytest.mark.parametrize("reply", [
    {"finish": "length"},            # cut off: could lose its warning
    {"content": None}, {"content": " "},
    {"status": 401}, {"status": 429}])
def test_unusable_replies_raise(model, reply):
    model(**reply)
    with pytest.raises(llm.LLMUnavailable):
        llm.generate("en", "ctx", [], "q")


def test_chat_answers_with_the_model_then_falls_back(client, model):
    ask = {"message": "What are the side effects of ibuprofen?", "language": "en"}
    first = client.post("/api/chat", json=ask).json()
    if first["status"] == "needs_selection":
        ask["medicine_id"] = first["candidates"][0]["medicine_id"]
    model(content="It can upset your stomach [1].")
    body = client.post("/api/chat", json=ask).json()
    assert (body["mode"], body["text"]) == ("llm", "It can upset your stomach [1].")
    model(finish="length")
    body = client.post("/api/chat", json=ask).json()
    assert body["mode"] == "label_excerpt" and body["sources"]
