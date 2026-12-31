import uuid

from conftest import medicine_id


def test_health_reports_published_catalogue(client):
    body = client.get("/api/health").json()
    assert body["status"] == "ok"
    assert body["published_medicines"] == 1313
    assert body["assistant_mode"] == "label_excerpt"
    assert body["translation_mode"] == "none" and body["mail_mode"] == "log"


def test_exact_search_ranks_first(client):
    body = client.get("/api/medicines/search", params={"q": "Tylenol Extra Strength"}).json()
    assert body["count"] >= 1
    top = body["results"][0]
    assert top["match_kind"] == "exact_name" and top["level"] == 1
    assert top["generic_name"] == "ACETAMINOPHEN"
    assert body["approximate_only"] is False and body["did_you_mean"] is None


def test_misspelling_returns_suggestions(client):
    body = client.get("/api/medicines/search", params={"q": "ibuprofn"}).json()
    assert body["count"] > 0
    assert body["approximate_only"] is True
    assert body["did_you_mean"] == "Ibuprofen"
    assert all(r["match_kind"] == "similar_name" for r in body["results"])


def test_ingredient_search(client):
    body = client.get("/api/medicines/search", params={"q": "cetirizine hydrochloride", "limit": 50}).json()
    assert body["count"] > 1
    assert {r["match_kind"] for r in body["results"]} <= {"exact_name", "normalized_name", "ingredient",
                                                          "brand_variant", "similar_name"}


def test_search_validation_and_empty_results(client):
    assert client.get("/api/medicines/search", params={"q": ""}).status_code == 422
    assert client.get("/api/medicines/search", params={"q": "x" * 121}).status_code == 422
    assert client.get("/api/medicines/search", params={"q": "zzzzqqqq"}).json()["count"] == 0


def test_medicine_detail_has_summary_and_safety(client):
    mid = medicine_id(client, "Ibuprofen Dye Free")
    body = client.get(f"/api/medicines/{mid}").json()
    assert body["medicine_id"] == mid
    summary = body["summary"]
    assert summary["name"] == "Ibuprofen Dye Free"
    assert summary["uses"] and not summary["uses"].startswith("Uses ")
    pregnancy = summary["safety"]["pregnancy"]
    assert pregnancy["level"] == "critical"
    assert any("20 weeks" in e["text"] for e in pregnancy["excerpts"])
    assert set(summary["safety"]) == {"pregnancy", "children", "older_adults", "chronic"}


def test_unknown_or_unpublished_medicine_is_404(client):
    assert client.get(f"/api/medicines/{uuid.uuid4()}").status_code == 404
    assert client.get("/api/medicines/not-a-uuid").status_code == 422


def test_alternatives_are_marked_unverified(client):
    mid = medicine_id(client, "Ibuprofen Dye Free")
    body = client.get(f"/api/medicines/{mid}/alternatives").json()
    assert body["verified"] == []
    assert body["same_ingredient"], "other ibuprofen products are approved"
    assert all(a["relationship"] == "same_ingredient_unverified" for a in body["same_ingredient"])
    assert all(a["medicine_id"] != mid for a in body["same_ingredient"])
    assert "pharmacist" in body["note"]


def test_offers_and_interactions_without_data(client):
    first = medicine_id(client, "Ibuprofen Dye Free")
    second = medicine_id(client, "Metformin")
    offers = client.get(f"/api/medicines/{first}/offers").json()
    assert offers["status"] == "none" and offers["offers"] == [] and offers["max_age_days"] == 30
    pair = client.get("/api/interactions", params={"first": first, "second": second}).json()
    assert pair["first"]["medicine_id"] == first and pair["reviewed"] == []
    if pair["status"] == "none_found":
        assert "does not mean" in pair["note"]
    assert client.get("/api/interactions", params={"first": first, "second": first}).status_code == 422


def test_frontend_is_served(client):
    assert client.get("/").status_code == 200
    assert client.get("/prototype/").status_code == 200
    assert client.get("/docs").status_code == 200
