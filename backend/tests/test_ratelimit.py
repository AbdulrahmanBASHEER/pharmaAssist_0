import pytest
from fastapi import HTTPException

from app.config import get_settings
from app.ratelimit import RateLimiter


def test_database_store_is_shared_between_processes(client):
    settings = get_settings()
    settings.rate_limit_store = "database"
    worker_one, worker_two = RateLimiter("shared-test", 3), RateLimiter("shared-test", 3)
    worker_one.check("10.0.0.1")
    worker_two.check("10.0.0.1")
    worker_one.check("10.0.0.1")
    with pytest.raises(HTTPException) as blocked:
        worker_two.check("10.0.0.1")
    assert blocked.value.status_code == 429 and int(blocked.value.headers["Retry-After"]) >= 1
    worker_two.check("10.0.0.2")  # another client has its own budget


def test_memory_store_ignores_the_connection(client):
    get_settings().rate_limit_store = "memory"
    limiter = RateLimiter("memory-test", 1)
    limiter.check("a")
    with pytest.raises(HTTPException):
        limiter.check("a")


def test_login_uses_the_database_store(client, db):
    get_settings().rate_limit_store = "database"
    for _ in range(3):
        assert client.post("/api/auth/login", json={"email": "nobody@test.example",
                                                    "password": "whatever-123"}).status_code == 401
    row = db.execute("SELECT sum(hits) AS n FROM app.rate_limits WHERE bucket LIKE 'auth:%'").fetchone()
    assert row["n"] == 3, "failed logins count even though their request rolls back"
