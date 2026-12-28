"""The Palestinian price list, and adding bundled labels to a database that already exists."""

from app.services import arabic_leaflets, bundled, local_market

from conftest import TEST_URL


def products(client, q):
    return client.get("/api/local/products", params={"q": q}).json()


def test_the_lists_load_whole():
    rows = local_market.products()
    assert len(rows) == 2745 and all(r["price"] > 0 and r["name"] and r["company"] for r in rows)
    assert {r["origin"] for r in rows} == {"local", "imported"}


def test_products_by_name_sound_and_ingredient(client):
    concor = products(client, "Concor")
    assert concor["matched"] == "name" and concor["named"] == 3 and concor["essential"]
    assert {p["price"] for p in concor["products"][:3]} == {15, 17, 20}
    assert products(client, "كونكور")["products"][0]["name"].startswith("CONCOR")
    trufen = products(client, "تروفين")
    assert trufen["matched"] == "sound" and all(p["name"].upper().startswith("TRUFEN") for p in trufen["products"][:trufen["named"]])
    assert products(client, "Acidal")["products"][0]["scientific_name"].startswith("Omeprazole")
    for word in ("سيارة", "دكان", "zz", "؟"):
        assert products(client, word)["products"] == [], word


def test_a_combination_is_not_listed_as_its_ingredient():
    ibuprofen = local_market.by_ingredients(frozenset({"ibuprofen"}))
    assert ibuprofen and not any("PSEUDO" in p["scientific_name"].upper() or "PARACETAMOL" in p["scientific_name"].upper() for p in ibuprofen)
    assert local_market.ingredients("Omeprazole 40 mg & Sodium Bicarbonate 1100 mg") == (frozenset({"omeprazole"}), False)
    assert local_market.ingredients("Esomeprazole 20mg") == (frozenset({"esomeprazole"}), True)


def test_a_label_lists_products_of_its_ingredient(client):
    medicine = client.get("/api/medicines/search", params={"q": "bisoprolol"}).json()["results"][0]
    local = client.get(f"/api/medicines/{medicine['medicine_id']}/local").json()
    assert local["matched"] == "ingredient" and local["products"][0]["origin"] == "local"
    assert all("bisoprolol" in p["scientific_name"].lower() for p in local["products"])
    assert local["source"]["url"].startswith("https://pharmacy.moh.ps")


def test_the_assistant_answers_a_price_question(client):
    def ask(message, language="ar"):
        return client.post("/api/chat", json={"message": message, "language": language}).json()
    reply = ask("قديش سعر تروفين")
    assert reply["mode"] == "price_list" and "TRUFEN" in reply["text"] and "شيكل" in reply["text"]
    assert ask("How much is Concor?", "en")["mode"] == "price_list"
    assert ask("ما هو سعر دواء غير معروف قطعا")["mode"] != "price_list"
    assert ask("كم مرة آخذ بروفين")["mode"] != "price_list"


def test_ingredient_names_are_whole_words():
    summary = {"ingredients": ["ESOMEPRAZOLE MAGNESIUM"], "generic_name": "", "dosage_forms": "", "routes": []}
    assert arabic_leaflets.ingredients(summary) == ["esomeprazole"]


def test_new_snapshots_reach_an_existing_demo_database(client, db):
    folder = "04 - Medicines Used in Palestine"
    labels = [r["label_id"] for r in db.execute(
        """SELECT b.label_id FROM pharma.batch_labels b JOIN pharma.import_batches i USING (batch_id)
           WHERE i.dataset_key = %s""", (folder,)).fetchall()]
    assert len(labels) == 142
    before = db.execute("SELECT count(*) AS n FROM pharma_api.medicines").fetchone()["n"]
    assert before >= 590 and bundled.update(TEST_URL) == 0, "nothing to add"
    with db.transaction():                                # put the database back to before the snapshot
        for table in ("publication_events", "label_publications", "label_reviews", "batch_labels"):
            db.execute(f"DELETE FROM pharma.{table} WHERE label_id = ANY(%s)", (labels,))
        db.execute("DELETE FROM pharma.import_batches WHERE dataset_key = %s", (folder,))
    assert db.execute("SELECT count(*) AS n FROM pharma_api.medicines").fetchone()["n"] == before - len(labels)
    assert bundled.update(TEST_URL) == len(labels)
    assert db.execute("SELECT count(*) AS n FROM pharma_api.medicines").fetchone()["n"] == before
    assert bundled.update(TEST_URL) == 0
