"""CORS_ORIGINS is read the way .env.example writes it."""

import pytest

from app.config import Settings


@pytest.mark.parametrize("raw", ["http://a.test, http://b.test", '["http://a.test","http://b.test"]'])
def test_cors_origins_from_env(monkeypatch, raw):
    monkeypatch.setenv("CORS_ORIGINS", raw)
    assert Settings(_env_file=None).cors_origins == ["http://a.test", "http://b.test"]


def test_cors_origins_from_env_file(tmp_path, monkeypatch):
    monkeypatch.delenv("CORS_ORIGINS", raising=False)
    env = tmp_path / ".env"
    env.write_text("CORS_ORIGINS=http://localhost:8000,http://127.0.0.1:8000\n")
    assert Settings(_env_file=env).cors_origins == ["http://localhost:8000", "http://127.0.0.1:8000"]
