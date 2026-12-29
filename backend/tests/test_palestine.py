"""The database about medicines in Palestine, and adding bundled labels to a database that already exists."""

import csv

import psycopg

from app.services import arabic_leaflets, bundled, palestine
from app.services.medicine_keys import key_of

from conftest import TEST_URL


def local(client, q):
    return client.get("/api/local/medicines", params={"q": q}).json()


def ask(client, message, language="ar"):
    return client.post("/api/chat", json={"message": message, "language": language}).json()


def names(facts):
    return {f["name"] for f in facts}


def test_the_files_load_whole(db):
    for file, table in (("products", "products"), ("ingredients", "ingredients"), ("formulary_facts", "formulary_facts"), ("terms", "terms"),
                        ("essential_medicines", "essential_medicines"), ("study_findings", "study_findings"), ("sources", "sources"), ("brands", "brands"),
                        ("leaflets", "leaflets"), ("leaflet_facts", "leaflet_facts"), ("names_ar", "ingredient_names")):
        with (palestine.DATA / f"{file}.csv").open(encoding="utf-8", newline="") as handle:
            expected = len(list(csv.DictReader(handle)))
        assert db.execute(f"SELECT count(*) AS n FROM palestine.{table}").fetchone()["n"] == expected > 0, table
    assert db.execute("SELECT count(*) AS n FROM palestine.medicine_information").fetchone()["n"] > 8000
    empty = db.execute("SELECT count(*) AS n FROM palestine.terms WHERE name_en = '' OR name_ar !~ '[ء-ي]'").fetchone()["n"]
    assert empty == 0, "every term has an Arabic name"


def test_no_prices_and_no_doses(client, db):
    columns = {r["column_name"] for r in db.execute("SELECT column_name FROM information_schema.columns WHERE table_schema = 'palestine'").fetchall()}
    assert not any("price" in c or "dose" in c or "currency" in c for c in columns)
    assert "price" not in client.get("/api/local/medicines", params={"q": "Concor"}).text


def test_formulary_facts_match_the_book(client):
    """Read by eye in the 2013 formulary."""
    warfarin = local(client, "وارفارين")["medicine"]
    assert warfarin["name_ar"] == "وارفارين" and [p["page"] for p in warfarin["pages"]] == [342]
    assert names(warfarin["avoid"]) >= {"Pregnancy", "Stomach ulcer", "High blood pressure"}
    assert names(warfarin["interactions"]) >= {"Alcohol", "Allopurinol", "Metronidazole"}
    metformin = local(client, "metformin")["medicine"]
    assert names(metformin["uses"]) == {"Type 2 diabetes"} and names(metformin["avoid"]) >= {"Kidney disease", "Diabetic coma or ketoacidosis"}
    assert "Diabetes" not in names(metformin["avoid"])
    paracetamol = local(client, "باراسيتامول")["medicine"]
    assert names(paracetamol["uses"]) == {"Pain", "Fever"} and paracetamol["pregnancy_category"] == "B"
    assert all(f["pages"] and f["name_ar"] for f in paracetamol["side_effects"])


def test_a_medicine_outside_the_formulary_comes_from_its_leaflet(client):
    """Read by eye in Beit Jala's leaflet for Etoflam."""
    for word in ("Arcoxia", "أركوكسيا", "Etoflam", "etoricoxib", "إيتوريكوكسيب"):
        found = local(client, word)
        medicine = found["medicine"]
        assert medicine["basis"] == "leaflet" and medicine["name_ar"] == "إيتوريكوكسيب", word
        assert names(medicine["uses"]) == {"Pain", "Joint inflammation", "Gout and high uric acid"}
        assert names(medicine["avoid"]) >= {"Pregnancy", "Breastfeeding", "Stomach ulcer", "Heart disease", "High blood pressure"}
        assert found["leaflets"][0]["name"] == "Etoflam tablets" and found["leaflets"][0]["url"].startswith("https://beitjalapharma.com/")
        assert "beit-jala-leaflets" in {s["source"] for s in found["sources"]} and "pnf-2013" not in {s["source"] for s in found["sources"]}
    calcitra = local(client, "كالسيترا")
    assert calcitra["products"] == [] and calcitra["leaflets"][0]["name"] == "Calcitra caplets", "a leaflet of a medicine on neither list"


def test_the_named_brand_has_its_leaflet_first(client):
    isofen = local(client, "Isofen")
    assert isofen["medicine"]["basis"] == "formulary" and all(r["name"].startswith("Isofen") for r in isofen["leaflets"][:3])


def test_uses_from_the_register_when_nothing_else_has_them(client):
    cialis = local(client, "سياليس")["medicine"]
    assert cialis["basis"] == "register" and names(cialis["uses"]) == {"Erection problems", "Enlarged prostate"} and cialis["side_effects"] == []
    assert "High blood pressure" not in names(local(client, "Xarelto")["medicine"]["uses"]), "a risk factor is not a use"


def test_products_by_name_sound_and_ingredient(client):
    concor = local(client, "Concor")
    assert concor["matched"] == "name" and concor["named"] >= 3 and concor["essential"] and concor["medicine"]["name"] == "bisoprolol"
    assert all(p["name"].upper().startswith("CONCOR") for p in concor["products"][:concor["named"]])
    assert local(client, "كونكور")["products"][0]["name"].startswith("CONCOR")
    trufen = local(client, "تروفين")
    assert trufen["matched"] == "sound" and all(p["name"].upper().startswith("TRUFEN") for p in trufen["products"][:trufen["named"]])
    assert local(client, "Acidal")["products"][0]["ingredient_key"] == "omeprazole+sodium bicarbonate"
    for word in ("سيارة", "دكان", "zz", "؟", "كيف حالك"):
        found = local(client, word)
        assert found["products"] == [] and found["medicine"] is None, word


def test_one_key_for_one_medicine():
    assert key_of("Amoxycillin 500mg + Clavulanic acid 125mg") == key_of("amoxicillin and clavulanic acid") == "amoxicillin+clavulanate"
    assert key_of("Paracetamol 500 mg") == "acetaminophen" and key_of("Esomeprazole 20mg") == "esomeprazole"
    assert key_of("Sulfamethoxazole 200 mg/5mlTrimethoprim 40 mg/5ml") == "sulfamethoxazole+trimethoprim"
    assert len({key_of(n) for n in ("norepinephrine", "epinephrine", "desloratadine", "loratadine", "prednisone", "prednisolone")}) == 6
    assert key_of("Paracetamol500mg") == "acetaminophen" and key_of("Aciclovir200mg") == "acyclovir"


def test_a_combination_is_not_listed_as_its_ingredient(db):
    ibuprofen = palestine.by_key(db, "ibuprofen")
    assert ibuprofen and not any("PSEUDO" in (p["scientific_name"] or "").upper() or "PARACETAMOL" in (p["scientific_name"] or "").upper() for p in ibuprofen)
    assert not any("COLD" in p["name"].upper() for p in ibuprofen)


def test_a_label_shows_its_ingredient_in_palestine(client):
    medicine = client.get("/api/medicines/search", params={"q": "bisoprolol"}).json()["results"][0]
    found = client.get(f"/api/medicines/{medicine['medicine_id']}/local").json()
    assert found["matched"] == "ingredient" and found["products"][0]["origin"] == "local" and found["medicine"]["id"] == "bisoprolol"
    assert {p["ingredient_key"] for p in found["products"]} == {"bisoprolol"}
    assert any(s["url"].startswith("https://pharmacy.moh.ps") for s in found["sources"])


def test_study_findings_name_their_source(client):
    found = local(client, "metformin")
    assert found["findings"] and {f["source"] for f in found["findings"]} <= {s["source"] for s in found["sources"]}


def test_the_assistant_explains_a_medicine_without_a_label(client):
    reply = ask(client, "شو الآثار الجانبية لتيكوبلانين")
    assert reply["mode"] == "palestine" and "الطفح الجلدي" in reply["text"] and "176" in reply["text"] and reply["disclaimer"].startswith("من مصادر فلسطينية")
    assert "يُستعمل" not in reply["text"], "only what was asked"
    pregnant = ask(client, "Is saquinavir safe in pregnancy?", "en")
    assert pregnant["mode"] == "palestine" and "category" in pregnant["text"] and "Ask your doctor" in pregnant["text"]
    assert "We do not show doses" in ask(client, "What is the dose of teicoplanin?", "en")["text"]
    assert ask(client, "كيف حالك")["mode"] != "palestine"
    arcoxia = ask(client, "شو أركوكسيا")
    assert "Etoflam" in arcoxia["text"] and "beitjalapharma.com" in arcoxia["text"] and "الدليل الوطني" not in arcoxia["text"]
    domperidone = ask(client, "شو الآثار الجانبية لدومبيريدون")
    assert domperidone["mode"] == "palestine" and "سجل الأدوية" in domperidone["text"] and "لا توجد لدينا نشرة" in domperidone["text"]


def test_the_assistant_says_who_makes_a_medicine(client):
    assert "بيرزيت" in ask(client, "مين بصنع أوجمين")["text"]
    concor = ask(client, "Is Concor available in Palestine?", "en")
    assert concor["mode"] == "palestine" and "CONCOR" in concor["text"] and "Merck" in concor["text"]
    assert "لم نجد" in ask(client, "هل رانيتيدين متوفر في فلسطين")["text"]
    assert ask(client, "هل دواء غير معروف قطعا متوفر")["mode"] != "palestine"


def test_an_older_database_gets_the_tables_at_start(client, db):
    assert palestine.update(TEST_URL) == 0, "already loaded"
    db.execute("DROP SCHEMA palestine CASCADE")
    palestine.clear_cache()
    assert local(client, "Concor")["products"] == [], "the app works without the tables"
    assert ask(client, "ibuprofen side effects", "en")["status"] in ("answered", "needs_selection")
    assert palestine.update(TEST_URL) > 15000
    assert local(client, "Concor")["medicine"]["name"] == "bisoprolol"
    db.execute("UPDATE palestine.loads SET files_sha256 = 'older files'")
    with psycopg.connect(TEST_URL) as conn:
        before = conn.execute("SELECT count(*) FROM palestine.products").fetchone()[0]
    assert palestine.update(TEST_URL) > 15000 and db.execute("SELECT count(*) AS n FROM palestine.products").fetchone()["n"] == before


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
