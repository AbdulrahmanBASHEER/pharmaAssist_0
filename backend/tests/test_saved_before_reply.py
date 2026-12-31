"""What a request saved is in the database when its reply starts: the page asks for the list right after it."""
import psycopg
from conftest import PASSWORD, TEST_URL
from fastapi.testclient import TestClient


def _seen_at_reply(app, query, *call, **options):
    """Sends a request and counts rows with a second connection at the moment the reply starts."""
    seen = []

    async def watched(scope, receive, send):
        async def watching(message):
            if message["type"] == "http.response.start":
                with psycopg.connect(TEST_URL) as other:
                    seen.append(other.execute(query).fetchone()[0])
            await send(message)
        await app(scope, receive, watching if scope["type"] == "http" else send)

    reply = TestClient(watched).request(*call, **options)
    assert reply.is_success, reply.text
    return seen[0], reply


def test_a_reply_never_comes_before_its_save(app, client, db):
    count, reply = _seen_at_reply(app, "SELECT count(*) FROM app.users WHERE email = 'early@test.example'", "POST", "/api/auth/register",
                                  json={"email": "early@test.example", "password": PASSWORD, "display_name": "Early", "language": "en"})
    assert count == 1
    signed_in = {"Authorization": f"Bearer {reply.json()['access_token']}"}
    medicine = client.get("/api/medicines/search", params={"q": "ibuprofen"}).json()["results"][0]["medicine_id"]
    count, _ = _seen_at_reply(app, "SELECT count(*) FROM app.saved_medicines", "POST", "/api/me/saved-medicines", json={"medicine_id": medicine}, headers=signed_in)
    assert count == 1
    count, _ = _seen_at_reply(app, "SELECT count(*) FROM app.messages", "POST", "/api/chat", json={"message": "metformin", "language": "en"}, headers=signed_in)
    assert count == 2
