import uuid

from conftest import auth_header, medicine_id, register


def test_searches_are_saved_for_signed_in_users_only(client, user):
    client.get("/api/medicines/search", params={"q": "tylenol"})
    assert client.get("/api/me/searches", headers=user["headers"]).json() == []

    saved = client.get("/api/medicines/search", params={"q": "tylenol"}, headers=user["headers"]).json()
    assert saved["search_id"]
    history = client.get("/api/me/searches", headers=user["headers"]).json()
    assert [h["query"] for h in history] == ["tylenol"] and history[0]["result_count"] > 0

    assert client.delete(f"/api/me/searches/{history[0]['search_id']}", headers=user["headers"]).status_code == 204
    client.get("/api/medicines/search", params={"q": "advil"}, headers=user["headers"])
    assert client.delete("/api/me/searches", headers=user["headers"]).status_code == 204
    assert client.get("/api/me/searches", headers=user["headers"]).json() == []


def test_conversations_crud(client, user):
    headers = user["headers"]
    created = client.post("/api/me/conversations", headers=headers, json={"title": "Questions for Mum"}).json()
    cid = created["conversation_id"]
    assert created["message_count"] == 0
    renamed = client.patch(f"/api/me/conversations/{cid}", headers=headers, json={"title": "Mum's medicines"})
    assert renamed.json()["title"] == "Mum's medicines"
    client.post("/api/chat", headers=headers, json={"message": "What is Tylenol Extra Strength used for?",
                                                    "conversation_id": cid})
    listed = client.get("/api/me/conversations", headers=headers).json()
    assert listed[0]["conversation_id"] == cid and listed[0]["message_count"] == 2
    assert listed[0]["last_medicine_id"]
    assert client.get("/api/me/conversations", headers=headers, params={"q": "tylenol"}).json()
    assert client.delete(f"/api/me/conversations/{cid}", headers=headers).status_code == 204
    assert client.get(f"/api/me/conversations/{cid}", headers=headers).status_code == 404


def test_saved_medicines_and_label_change_notice(client, user, db):
    headers = user["headers"]
    mid = medicine_id(client, "Tylenol Extra Strength")
    saved = client.post("/api/me/saved-medicines", headers=headers, json={"medicine_id": mid}).json()
    assert saved["status"] == "current" and saved["current"]["name"] == "Tylenol Extra Strength"
    assert client.get("/api/me/notifications", headers=headers).json() == []

    # Simulate a newer live version since the user saved it.
    other_label = db.execute("SELECT label_id FROM pharma.label_versions WHERE set_id <> %s LIMIT 1",
                             (mid,)).fetchone()["label_id"]
    db.execute("UPDATE app.saved_medicines SET label_id = %s WHERE medicine_id = %s", (other_label, mid))
    notices = client.get("/api/me/notifications", headers=headers).json()
    assert notices[0]["kind"] == "label_updated" and notices[0]["medicine_id"] == mid
    assert client.get("/api/me/saved-medicines", headers=headers).json()[0]["status"] == "label_updated"

    acknowledged = client.post(f"/api/me/saved-medicines/{mid}/acknowledge", headers=headers).json()
    assert acknowledged["status"] == "current"
    assert client.get("/api/me/notifications", headers=headers).json() == []

    assert client.delete(f"/api/me/saved-medicines/{mid}", headers=headers).status_code == 204
    assert client.delete(f"/api/me/saved-medicines/{mid}", headers=headers).status_code == 404
    missing = client.post("/api/me/saved-medicines", headers=headers, json={"medicine_id": str(uuid.uuid4())})
    assert missing.status_code == 404


def test_feedback_and_staff_reply_notice(client, user, pharmacist):
    headers = user["headers"]
    search = client.get("/api/medicines/search", params={"q": "tylenol"}, headers=headers).json()
    created = client.post("/api/me/feedback", headers=headers, json={
        "category": "search_result", "message": "The first result was not the one on my pack.",
        "search_id": search["search_id"]}).json()
    assert created["status"] == "open"

    other = auth_header(register(client, email="other@test.example")["access_token"])
    stolen = client.post("/api/me/feedback", headers=other, json={
        "category": "other", "message": "x", "search_id": search["search_id"]})
    assert stolen.status_code == 404, "feedback links only to the user's own search"

    reply = client.patch(f"/api/staff/feedback/{created['feedback_id']}", headers=pharmacist,
                         json={"status": "resolved", "staff_response": "Thanks, we fixed the ranking."})
    assert reply.status_code == 200
    notices = client.get("/api/me/notifications", headers=headers).json()
    assert notices[0]["kind"] == "feedback_reply"
    assert client.get("/api/me/feedback", headers=headers).json()[0]["status"] == "resolved"
    assert client.get("/api/me/notifications", headers=headers).json() == [], "seen after listing feedback"
