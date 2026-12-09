from conftest import medicine_id

from app.config import get_settings
from app.services import translate


def search(client, q):
    response = client.get("/api/medicines/search", params={"q": q, "limit": 10})
    assert response.status_code == 200, response.text
    return response.json()


def test_arabic_and_international_names(client):
    body = search(client, "باراسيتامول")
    assert body["count"] > 0 and body["interpreted_as"]["query"] == "acetaminophen"
    assert body["interpreted_as"]["kind"] == "ingredient_name"

    assert search(client, "paracetamol")["interpreted_as"]["kind"] == "international_name"
    assert search(client, "paracetamol")["count"] > 0

    brand = search(client, "بروفين 400")
    assert brand["interpreted_as"]["kind"] == "regional_brand" and brand["count"] > 0
    assert brand["interpreted_as"]["query"].startswith("ibuprofen")

    assert search(client, "الأموكسيسيلين")["interpreted_as"]["query"] == "amoxicillin", "article and hamza"
    assert search(client, "ميتفرمين")["interpreted_as"]["query"] == "metformin", "small spelling slip"
    assert search(client, "Advil")["interpreted_as"] is None


def test_unknown_arabic_word_finds_nothing(client):
    body = search(client, "دواء")
    assert body["count"] == 0 and body["interpreted_as"] is None


def test_assistant_understands_arabic_names(client):
    body = client.post("/api/chat", json={"message": "هل بروفين آمن أثناء الحمل؟", "language": "ar"}).json()
    assert body["status"] == "needs_selection"
    assert all("IBUPROFEN" in " ".join(c["ingredients"]).upper() for c in body["candidates"])


def fake_translations(monkeypatch, calls):
    def fake(name, texts, target):
        calls.append(list(texts))
        return [f"[ع] {t[:40]}" for t in texts]
    monkeypatch.setattr(translate, "call_provider", fake)
    settings = get_settings()
    settings.translation_provider, settings.libretranslate_url = "libretranslate", "http://translator.local"


def test_arabic_answer_is_translated_and_cached(client, monkeypatch, db):
    calls = []
    fake_translations(monkeypatch, calls)
    mid = medicine_id(client, "Tylenol Extra Strength")
    body = client.post("/api/chat", json={"message": "ما استخدامات هذا الدواء؟", "language": "ar",
                                          "medicine_id": mid}).json()
    assert body["status"] == "answered" and body["translated"] is True
    assert "[ع]" in body["text"] and "ترجمة آلية" in body["text"]
    assert len(calls) == 1
    cached = db.execute("SELECT count(*) AS n FROM app.translations").fetchone()["n"]
    assert cached >= 1

    client.post("/api/chat", json={"message": "ما استخدامات هذا الدواء؟", "language": "ar", "medicine_id": mid})
    assert len(calls) == 1, "the second answer comes from the cache"


def test_label_translation_endpoint(client, monkeypatch):
    mid = medicine_id(client, "Tylenol Extra Strength")
    assert client.get(f"/api/medicines/{mid}/translation").status_code == 503
    fake_translations(monkeypatch, [])
    body = client.get(f"/api/medicines/{mid}/translation", params={"language": "ar"}).json()
    assert body["provider"] == "libretranslate" and body["fields"]["uses"].startswith("[ع]")
    assert body["fields"]["side_effects"] is None or body["fields"]["side_effects"].startswith("[ع]")
    assert "reference" in body["note"]
    assert client.get(f"/api/medicines/{mid}/translation", params={"language": "en"}).status_code == 422


def test_translation_failure_keeps_english(client, monkeypatch):
    def broken(*_):
        raise translate.TranslationUnavailable("down")
    monkeypatch.setattr(translate, "call_provider", broken)
    settings = get_settings()
    settings.translation_provider, settings.libretranslate_url = "libretranslate", "http://translator.local"
    mid = medicine_id(client, "Tylenol Extra Strength")
    body = client.post("/api/chat", json={"message": "ما استخدامات هذا الدواء؟", "language": "ar",
                                          "medicine_id": mid}).json()
    assert body["status"] == "answered" and body["translated"] is False
    assert "نص النشرة بالإنجليزية" in body["text"]
    assert client.get(f"/api/medicines/{mid}/translation").status_code == 502


def test_libretranslate_client(monkeypatch):
    import httpx

    def handler(request: httpx.Request) -> httpx.Response:
        import json
        payload = json.loads(request.content)
        assert request.url.path == "/translate" and payload["target"] == "ar" and payload["source"] == "en"
        return httpx.Response(200, json={"translatedText": ["مرحبا" for _ in payload["q"]]})

    transport = httpx.MockTransport(handler)
    real_post = httpx.post
    monkeypatch.setattr(httpx, "post", lambda url, **kw: httpx.Client(transport=transport).post(url, **kw))
    settings = get_settings()
    old = settings.libretranslate_url
    settings.libretranslate_url = "http://translator.local"
    try:
        assert translate.call_provider("libretranslate", ["Hello", "World"], "ar") == ["مرحبا", "مرحبا"]
    finally:
        settings.libretranslate_url = old
        monkeypatch.setattr(httpx, "post", real_post)
