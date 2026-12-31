"""Photos of boxes that were not known: kept only with consent, learned only after a review."""
import base64
from uuid import uuid4

import pytest

# The smallest JPEG shape this needs: markers, a phone's EXIF block with a place in it, picture data
PLACE = b"Exif\x00\x00GPS 31.9 35.2"


def jpeg(seed: bytes = b"a", size: int = 4000) -> bytes:
    def part(kind, body):
        return b"\xff" + bytes([kind]) + (len(body) + 2).to_bytes(2, "big") + body
    return b"\xff\xd8" + part(0xE0, b"JFIF\x00") + part(0xE1, PLACE) + part(0xFE, b"a comment") + part(0xDB, b"\x00" * 60) + b"\xff\xda\x00\x02" + seed * size + b"\xff\xd9"


def give(client, seed=b"a", name="Zamorex", headers=None, **more):
    return client.post("/api/medicines/box-photos", headers=headers or {}, json={"photo": base64.b64encode(jpeg(seed)).decode(), "name": name, "agreed": True, **more})


@pytest.fixture(autouse=True)
def _forget(client):
    from app.routers import medicines
    from app.services import box_photos
    medicines.given_limiter.reset()
    box_photos.forget_cache()
    yield
    box_photos.forget_cache()


def test_nothing_is_kept_without_consent(client, db):
    assert give(client, agreed=False).status_code == 422
    assert client.post("/api/medicines/box-photos", json={"photo": base64.b64encode(jpeg()).decode(), "name": "Zamorex"}).status_code == 422
    assert db.execute("SELECT count(*) AS n FROM app.box_photos").fetchone()["n"] == 0


def test_the_place_and_time_are_taken_out(client, db):
    assert give(client).status_code == 201
    kept = bytes(db.execute("SELECT image FROM app.box_photos").fetchone()["image"])
    assert PLACE in jpeg() and PLACE not in kept and b"a comment" not in kept and kept.endswith(b"\xff\xd9") and b"a" * 4000 in kept
    assert give(client).json()["detail"] == "This photo is here already"


@pytest.mark.parametrize("photo", ["not base64!", base64.b64encode(b"<html>" * 400).decode(), base64.b64encode(jpeg()[:-2]).decode()])
def test_only_a_photo_is_taken(client, photo):
    assert client.post("/api/medicines/box-photos", json={"photo": photo, "name": "Zamorex", "agreed": True}).status_code == 422


def test_learned_only_after_a_review(client, pharmacist, user):
    find = lambda: client.get("/api/local/medicines", params={"q": "zamorex"}).json()                 # noqa: E731
    assert give(client, ingredient="amoxicillin", read_text="ZAMOREX").status_code == 201
    assert find()["named"] == 0
    assert client.get("/api/staff/box-photos").status_code == 401
    assert client.get("/api/staff/box-photos", headers=user["headers"]).status_code == 403
    photo = client.get("/api/staff/box-photos", headers=pharmacist).json()[0]
    assert photo["said_name"] == "Zamorex" and photo["read_text"] == "ZAMOREX"
    image = client.get(f"/api/staff/box-photos/{photo['photo_id']}/image", headers=pharmacist)
    assert image.headers["content-type"] == "image/jpeg" and image.content.startswith(b"\xff\xd8")

    done = client.post(f"/api/staff/box-photos/{photo['photo_id']}/approve", headers=pharmacist, json={"name": "Zamorex", "ingredient": "Amoxicillin", "company": "Test Pharma"})
    assert done.status_code == 200 and done.json()["ingredient_key"] == "amoxicillin"
    learned = find()
    assert learned["named"] == 1 and learned["products"][0]["origin"] == "learned" and learned["ingredient"]["name"] == "amoxicillin"
    from app.db import main_pool
    from app.services import box_text
    with main_pool().connection() as conn:                                                             # and the box reader knows it
        read = box_text.read(conn, [box_text.Line("ZAMOREX", 60, 0.99), box_text.Line("Amoxicillin 500 mg", 20, 0.98)])
    assert read[0].name == "Zamorex" and read[0].agrees
    told = client.post("/api/chat", json={"message": "هل زاموركس متوفر؟", "language": "ar"}).json()["text"]
    assert "صورة علبة" in told and "في قوائم وزارة الصحة الفلسطينية كما" not in told


def test_a_name_on_the_lists_keeps_its_ingredient(client, pharmacist, db):
    give(client, name="Voltaren")
    photo = client.get("/api/staff/box-photos", headers=pharmacist).json()[0]["photo_id"]
    assert client.post(f"/api/staff/box-photos/{photo}/approve", headers=pharmacist, json={"name": "Voltaren"}).status_code == 200
    assert db.execute("SELECT count(*) AS n FROM app.learned_names").fetchone()["n"] == 0


def test_a_refused_photo_is_deleted(client, pharmacist, db):
    give(client)
    photo = client.get("/api/staff/box-photos", headers=pharmacist).json()[0]["photo_id"]
    assert client.delete(f"/api/staff/box-photos/{photo}", headers=pharmacist).status_code == 204
    assert db.execute("SELECT count(*) AS n FROM app.box_photos").fetchone()["n"] == 0
    assert client.delete(f"/api/staff/box-photos/{uuid4()}", headers=pharmacist).status_code == 404


def test_photos_go_with_the_account(client, user, db):
    from conftest import PASSWORD
    give(client, headers=user["headers"])
    assert db.execute("SELECT user_id IS NOT NULL AS own FROM app.box_photos").fetchone()["own"]
    assert client.request("DELETE", "/api/me", headers=user["headers"], json={"password": PASSWORD}).status_code == 204
    assert db.execute("SELECT count(*) AS n FROM app.box_photos").fetchone()["n"] == 0


def test_a_learned_box_is_known_again(client, db):
    from app.db import main_pool
    from app.services import box_photos

    def one(*at, size=150):
        v = [0.0] * size
        for i, x in at:
            v[i] = x
        return v
    for name, sign in (("Zamorex", one((0, 1.0))), ("Brufolin", one((1, 1.0)))):
        db.execute("""INSERT INTO app.box_photos (image, image_sha256, said_name, signature, status, name, reviewed_by, reviewed_at)
                      VALUES (%s, sha256(%s), %s, %s, 'approved', %s, 'x', now())""", (jpeg(name.encode()), name.encode(), name, sign, name))
    box_photos.forget_cache()
    with main_pool().connection() as conn:
        assert box_photos.alike(conn, one((0, 0.99), (2, 0.14))) == "Zamorex"
        assert box_photos.alike(conn, one((0, 0.72), (1, 0.69))) is None                               # like two of them
        assert box_photos.alike(conn, one((5, 1.0))) is None
        assert box_photos.alike(conn, None) is None


def test_photos_in_folders_for_training(client, pharmacist, tmp_path, capsys):
    from app import cli
    give(client, name="Zamorex")
    photo = client.get("/api/staff/box-photos", headers=pharmacist).json()[0]["photo_id"]
    client.post(f"/api/staff/box-photos/{photo}/approve", headers=pharmacist, json={"name": "Zamorex 1/2", "ingredient": "amoxicillin"})
    cli.main(["export-photos", "--to", str(tmp_path)])
    assert [p.parent.name for p in tmp_path.rglob("*.jpg")] == ["Zamorex 1 2"]
