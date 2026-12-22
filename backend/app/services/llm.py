"""OpenAI chat completions over plain HTTP. The assistant falls back to label excerpts when no
key is configured or the call fails, so the API never depends on the model being reachable."""

import logging

import httpx

from ..config import get_settings


logger = logging.getLogger("pharmaassist")


class LLMUnavailable(Exception):
    pass


SYSTEM_PROMPT = """You are PharmaAssistant, a medication information assistant for patients and carers.

Answer ONLY from the numbered label excerpts in the CONTEXT message. They come from approved, \
pharmacist-reviewed US drug labels.

Rules:
1. Use plain, calm language a 12-year-old could follow. Explain medical terms in a few words.
2. Never diagnose, never prescribe, and never give a personal dose, amount or schedule. If asked, \
say you cannot, and point the person to the leaflet and their pharmacist or doctor.
3. If the excerpts do not contain the answer, say that the approved label information does not \
cover it. Never add facts, doses, brand names or claims that are not in the excerpts.
4. Cite the excerpts you use as [1], [2] after the sentence they support.
5. If the person mentions pregnancy or breast-feeding, a child, an older adult or a long-term \
condition, start with what the label says for that situation.
6. Never say one medicine can replace another. Same-ingredient products need a pharmacist's check.
7. Keep the answer under 180 words. Finish with one short line telling the person to confirm with \
their pharmacist or doctor.
8. Reply in {language}. Keep medicine names as written in the label."""


def generate(language: str, context: str, history: list[dict], question: str) -> str:
    settings = get_settings()
    if not settings.openai_api_key:
        raise LLMUnavailable("No OpenAI API key configured")
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT.format(language="Arabic" if language == "ar" else "English")},
        {"role": "system", "content": "CONTEXT\n" + context},
        *[{"role": m["role"], "content": m["content"][:2000]} for m in history[-6:]],
        {"role": "user", "content": question},
    ]
    body = {"model": settings.openai_model, "messages": messages, "temperature": 0.2,
            "max_tokens": settings.openai_max_tokens}
    if settings.openai_reasoning_effort:
        body["reasoning_effort"] = settings.openai_reasoning_effort
    try:
        response = httpx.post(
            f"{settings.openai_base_url.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {settings.openai_api_key}"},
            json=body,
            timeout=settings.openai_timeout_seconds,
        )
        response.raise_for_status()
        choice = response.json()["choices"][0]
        text = choice["message"].get("content")
    except httpx.HTTPStatusError as exc:
        # The status says what to fix: 401/403 key, 404 model name, 429 quota
        logger.warning("Assistant model refused the request (HTTP %s); quoting the label instead. "
                       "Check OPENAI_API_KEY, OPENAI_MODEL and the provider's quota", exc.response.status_code)
        raise LLMUnavailable(str(exc)) from exc
    except (httpx.HTTPError, KeyError, IndexError, TypeError, AttributeError, ValueError) as exc:
        logger.warning("Assistant model unavailable (%s); quoting the label instead", type(exc).__name__)
        raise LLMUnavailable(str(exc)) from exc
    if choice.get("finish_reason") == "length":
        # Half a medicine answer can lose its warning, so it is never shown
        logger.warning("Assistant model hit OPENAI_MAX_TOKENS (%s); quoting the label instead",
                       settings.openai_max_tokens)
        raise LLMUnavailable("The model's answer was cut off")
    if not text or not text.strip():
        raise LLMUnavailable("Empty model response")
    return text.strip()
