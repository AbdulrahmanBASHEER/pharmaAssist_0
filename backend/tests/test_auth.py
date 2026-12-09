from conftest import PASSWORD, auth_header, register


def test_register_login_and_profile(client):
    data = register(client, email="Omar@Test.example", name="Omar", language="ar")
    assert data["token_type"] == "bearer" and data["expires_in"] > 0
    assert data["user"]["email"] == "omar@test.example"
    assert data["user"]["language"] == "ar"
    assert data["user"]["staff_role"] is None

    login = client.post("/api/auth/login", json={"email": "omar@test.example", "password": PASSWORD})
    assert login.status_code == 200
    me = client.get("/api/me", headers=auth_header(login.json()["access_token"])).json()
    assert me["display_name"] == "Omar"


def test_duplicate_email_and_bad_credentials(client):
    register(client, email="dup@test.example")
    again = client.post("/api/auth/register", json={"email": "dup@test.example", "password": PASSWORD,
                                                    "display_name": "Dup"})
    assert again.status_code == 409
    wrong = client.post("/api/auth/login", json={"email": "dup@test.example", "password": "not-the-password"})
    assert wrong.status_code == 401
    unknown = client.post("/api/auth/login", json={"email": "nobody@test.example", "password": PASSWORD})
    assert unknown.status_code == 401


def test_validation(client):
    short = client.post("/api/auth/register", json={"email": "a@test.example", "password": "short",
                                                    "display_name": "A"})
    assert short.status_code == 422
    bad_email = client.post("/api/auth/register", json={"email": "not-an-email", "password": PASSWORD,
                                                        "display_name": "A"})
    assert bad_email.status_code == 422


def test_tokens_are_required_and_checked(client):
    assert client.get("/api/me").status_code == 401
    assert client.get("/api/me", headers=auth_header("garbage")).status_code == 401


def test_update_preferences_and_password(client, user):
    headers = user["headers"]
    updated = client.patch("/api/me", headers=headers, json={"language": "ar", "save_history": False,
                                                              "display_name": "Sara K"}).json()
    assert updated["language"] == "ar" and updated["save_history"] is False and updated["display_name"] == "Sara K"

    wrong = client.post("/api/me/password", headers=headers,
                        json={"current_password": "wrong-password", "new_password": "new-password-123"})
    assert wrong.status_code == 403
    ok = client.post("/api/me/password", headers=headers,
                     json={"current_password": PASSWORD, "new_password": "new-password-123"})
    assert ok.status_code == 200
    assert client.get("/api/me", headers=headers).status_code == 401, "older sessions end"
    assert client.get("/api/me", headers=auth_header(ok.json()["access_token"])).status_code == 200
    relogin = client.post("/api/auth/login", json={"email": "sara@test.example", "password": "new-password-123"})
    assert relogin.status_code == 200


def test_delete_account_needs_password(client, user):
    headers = user["headers"]
    assert client.request("DELETE", "/api/me", headers=headers, json={"password": "wrong-one"}).status_code == 403
    assert client.request("DELETE", "/api/me", headers=headers, json={"password": PASSWORD}).status_code == 204
    assert client.get("/api/me", headers=headers).status_code == 401
