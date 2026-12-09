from datetime import datetime, timedelta, timezone

from conftest import medicine_id


def offer(client, headers, **fields):
    return client.post("/api/staff/offers", headers=headers, json=fields)


def test_staff_record_offers_and_public_sees_the_latest(client, pharmacist, admin):
    mid = medicine_id(client, "Tylenol Extra Strength")
    base = {"medicine_id": mid, "city": "Hebron", "source_url": "https://pharmacy.example/tylenol"}
    old = (datetime.now(timezone.utc) - timedelta(days=3)).isoformat()
    assert offer(client, pharmacist, pharmacy_name="Al-Shifa Pharmacy", price=18.5, currency="ILS",
                 availability="available", observed_at=old, **base).status_code == 201
    newer = offer(client, pharmacist, pharmacy_name="Al-Shifa Pharmacy", price=17, currency="ils",
                  availability="available", **base)
    assert newer.status_code == 201 and newer.json()["currency"] == "ILS" and newer.json()["country_code"] == "PS"
    offer(client, admin, pharmacy_name="Old City Pharmacy", availability="unavailable", **base)
    offer(client, admin, pharmacy_name="Stale Pharmacy", price=10, currency="ILS",
          observed_at=(datetime.now(timezone.utc) - timedelta(days=45)).isoformat(), **base)

    body = client.get(f"/api/medicines/{mid}/offers").json()
    assert body["status"] == "listed"
    names = [o["pharmacy_name"] for o in body["offers"]]
    assert names == ["Al-Shifa Pharmacy", "Old City Pharmacy"], "latest per pharmacy, in stock first, stale hidden"
    assert body["offers"][0]["price"] == 17.0 and body["offers"][0]["city"] == "Hebron"
    assert "call the pharmacy" in body["note"]
    assert client.get("/api/health").json()["current_offers"] == 3


def test_offer_validation(client, pharmacist, user):
    mid = medicine_id(client, "Tylenol Extra Strength")
    base = {"medicine_id": mid, "pharmacy_name": "Test", "source_url": "https://pharmacy.example/x"}
    assert offer(client, user["headers"], **base).status_code == 403
    assert offer(client, pharmacist, price=5, **base).status_code == 422, "price needs a currency"
    assert offer(client, pharmacist, **{**base, "source_url": "http://pharmacy.example"}).status_code == 422
    future = (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()
    assert offer(client, pharmacist, observed_at=future, **base).status_code == 409


def test_who_can_remove_an_offer(client, pharmacist, second_pharmacist, admin):
    mid = medicine_id(client, "Tylenol Extra Strength")
    created = offer(client, pharmacist, medicine_id=mid, pharmacy_name="Mine",
                    source_url="https://pharmacy.example/m").json()["offer_id"]
    assert client.delete(f"/api/staff/offers/{created}", headers=second_pharmacist).status_code == 404
    assert client.delete(f"/api/staff/offers/{created}", headers=pharmacist).status_code == 204
    other = offer(client, pharmacist, medicine_id=mid, pharmacy_name="Theirs",
                  source_url="https://pharmacy.example/t").json()["offer_id"]
    assert [o["offer_id"] for o in client.get("/api/staff/offers", headers=admin, params={"medicine_id": mid}).json()] == [other]
    assert client.delete(f"/api/staff/offers/{other}", headers=admin).status_code == 204
    assert client.get(f"/api/medicines/{mid}/offers").json()["status"] == "none"


def test_cli_import(client, tmp_path):
    from app import cli
    mid = medicine_id(client, "Advil")
    path = tmp_path / "offers.csv"
    path.write_text("medicine_id,pharmacy_name,city,price,currency,source_url\n"
                    f"{mid},Nablus Pharmacy,Nablus,22,ILS,https://pharmacy.example/a\n"
                    f"{mid},Bad Row,Nablus,22,ILS,http://not-https.example\n", encoding="utf-8")
    cli.main(["import-offers", "--file", str(path), "--by", "pharmacist@test.example"])
    offers = client.get(f"/api/medicines/{mid}/offers").json()["offers"]
    assert [o["pharmacy_name"] for o in offers] == ["Nablus Pharmacy"]
