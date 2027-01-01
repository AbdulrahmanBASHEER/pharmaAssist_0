"""Answers to questions that were asked before, for a few hours: they come at once and use none of the day's free
requests. Only the first question of a conversation counts, since later ones depend on what was said. Nothing is
written down: the answers are in memory, under a fingerprint of the question."""

import hashlib
import threading
import time
from collections import OrderedDict
from copy import deepcopy

from ..config import get_settings
from .names import normalize

_MOST = 400
_kept: OrderedDict[str, tuple[float, dict]] = OrderedDict()
_lock = threading.Lock()


def _name(message: str, language: str) -> str:
    return hashlib.sha256(f"{language}\n{normalize(message)}".encode()).hexdigest()


def find(message: str, language: str) -> dict | None:
    with _lock:
        name = _name(message, language)
        until, result = _kept.get(name, (0.0, {}))
        if until <= time.time():
            _kept.pop(name, None)
            return None
        _kept.move_to_end(name)
        return deepcopy(result)


def keep(message: str, language: str, result: dict) -> None:
    """A full answer only: not a question back, and not one given while the language model was busy."""
    minutes = get_settings().answer_cache_minutes
    if minutes <= 0 or result.get("status") != "answered" or result.get("ai_busy"):
        return
    with _lock:
        _kept[_name(message, language)] = (time.time() + minutes * 60, deepcopy(result))
        while len(_kept) > _MOST:
            _kept.popitem(last=False)


def clear() -> None:
    with _lock:
        _kept.clear()
