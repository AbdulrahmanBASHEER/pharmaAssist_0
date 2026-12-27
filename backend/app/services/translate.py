"""Machine translation of English label text, cached in `app.translations`.

TRANSLATION_PROVIDER picks the engine: `libretranslate` (a self-hosted LibreTranslate server at
LIBRETRANSLATE_URL, no cloud account needed), `llm` (the configured OpenAI-compatible model), or
`auto` (LibreTranslate when its URL is set, else the model when a key is set, else none)."""

import hashlib
import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor

import httpx
from psycopg import Connection

from ..config import get_settings
from . import llm

log = logging.getLogger("pharmaassist.translate")
# Label sections run to 28,000 characters, so they are translated in pieces, several pieces to a request
SEGMENT_CHARS = 2500
BATCH_CHARS = 5000
PARALLEL = 3
_BREAK = re.compile(r"\n{2,}|\n|(?<=[.!?;])\s+")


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
        content = llm.complete([{"role": "system", "content": prompt},
                                {"role": "user", "content": json.dumps(texts, ensure_ascii=False)}], temperature=0,
                               max_tokens=max(settings.openai_max_tokens, 8000), patience=2.0)
        content = content.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        translated = json.loads(content)
    except (llm.LLMUnavailable, ValueError) as exc:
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


def split(text: str, limit: int = SEGMENT_CHARS) -> list[str]:
    """Pieces of at most `limit` characters cut at paragraph or sentence ends. Joined, they are the
    whole text, so nothing is ever dropped."""
    pieces, start = [], 0
    while len(text) - start > limit:
        window = text[start:start + limit]
        ends = [m.end() for m in _BREAK.finditer(window) if m.end() > limit // 3]
        end = ends[-1] if ends else (window.rfind(" ") + 1 or limit)
        pieces.append(text[start:start + end])
        start += end
    return [*pieces, text[start:]]


def _batches(texts: list[str]) -> list[list[str]]:
    out: list[list[str]] = []
    size = 0
    for text in texts:
        if not out or size + len(text) > BATCH_CHARS:
            out.append([])
            size = 0
        out[-1].append(text)
        size += len(text)
    return out


def translate_texts(conn: Connection, texts: list[str], target: str = "ar") -> list[str]:
    """Translations in the same order; empty passages come back unchanged. Raises
    TranslationUnavailable when no provider is configured or it fails."""
    name = provider()
    if name == "none":
        raise TranslationUnavailable("No translation provider is configured")
    pieces = [split(t) for t in texts]
    digest_of = {p: hashlib.sha256(p.strip().encode()).digest() for ps in pieces for p in ps}
    hashes = list(set(digest_of.values()))
    rows = conn.execute(
        "SELECT source_hash, translated_text FROM app.translations WHERE target_language = %s AND source_hash = ANY(%s)",
        (target, hashes),
    ).fetchall() if hashes else []
    done = {bytes(r["source_hash"]): r["translated_text"] for r in rows}
    missing: dict[bytes, str] = {}
    for piece, digest in digest_of.items():
        if digest not in done and piece.strip():
            missing[digest] = piece.strip()
    if missing:
        batches = _batches(list(missing.values()))
        failed: TranslationUnavailable | None = None
        with ThreadPoolExecutor(max_workers=PARALLEL) as pool:
            jobs = [(batch, pool.submit(call_provider, name, batch, target)) for batch in batches]
        for batch, job in jobs:
            try:
                results = job.result()
            except TranslationUnavailable as exc:
                failed = exc
                continue
            for text, result in zip(batch, results):
                digest = digest_of.get(text) or hashlib.sha256(text.encode()).digest()
                done[digest] = result
                conn.execute(
                    """INSERT INTO app.translations (source_hash, target_language, provider, source_text, translated_text)
                       VALUES (%s, %s, %s, %s, %s) ON CONFLICT DO NOTHING""",
                    (digest, target, name, text, result),
                )
        if failed:
            conn.commit()   # what was translated is kept, so the next try has less to do
            raise failed

    def render(piece: str) -> str:
        lead, tail = piece[:len(piece) - len(piece.lstrip())], piece[len(piece.rstrip()):]
        return lead + done.get(digest_of[piece], piece.strip()) + tail if piece.strip() else piece

    return ["".join(render(p) for p in ps) for ps in pieces]


def brief(text: str, limit: int = 700) -> str:
    """The start of a long passage, cut at a sentence end and marked as cut."""
    if len(text) <= limit * 1.3:
        return text
    return split(text, limit)[0].rstrip() + "…"
