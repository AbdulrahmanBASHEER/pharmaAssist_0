"""Tests run against a real PostgreSQL database named by PHARMA_TEST_DATABASE_URL.

The fixture DROPS and rebuilds the `app`, `pharma` and `pharma_api` schemas in that database,
imports the bundled openFDA snapshots and publishes them for testing. Never point it at a
database you care about."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

TEST_URL = os.environ.get("PHARMA_TEST_DATABASE_URL")
if not TEST_URL:
    pytest.skip("Set PHARMA_TEST_DATABASE_URL to an empty test database to run these tests",
                allow_module_level=True)

os.environ["DATABASE_URL"] = TEST_URL
os.environ.pop("STAFF_DATABASE_URL", None)
os.environ["JWT_SECRET"] = "test-secret-test-secret-test-secret-0123"
os.environ["OPENAI_API_KEY"] = ""
os.environ["SERVE_FRONTEND"] = "true"
os.environ["CONFIRM_EMAIL"] = "false"                      # test_confirm_email.py turns it on
os.environ["BUNDLED_UPDATES"] = "false"
os.environ["WEB_LOOKUP"] = "false"                       # tests that need it turn it on and answer the requests themselves
os.environ["CHAT_RATE_PER_MINUTE"] = "1000"
os.environ["AUTH_RATE_PER_MINUTE"] = "1000"
os.environ["IMAGE_RATE_PER_MINUTE"] = "1000"

import psycopg  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from psycopg.rows import dict_row  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
MIGRATIONS = sorted((REPO / "database" / "migrations").glob("*.sql"))
PASSWORD = "correct-horse-battery"


def _rebuild_database() -> None:
    with psycopg.connect(TEST_URL, autocommit=True) as conn:
        conn.execute("DROP SCHEMA IF EXISTS app, pharma_api, pharma, palestine CASCADE")
    with psycopg.connect(TEST_URL) as conn:
        for migration in MIGRATIONS:
            conn.execute(migration.read_text())
    subprocess.run([sys.executable, str(REPO / "database" / "import_labels.py")], check=True,
                   env={**os.environ, "DATABASE_URL": TEST_URL}, capture_output=True)


@pytest.fixture(scope="session")
def app():
    _rebuild_database()
    from app import cli
    from app.main import create_app

    cli.main(["create-user", "--email", "pharmacist@test.example", "--name", "Test Pharmacist",
              "--password", PASSWORD, "--role", "pharmacist"])
    cli.main(["create-user", "--email", "admin@test.example", "--name", "Test Admin",
              "--password", PASSWORD, "--role", "admin"])
    cli.main(["load-palestine"])
    cli.main(["dev-publish", "--pharmacist", "pharmacist@test.example", "--admin", "admin@test.example"])
    return create_app()


@pytest.fixture()
def db(app):
    with psycopg.connect(TEST_URL, row_factory=dict_row, autocommit=True) as conn:
        yield conn


@pytest.fixture()
def client(app, db):
    db.execute("""DELETE FROM app.feedback; DELETE FROM app.messages; DELETE FROM app.conversations;
                  DELETE FROM app.search_history; DELETE FROM app.saved_medicines; DELETE FROM app.password_resets;
                  DELETE FROM app.box_photos; DELETE FROM app.learned_names;
                  DELETE FROM app.rate_limits; DELETE FROM app.translations; DELETE FROM pharma.market_offers;
                  DELETE FROM pharma.curated_interactions; DELETE FROM pharma.curated_alternatives;
                  DELETE FROM pharma.curation_proposals;
                  DELETE FROM pharma.staff_members WHERE actor_id NOT IN (
                      SELECT user_id::text FROM app.users WHERE email IN ('pharmacist@test.example', 'admin@test.example'));
                  DELETE FROM app.users WHERE email NOT IN ('pharmacist@test.example', 'admin@test.example')""")
    from app.config import get_settings
    from app.routers import auth, chat
    from app.services import answer_cache, names
    auth.auth_limiter.reset()
    auth.reset_limiter.reset()
    auth.code_limiter.reset()
    chat.chat_limiter.reset()
    names.clear_cache()
    answer_cache.clear()
    settings = get_settings()
    saved = {k: getattr(settings, k) for k in ("rate_limit_store", "translation_provider", "libretranslate_url",
                                                "smtp_host", "smtp_port", "smtp_starttls")}
    with TestClient(app) as test_client:
        yield test_client
    for key, value in saved.items():
        setattr(settings, key, value)


def register(client, email="sara@test.example", name="Sara", language="en") -> dict:
    response = client.post("/api/auth/register", json={"email": email, "password": PASSWORD,
                                                       "display_name": name, "language": language})
    assert response.status_code == 201, response.text
    return response.json()


def auth_header(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def user(client) -> dict:
    data = register(client)
    return {**data, "headers": auth_header(data["access_token"])}


def login(client, email: str) -> dict:
    response = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return auth_header(response.json()["access_token"])


@pytest.fixture()
def pharmacist(client) -> dict:
    return login(client, "pharmacist@test.example")


@pytest.fixture()
def admin(client) -> dict:
    return login(client, "admin@test.example")


@pytest.fixture()
def second_pharmacist(client, admin) -> dict:
    data = register(client, email="pharm2@test.example", name="Second Pharmacist")
    client.put("/api/staff/members", headers=admin, json={"email": "pharm2@test.example", "role": "pharmacist"})
    return auth_header(data["access_token"])


def medicine_id(client, name: str) -> str:
    response = client.get("/api/medicines/search", params={"q": name, "limit": 1})
    assert response.status_code == 200 and response.json()["results"], name
    return response.json()["results"][0]["medicine_id"]
