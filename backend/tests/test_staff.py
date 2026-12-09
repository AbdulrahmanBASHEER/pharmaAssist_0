from conftest import medicine_id


def test_staff_routes_need_a_role(client, user):
    assert client.get("/api/staff/review-queue").status_code == 401
    assert client.get("/api/staff/review-queue", headers=user["headers"]).status_code == 403


def test_review_queue_and_label_detail(client, pharmacist):
    queue = client.get("/api/staff/review-queue", headers=pharmacist, params={"status": "published", "limit": 5})
    assert queue.status_code == 200 and len(queue.json()) == 5
    pending = client.get("/api/staff/review-queue", headers=pharmacist, params={"status": "pending_review"}).json()
    assert len(pending) == 1, "the older version of the one two-version set stays unreviewed"
    detail = client.get(f"/api/staff/labels/{pending[0]['label_id']}", headers=pharmacist).json()
    assert detail["live"] is False and detail["reviews"] == []


def test_withdraw_review_and_republish(client, pharmacist, admin):
    mid = medicine_id(client, "Tylenol Extra Strength")
    label_id = client.get(f"/api/medicines/{mid}").json()["label_id"]

    assert client.post(f"/api/staff/labels/{label_id}/withdraw", headers=pharmacist,
                       json={"notes": "x"}).status_code == 403
    withdrawn = client.post(f"/api/staff/labels/{label_id}/withdraw", headers=admin,
                            json={"notes": "Withdrawn while the warning text is checked"})
    assert withdrawn.status_code == 200
    assert client.get(f"/api/medicines/{mid}").status_code == 404, "withdrawn labels leave the public API"

    assert client.post(f"/api/staff/labels/{label_id}/review", headers=admin,
                       json={"decision": "accepted", "notes": "x"}).status_code == 403
    review = client.post(f"/api/staff/labels/{label_id}/review", headers=pharmacist,
                         json={"decision": "accepted", "notes": "Checked against the source label"})
    assert review.status_code == 201
    review_id = review.json()["review_id"]

    wrong = client.post(f"/api/staff/labels/{label_id}/publish", headers=admin,
                        json={"review_id": review_id - 1000, "notes": "Republish"})
    assert wrong.status_code == 409
    published = client.post(f"/api/staff/labels/{label_id}/publish", headers=admin,
                            json={"review_id": review_id, "notes": "Republished after review"})
    assert published.status_code == 200 and published.json()["changed"] is True
    assert client.get(f"/api/medicines/{mid}").status_code == 200

    events = client.get("/api/staff/publication-events", headers=admin, params={"limit": 2}).json()
    assert [e["action"] for e in events] == ["published", "withdrawn"]


def test_older_version_cannot_replace_live(client, pharmacist, admin):
    pending = client.get("/api/staff/review-queue", headers=pharmacist, params={"status": "pending_review"}).json()
    label_id = pending[0]["label_id"]
    review_id = client.post(f"/api/staff/labels/{label_id}/review", headers=pharmacist,
                            json={"decision": "accepted", "notes": "Older version"}).json()["review_id"]
    blocked = client.post(f"/api/staff/labels/{label_id}/publish", headers=admin,
                          json={"review_id": review_id, "notes": "Try to publish the older version"})
    assert blocked.status_code == 409
    assert "newer" in blocked.json()["detail"]


def test_admin_manages_staff_members(client, admin, user):
    granted = client.put("/api/staff/members", headers=admin,
                         json={"email": "sara@test.example", "role": "pharmacist"})
    assert granted.status_code == 200
    assert client.get("/api/me", headers=user["headers"]).json()["staff_role"] == "pharmacist"
    client.put("/api/staff/members", headers=admin,
               json={"email": "sara@test.example", "role": "pharmacist", "active": False})
    assert client.get("/api/me", headers=user["headers"]).json()["staff_role"] is None
    self_demote = client.put("/api/staff/members", headers=admin,
                             json={"email": "admin@test.example", "role": "pharmacist"})
    assert self_demote.status_code == 409
