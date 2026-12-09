from conftest import medicine_id


def pair(client, first, second):
    response = client.get("/api/interactions", params={"first": first, "second": second})
    assert response.status_code == 200, response.text
    return response.json()


def test_label_mentions_drug_class(client):
    advil, warfarin = medicine_id(client, "Advil"), medicine_id(client, "warfarin")
    body = pair(client, advil, warfarin)
    assert body["status"] == "label_mentions"
    reasons = {(m["label_of"], m["reason"]) for m in body["mentions"]}
    assert ("first", "class") in reasons, "the Advil label warns about blood thinners"
    assert any(m["matched"] == "blood thinners (anticoagulants)" for m in body["mentions"])
    assert all(m["source_url"].startswith("https://") for m in body["mentions"])
    assert "not a pharmacist-reviewed" in body["note"]


def test_same_ingredient_is_flagged(client):
    tylenol, generic = medicine_id(client, "Tylenol Extra Strength"), medicine_id(client, "acetaminophen")
    body = pair(client, tylenol, generic)
    assert body["duplicate_ingredients"] == ["acetaminophen"]
    assert any(m["reason"] == "duplicate" and "other drug containing acetaminophen" in m["text"]
               for m in body["mentions"])


def test_unknown_medicine_is_404(client):
    import uuid
    advil = medicine_id(client, "Advil")
    assert client.get("/api/interactions", params={"first": advil, "second": str(uuid.uuid4())}).status_code == 404


def test_reviewed_interaction_needs_pharmacist_then_another_admin(client, pharmacist, admin, second_pharmacist):
    advil, warfarin = medicine_id(client, "Advil"), medicine_id(client, "warfarin")
    body = {"kind": "interaction", "first_medicine_id": advil, "second_medicine_id": warfarin, "severity": "major",
            "statement": "Ibuprofen with warfarin raises the risk of serious bleeding.",
            "evidence_url": "https://dailymed.nlm.nih.gov/dailymed/"}
    assert client.post("/api/staff/curation", headers=admin, json=body).status_code == 403
    no_severity = client.post("/api/staff/curation", headers=pharmacist, json={**body, "severity": None})
    assert no_severity.status_code == 422
    assert client.post("/api/staff/curation", headers=pharmacist,
                       json={**body, "evidence_url": "http://insecure.example"}).status_code == 422

    proposal = client.post("/api/staff/curation", headers=pharmacist, json=body)
    assert proposal.status_code == 201 and proposal.json()["status"] == "pending"
    pid = proposal.json()["proposal_id"]
    assert pair(client, advil, warfarin)["status"] == "label_mentions", "not live before approval"
    assert [p["proposal_id"] for p in client.get("/api/staff/curation", headers=second_pharmacist).json()] == [pid]

    assert client.post(f"/api/staff/curation/{pid}/decision", headers=pharmacist,
                       json={"approve": True}).status_code == 403
    approved = client.post(f"/api/staff/curation/{pid}/decision", headers=admin,
                           json={"approve": True, "notes": "Matches both labels"})
    assert approved.status_code == 200 and approved.json()["status"] == "approved"
    again = client.post(f"/api/staff/curation/{pid}/decision", headers=admin, json={"approve": False})
    assert again.status_code == 409

    live = pair(client, warfarin, advil)
    assert live["status"] == "reviewed"
    assert live["reviewed"][0]["severity"] == "major" and "bleeding" in live["reviewed"][0]["summary"]
    assert client.get("/api/health").json()["reviewed_interactions"] == 1

    assert client.delete(f"/api/staff/curation/interaction/{advil}/{warfarin}", headers=admin).status_code == 204
    assert pair(client, advil, warfarin)["status"] == "label_mentions"


def test_verified_alternative(client, pharmacist, admin):
    first, second = medicine_id(client, "Tylenol Extra Strength"), medicine_id(client, "acetaminophen")
    pid = client.post("/api/staff/curation", headers=pharmacist, json={
        "kind": "alternative", "first_medicine_id": first, "second_medicine_id": second,
        "statement": "Same acetaminophen strength per tablet; check the dose on the pack.",
        "evidence_url": "https://dailymed.nlm.nih.gov/dailymed/"}).json()["proposal_id"]
    client.post(f"/api/staff/curation/{pid}/decision", headers=admin, json={"approve": True})
    alternatives = client.get(f"/api/medicines/{first}/alternatives").json()
    assert [a["medicine_id"] for a in alternatives["verified"]] == [second]
    assert alternatives["verified"][0]["relationship"] == "verified_alternative"


def test_rejected_proposal_stays_private(client, pharmacist, admin):
    advil, warfarin = medicine_id(client, "Advil"), medicine_id(client, "warfarin")
    pid = client.post("/api/staff/curation", headers=pharmacist, json={
        "kind": "interaction", "first_medicine_id": advil, "second_medicine_id": warfarin, "severity": "minor",
        "statement": "Wrong severity", "evidence_url": "https://example.org/x"}).json()["proposal_id"]
    rejected = client.post(f"/api/staff/curation/{pid}/decision", headers=admin,
                           json={"approve": False, "notes": "Severity is wrong"}).json()
    assert rejected["status"] == "rejected" and rejected["decision_notes"] == "Severity is wrong"
    assert pair(client, advil, warfarin)["reviewed"] == []


def test_assistant_compares_two_medicines(client):
    first = client.post("/api/chat", json={"message": "Can I take Advil with warfarin?"}).json()
    assert first["status"] == "needs_selection" and first["pair_medicine_id"] is None
    chosen = first["candidates"][0]["medicine_id"]

    second = client.post("/api/chat", json={"message": "Can I take Advil with warfarin?", "medicine_id": chosen}).json()
    assert second["status"] == "needs_selection" and second["pair_medicine_id"] == chosen
    assert "check it with" in second["text"]

    answer = client.post("/api/chat", json={"message": "Can I take Advil with warfarin?",
                                            "medicine_id": second["candidates"][0]["medicine_id"],
                                            "with_medicine_id": chosen}).json()
    assert answer["status"] == "answered"
    assert answer["interaction"]["status"] == "label_mentions"
    assert answer["medicine"]["medicine_id"] == chosen
    assert answer["sources"] and "[1]" in answer["text"]
    assert "Ask your pharmacist before taking them together" in answer["text"]


def test_assistant_flags_double_acetaminophen(client):
    tylenol, generic = medicine_id(client, "Tylenol Extra Strength"), medicine_id(client, "acetaminophen")
    body = client.post("/api/chat", json={"message": "Can I take these together?", "medicine_id": generic,
                                          "with_medicine_id": tylenol}).json()
    assert body["interaction"]["duplicate_ingredients"] == ["acetaminophen"]
    assert "Both contain acetaminophen" in body["text"]


def test_follow_up_pair_uses_the_previous_medicine(client):
    tylenol = medicine_id(client, "Tylenol Extra Strength")
    body = client.post("/api/chat", json={"message": "Can I take it with warfarin?",
                                          "context_medicine_id": tylenol}).json()
    assert body["status"] in ("needs_selection", "answered")
    if body["status"] == "needs_selection":
        assert body["pair_medicine_id"] == tylenol


def test_single_medicine_question_with_and_is_not_a_pair(client):
    body = client.post("/api/chat", json={"message": "What is Tylenol Extra Strength used for and is it safe?"}).json()
    assert body["status"] == "answered" and body["interaction"] is None
