"""Products that are only on the Israeli ministry's price list (data/israel)."""

import csv
from pathlib import Path

from app.services import palestine

DATA = Path(__file__).resolve().parents[2] / "data" / "israel"


def rows(name):
    with (DATA / name).open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_every_ingredient_has_a_source():
    brands = {r["brand"]: r for r in rows("brand_ingredients.csv")}
    assert all(r["ingredients"] for r in brands.values() if r["confirmed_by"])
    assert {r["confirmed_by"] for r in brands.values()} <= {"", "us-label", "ema", "wikipedia", "pubchem", "leaflet", "name", "palestinian-list"}
    products = rows("products.csv")
    assert len(products) > 2400
    assert all(bool(r["ingredient_key"]) == bool(r["linked_by"]) for r in products)
    unsure = {b for b, r in brands.items() if not r["confirmed_by"]}
    for r in products:                                       # a guess never reaches the site
        name = " ".join("".join(c if c.isalnum() else " " for c in r["name"].lower()).split())
        if max((b for b in brands if name == b or name.startswith(b + " ")), key=len, default=None) in unsure:
            assert not r["ingredient_key"], r["name"]


def test_no_prices_were_kept():
    assert list(rows("price_list.csv")[0]) == ["code", "name", "pack", "holder"]


def test_a_name_that_only_the_israeli_list_has(client):
    for query in ("norlip", "نورليب"):
        body = client.get("/api/local/medicines", params={"q": query}).json()
        assert body["products"][0]["name"].startswith("NORLIP") and body["products"][0]["origin"] == "israel", query
        assert body["ingredient"]["name"] == "bezafibrate" and body["ingredient"]["name_ar"] == "بيزافيبرات"
        assert "il-list" in {s["source"] for s in body["sources"]}


def test_an_unconfirmed_ingredient_is_not_shown(client):
    body = client.get("/api/local/medicines", params={"q": "kalsinus"}).json()
    assert body["named"] == 1 and body["ingredient"] is None and body["medicine"] is None


def test_the_palestinian_lists_come_first(db):
    found = palestine.find(db, "voltaren", None, 24)
    origins = [p["origin"] == "israel" for p in palestine.by_key(db, "diclofenac")]
    assert origins == sorted(origins) and any(origins)
    assert found["ingredient"]["name"]
    assert palestine.key_in_text(db, "augmentin")[0] == "amoxicillin+clavulanate"


def ask(client, message):
    return client.post("/api/chat", json={"message": message, "language": "ar"}).json()


def test_the_assistant_says_which_list_a_product_is_on(client):
    listed = ask(client, "هل نورليب متوفر عنا؟")
    assert "NORLIP" in listed["text"] and "الإسرائيلية" in listed["text"]
    both = ask(client, "هل فولتارين متوفر؟")
    assert "في قوائم وزارة الصحة الفلسطينية كما" in both["text"]


def test_the_assistant_gives_the_ingredient_when_it_has_no_leaflet(client):
    reply = ask(client, "احكيلي عن نوكتورنو")
    assert "زوبيكلون" in reply["text"] and "لا توجد عندنا نشرة" in reply["text"]


def test_the_assistant_says_nothing_about_an_unconfirmed_ingredient(client):
    reply = ask(client, "شو هو kalsinus")
    assert "Kalsinus" in reply["text"] and "لم نتأكد من مادته الفعالة" in reply["text"]


def test_the_israeli_list_is_named_as_the_source(client):
    for question in ("هل نورليب متوفر عنا؟", "احكيلي عن نوكتورنو", "شو هو kalsinus"):
        reply = ask(client, question)
        assert reply["list_of"] == "israel" and "الإسرائيلية" in reply["disclaimer"], question
    assert ask(client, "احكيلي عن بروفين")["list_of"] is None


def test_a_trade_name_that_is_an_ordinary_word(client):
    for question, ingredient in (("what is foster", "formoterol"), ("what is diane", "cyproterone"), ("side effects of vector plus", "valsartan")):
        assert ingredient in ask(client, question)["text"], question
    assert "Foster" in ask(client, "معلومات عن فوستر")["follow_up"]
    assert "osartan" not in ask(client, "دواء للسرطان")["text"]
