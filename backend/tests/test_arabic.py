from conftest import medicine_id

import pytest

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
    assert body["status"] == "answered" and body["mode"] == "palestine", "a name used here is answered from sources here"
    assert "ibuprofen" in body["text"] and "الأسبوع 20" in body["text"], "with the later warning of the US label"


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
    assert "ملخص عربي مبسّط" in body["text"] and "treats" not in body["text"].lower()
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


def test_long_text_is_translated_whole(client, monkeypatch, db):
    calls = []

    def fake(name, texts, target):
        calls.append(sum(map(len, texts)))
        return [t.upper() for t in texts]
    fake_translations(monkeypatch, [])
    monkeypatch.setattr(translate, "call_provider", fake)
    text = "\n\n".join(f"Paragraph {i}. It has a warning number {i}. " + "Read it all. " * 20 for i in range(60))
    assert "".join(translate.split(text)) == text
    assert translate.translate_texts(db, [text, "", "Short."]) == [text.upper(), "", "SHORT."]
    assert len(calls) > 1 and max(calls) <= translate.BATCH_CHARS


def test_translated_parts_survive_a_failure(client, monkeypatch, db):
    good = []

    def flaky(name, texts, target):
        if any("BAD" in t for t in texts):
            raise translate.TranslationUnavailable("quota")
        good.extend(texts)
        return ["ع" for _ in texts]
    fake_translations(monkeypatch, [])
    monkeypatch.setattr(translate, "call_provider", flaky)
    first, second = "Good text. " * 300, "BAD text. " * 300
    with pytest.raises(translate.TranslationUnavailable):
        translate.translate_texts(db, [first, second])
    done = len(good)
    assert done >= 1
    with pytest.raises(translate.TranslationUnavailable):
        translate.translate_texts(db, [first, second])
    assert len(good) == done, "finished parts come from the cache"


def test_one_whole_section_translation(client, monkeypatch):
    fake_translations(monkeypatch, [])
    mid = medicine_id(client, "Tylenol Extra Strength")
    body = client.get(f"/api/medicines/{mid}/translation", params={"field": "warnings"}).json()
    assert list(body["fields"]) == ["warnings"] and body["safety"] == {g: [] for g in body["safety"]}
    assert client.get(f"/api/medicines/{mid}/translation", params={"field": "secrets"}).status_code == 422


def test_interaction_passages_in_arabic(client, monkeypatch):
    first, second = medicine_id(client, "Advil"), medicine_id(client, "Tylenol Extra Strength")
    params = {"first": first, "second": second, "language": "ar"}
    assert client.get("/api/interactions", params=params).json()["translated"] is False
    fake_translations(monkeypatch, [])
    body = client.get("/api/interactions", params=params).json()
    assert body["translated"] is bool(body["mentions"] or body["reviewed"])
    assert all(m["text"].startswith("[ع]") for m in body["mentions"])
    assert client.get("/api/interactions", params={**params, "language": "en"}).json()["translated"] is False


def test_model_translation_gets_room_for_a_whole_label(monkeypatch):
    from json import dumps, loads

    import httpx

    from app.services import llm
    seen = {}

    def post(url, json=None, timeout=None, **_):
        seen.update(body=json, timeout=timeout)
        texts = loads(json["messages"][1]["content"])
        reply = dumps(["ع " + t for t in texts], ensure_ascii=False)
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"choices": [{"message": {"content": f"```json\n{reply}\n```"}, "finish_reason": "stop"}]})
    monkeypatch.setattr(llm.httpx, "post", post)
    settings = get_settings()
    monkeypatch.setattr(settings, "openai_api_key", "test-key")
    assert translate.call_provider("llm", ["Take with food.", "Ask a doctor."], "ar") == ["ع Take with food.", "ع Ask a doctor."]
    assert seen["body"]["max_tokens"] >= 8000 and "Arabic" in seen["body"]["messages"][0]["content"]


def test_one_slip_in_a_regional_brand_is_understood(client):
    body = client.get("/api/medicines/search", params={"q": "pandol"}).json()
    assert body["interpreted_as"]["query"] == "acetaminophen" and body["results"]
    assert client.get("/api/medicines/search", params={"q": "lasix"}).json()["interpreted_as"]["query"] == "furosemide", "not Losec"
    chat = client.post("/api/chat", json={"message": "pandol", "language": "ar"}).json()
    assert chat["status"] == "answered" and "pandol" in chat["text"], "says how it read the name"
    assert "Panadol" in chat["text"] and "paracetamol" in chat["text"]


def test_a_label_without_a_written_summary_lists_its_own_terms(client):
    """Read by eye on the vardenafil and capecitabine labels."""
    body = client.get(f"/api/medicines/{medicine_id(client, 'vardenafil')}/arabic").json()
    assert body["ingredients"] == ["فاردينافيل"] and body["fields"]["uses"] == "ضعف الانتصاب."
    assert "النترات" in body["fields"]["contraindications"] and "الصداع" in body["fields"]["side_effects"]
    capecitabine = client.get(f"/api/medicines/{medicine_id(client, 'capecitabine')}/arabic").json()
    assert "السرطان" in capecitabine["fields"]["uses"] and "قد يضر الجنين" in capecitabine["safety"]["pregnancy"]


def test_every_catalogue_label_has_an_arabic_summary(client, db):
    from app.services import arabic_leaflets, catalogue, label_terms
    latin = arabic_leaflets.re.compile(r"[A-Za-z]{4,}")
    unread = 0
    for row in db.execute("SELECT medicine_id FROM pharma_api.medicines").fetchall():
        summary = catalogue.summarize(catalogue.get_medicine(db, row["medicine_id"]))
        leaflet = arabic_leaflets.for_label(summary)
        assert leaflet, summary["name"]
        for key in arabic_leaflets._FIELD:
            if key != "boxed_warning" and summary[key]:
                assert leaflet["fields"][key] and not latin.search(leaflet["fields"][key]), (summary["name"], key)
        unread += leaflet["fields"].get("uses") == label_terms.SEE_LABEL
        assert bool(leaflet["fields"].get("boxed_warning")) == summary["has_boxed_warning"], summary["name"]
        for group, part in summary["safety"].items():
            assert bool(leaflet["safety"].get(group)) == bool(part["excerpts"])
    assert unread <= 3, "nearly every label's uses are in Arabic"
    mid = medicine_id(client, "Tylenol Extra Strength")
    assert client.get(f"/api/medicines/{mid}/arabic").json()["ingredients"] == ["الباراسيتامول"]


@pytest.mark.parametrize("typed, kind, query", [
    ("بدي دواء للصداع", "use", "الصداع"), ("حرقة معده", "use", "الحموضة والارتجاع"), ("الكسترول", "use", "الكوليسترول"),
    ("headache", "use", "headache"), ("للبنادول", "regional_brand", "acetaminophen"), ("نيكسيوم", "regional_brand", "esomeprazole"),
    ("nexium", "regional_brand", "esomeprazole"), ("اوبتالجين", "not_available", "metamizole (dipyrone)"), ("بلافكس", "regional_brand", "clopidogrel"),
])
def test_arabic_search_understands(client, typed, kind, query):
    found = client.get("/api/medicines/search", params={"q": typed}).json()["interpreted_as"]
    assert (found["kind"], found["query"]) == (kind, query)


def test_other_words_are_not_read_as_medicines(client):
    for typed in ("كيف حالك", "سيارة", "قطة", "برنامج", "ايس كريم"):
        body = client.get("/api/medicines/search", params={"q": typed}).json()
        assert body["results"] == [] and body["interpreted_as"] is None, typed


def test_suggestions_while_typing(client):
    texts = lambda q: [s["text"] for s in client.get("/api/medicines/suggest", params={"q": q}).json()]  # noqa: E731
    assert texts("برو")[0] == "بروفين" and "الصداع" in texts("دواء للص") and texts("غلو")[0] == "جلوكوفاج"
    assert "Panadol" in texts("pan") and texts("ق") == []


def test_assistant_answers_a_need_without_choosing(client):
    body = client.post("/api/chat", json={"message": "بدي اشي للحموضة", "language": "ar"}).json()
    assert body["status"] == "needs_selection" and "ليست توصية" in body["text"]
    body = client.post("/api/chat", json={"message": "نيكسيوم", "language": "ar"}).json()
    assert body["status"] == "answered" and body["mode"] == "palestine" and "esomeprazole" in body["text"]


def results(client, q):
    return client.get("/api/medicines/search", params={"q": q}).json()


@pytest.mark.parametrize("typed, target, company", [
    ("Febramol", "acetaminophen", "Birzeit"), ("فيبرامول", "acetaminophen", "Birzeit"), ("Sedmol", "acetaminophen", "Birzeit"),
    ("Ultrafen LC", "ibuprofen", "Birzeit"), ("ميبرال", "omeprazole", "Birzeit"), ("كلارستين", "loratadine", "Birzeit"),
    ("Trufen", "ibuprofen", "Jerusalem"), ("Dilax", "bisacodyl", "Birzeit"), ("Ogmin", "amoxicillin and clavulanate potassium", "Birzeit"),
])
def test_local_brands_name_their_company(client, typed, target, company):
    found = results(client, typed)["interpreted_as"]
    assert (found["kind"], found["query"]) == ("regional_brand", target)
    assert found["note"].startswith(f"Made by {company}")


def test_brands_sold_in_palestine_find_their_own_ingredient(client):
    from app.services import arabic_terms
    assert len(arabic_terms.LOCAL_BRANDS) >= 150
    for brand in arabic_terms.LOCAL_BRANDS:
        term = brand["catalogue_term"]
        assert brand["active_ingredient"] and term and brand["source"].startswith("https://"), brand
        for name in [brand["brand"], *arabic_terms.terms(brand["other_spellings"]), *arabic_terms.terms(brand["brand_ar"])]:
            body = results(client, name)
            if term == "betahistine":                     # no US label has it
                assert body["results"] == [] and body["interpreted_as"]["query"] == term and body["interpreted_as"]["note"].startswith("For Ménière")
            else:
                generics = {r["generic_name"].lower() for r in body["results"]}
                assert generics and all(term.split(" ")[0] in g for g in generics), (name, generics)


def test_a_brand_is_not_read_as_a_name_that_looks_or_sounds_like_it(client):
    read = lambda q: results(client, q)["interpreted_as"]
    assert read("فلوكسين")["query"] == "ciprofloxacin", "not fluoxetine"
    assert read("أورازول")["query"] == "ketoconazole", "not omeprazole"
    assert read("كونكور")["query"] == "bisoprolol", "not Gencare"
    assert "Birzeit" not in read("asprin")["note"]
    assert {r["generic_name"] for r in results(client, "Cipro")["results"]} <= {"CIPROFLOXACIN", "CIPROFLOXACIN AND DEXAMETHASONE"}, "not levofloxacin"
    for word in ("دكان", "نورمال", "فساد"):
        assert read(word) is None, word


def test_names_with_no_label_are_known(client):
    found = results(client, "بوسكوبان")
    assert found["results"] == [] and found["interpreted_as"]["kind"] == "not_available"
    assert found["interpreted_as"]["note"].startswith("For stomach cramps.")
    chat = client.post("/api/chat", json={"message": "شو هو Viraserc", "language": "ar"}).json()
    assert chat["mode"] == "palestine" and "Viraserc" in chat["text"] and "betahistine" in chat["text"] and "منيير" in chat["text"]
