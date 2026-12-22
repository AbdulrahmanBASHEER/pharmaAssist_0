"""Machine translation of English label text, cached in `app.translations`.

TRANSLATION_PROVIDER picks the engine: `libretranslate` (a self-hosted LibreTranslate server at
LIBRETRANSLATE_URL, no cloud account needed), `llm` (the configured OpenAI-compatible model), or
`auto` (LibreTranslate when its URL is set, else the model when a key is set, else none)."""

import hashlib
import json
import logging

import httpx
from psycopg import Connection

from ..config import get_settings

log = logging.getLogger("pharmaassist.translate")
MAX_CHARS = 4000


class TranslationUnavailable(Exception):
    pass


def provider() -> str:
    return get_settings().translation_mode


def _libretranslate(texts: list[str], target: str) -> list[str]:
    settings = get_settings()
    payload = {"q": texts, "source": "en", "target": target, "format": "text"}
    if settings.libretranslate_api_key:
        payload["api_key"] = settings.libretranslate_api_key
    try:
        response = httpx.post(settings.libretranslate_url.rstrip("/") + "/translate", json=payload,
                              timeout=settings.openai_timeout_seconds)
        response.raise_for_status()
        translated = response.json()["translatedText"]
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        raise TranslationUnavailable(f"LibreTranslate failed: {exc}") from exc
    if isinstance(translated, str):
        translated = [translated]
    if len(translated) != len(texts):
        raise TranslationUnavailable("LibreTranslate returned a different number of passages")
    return translated


def _llm(texts: list[str], target: str) -> list[str]:
    settings = get_settings()
    language = "Arabic (Modern Standard)" if target == "ar" else "English"
    prompt = (f"Translate each medicine-label passage in this JSON array into {language}. Keep medicine names, "
              "numbers, units and warning meaning exactly. Do not add or drop information. Reply with only a "
              "JSON array of strings in the same order.")
    try:
        response = httpx.post(
            settings.openai_base_url.rstrip("/") + "/chat/completions",
            headers={"Authorization": f"Bearer {settings.openai_api_key}"},
            json={"model": settings.openai_model, "temperature": 0,
                  **({"reasoning_effort": settings.openai_reasoning_effort} if settings.openai_reasoning_effort else {}),
                  "messages": [{"role": "system", "content": prompt},
                               {"role": "user", "content": json.dumps(texts, ensure_ascii=False)}]},
            timeout=settings.openai_timeout_seconds,
        )
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"].strip()
        content = content.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        translated = json.loads(content)
    except (httpx.HTTPError, KeyError, IndexError, ValueError) as exc:
        raise TranslationUnavailable(f"Model translation failed: {exc}") from exc
    if not isinstance(translated, list) or len(translated) != len(texts) or not all(isinstance(t, str) for t in translated):
        raise TranslationUnavailable("The model did not return one translation per passage")
    return translated


def call_provider(name: str, texts: list[str], target: str) -> list[str]:
    if name == "libretranslate":
        return _libretranslate(texts, target)
    if name == "llm":
        return _llm(texts, target)
    raise TranslationUnavailable("No translation provider is configured")


def translate_texts(conn: Connection, texts: list[str], target: str = "ar") -> list[str]:
    """Translations in the same order; empty passages come back unchanged. Raises
    TranslationUnavailable when no provider is configured or it fails."""
    name = provider()
    if name == "none":
        raise TranslationUnavailable("No translation provider is configured")
    clipped = [t[:MAX_CHARS] for t in texts]
    hashes = [hashlib.sha256(t.encode()).digest() for t in clipped]
    rows = conn.execute(
        "SELECT source_hash, translated_text FROM app.translations WHERE target_language = %s AND source_hash = ANY(%s)",
        (target, list(set(hashes))),
    ).fetchall() if hashes else []
    done = {bytes(r["source_hash"]): r["translated_text"] for r in rows}
    missing: dict[bytes, str] = {}
    for digest, text in zip(hashes, clipped):
        if digest not in done and text.strip():
            missing[digest] = text
    if missing:
        results = call_provider(name, list(missing.values()), target)
        for (digest, text), result in zip(missing.items(), results):
            done[digest] = result
            conn.execute(
                """INSERT INTO app.translations (source_hash, target_language, provider, source_text, translated_text)
                   VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING""",
                (digest, target, name, text, result),
            )
    return [done.get(digest, text) for digest, text in zip(hashes, clipped)]
