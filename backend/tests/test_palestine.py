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
                        ("leaflets", "leaflets"), ("leaflet_facts", "leaflet_facts"), ("names_ar", "ingredient_names"), ("notices", "notices"), ("controlled", "controlled"),
                        ("us_labels", "us_labels"), ("us_facts", "us_label_facts")):
        with (palestine.DATA / f"{file}.csv").open(encoding="utf-8", newline="") as handle:
            expected = len(list(csv.DictReader(handle)))
        if table in ("products", "ingredient_names"):        # and what only the Israeli list has
            with (palestine.ISRAEL / f"{file}.csv").open(encoding="utf-8", newline="") as handle:
                expected += sum(not r.get("also_here") for r in csv.DictReader(handle))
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
    dipyrone = local(client, "Optalgin")["medicine"]
    assert dipyrone["basis"] == "register" and names(dipyrone["uses"]) >= {"Fever", "Pain"} and dipyrone["side_effects"] == []
    cialis = local(client, "سياليس")["medicine"]
    assert cialis["basis"] == "us_label" and names(cialis["uses"]) == {"Erection problems", "Enlarged prostate"}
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


def test_the_ministrys_recalls_are_shown_with_their_batches(client):
    """Read by eye on the ministry's page 1167."""
    found = local(client, "Paramol Extra")
    first = found["notices"][0]
    assert first["kind"] == "recall" and first["about"] == "name" and first["batches"] == ["43083"] and first["published"] == "2024-10-09"
    assert first["url"] == "https://pharmacy.moh.ps/index/ArticleView/ArticleId/1167/Language/ar" and "moh-notices" in {s["source"] for s in found["sources"]}
    assert all(n["about"] == "ingredient" for n in local(client, "Acamol")["notices"] if n["subject"].startswith("Paramol")), "another brand's recall is not this one's"
    ranitidine = local(client, "Zantac")
    assert ranitidine["medicine"]["name"] == "ranitidine" and ranitidine["notices"][0]["every_batch"] and ranitidine["notices"][0]["now"]
    old = next(n for n in local(client, "Concor")["notices"] if n["batches"] == ["242928"])
    assert old["about"] == "name" and not old["now"], "a box from 2018 has expired"


def test_a_product_the_ministry_warned_about_is_found_though_it_is_no_medicine(client):
    for word in ("PhenQ", "phenq", "smart slim"):
        found = local(client, word)
        assert found["medicine"] is None and found["products"] == [] and found["notices"][0]["kind"] == "unsafe", word
    assert local(client, "سيارة")["notices"] == []


def test_controlled_medicines_are_marked(client):
    assert local(client, "Lyrica")["controlled"]["level"] == "controlled" and local(client, "morphine")["controlled"]["level"] == "narcotic"
    assert local(client, "Ritalin")["controlled"]["ingredient"] == "methylphenidate", "a brand that is on neither list"
    assert local(client, "codeine and paracetamol")["controlled"] is not None or local(client, "Rekod")["controlled"] is not None
    assert local(client, "Panadol")["controlled"] is None


def test_the_us_label_fills_what_no_source_here_covers(client):
    sertraline = local(client, "sertraline")
    medicine = sertraline["medicine"]
    assert medicine["basis"] == "us_label" and medicine["us_label_url"].startswith("https://dailymed.nlm.nih.gov/") and medicine["side_effects"]
    assert "us-labels" in {s["source"] for s in sertraline["sources"]} and "pnf-2013" not in {s["source"] for s in sertraline["sources"]}
    assert local(client, "ibuprofen")["medicine"]["basis"] == "formulary", "a Palestinian source comes first"
    symbicort = local(client, "Symbicort")
    assert symbicort["products"][0]["ingredient_key"] == "budesonide+formoterol" and [c["name"] for c in symbicort["components"]] == ["budesonide", "formoterol"]


def test_one_row_for_a_product_on_both_lists(db):
    rows = [r for r in palestine.products(db) if r["name"].upper().startswith("CLEXANE")]
    assert len(rows) == 5 and all(r["registered"] and r["listed"] and r["ingredient_key"] == "enoxaparin" and r["company"] for r in rows)
    assert sum(not r["ingredient_key"] for r in palestine.products(db) if r["origin"] != "israel") < 10


def test_the_assistant_answers_about_recalls(client):
    paramol = ask(client, "هل تم سحب بارامول من السوق؟")
    assert paramol["mode"] == "palestine" and "43083" in paramol["text"] and "ArticleId/1167" in paramol["text"]
    assert "لم نجد سحبًا" in ask(client, "في سحب على كونترولوك؟")["text"]
    assert "PhenQ" in ask(client, "احكيلي عن PhenQ")["text"] and "not registered" in ask(client, "Tell me about PhenQ", "en")["text"]
    assert "الوصفة الطبية الموحدة" in ask(client, "شو هو زودورم")["text"] or local(client, "Zodorm")["medicine"] is not None
    assert ask(client, "كيف حالك")["mode"] != "palestine"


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


def test_the_form_is_the_one_in_the_name(client):
    for name, form in (("FLUTISONE NASAL SPRAY", "Nasal spray or drops"), ("CLARISTINE SYRUP", "Syrup, suspension or oral drops"), ("TEMPYRINE", "Ear drops")):
        product = client.get("/api/local/medicines", params={"q": name}).json()["products"][0]
        assert product["form"] == form, product
