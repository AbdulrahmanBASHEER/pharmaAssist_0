import random
import time
from collections import defaultdict, deque
from threading import Lock

from fastapi import HTTPException, Request, status

from .config import get_settings


def _too_many(retry_after: int) -> HTTPException:
    return HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many requests. Try again shortly.",
                         headers={"Retry-After": str(max(1, retry_after))})


class RateLimiter:
    """Per-client request limit per minute.

    RATE_LIMIT_STORE=memory keeps a sliding window in this process. RATE_LIMIT_STORE=database keeps
    one-minute windows in `app.rate_limits`, shared by every backend process. Each hit is committed on
    its own connection, so a request that fails afterwards (a wrong password) still counts."""

    def __init__(self, name: str, per_minute: int):
        self.name = name
        self.per_minute = per_minute
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def check(self, key: str) -> None:
        if get_settings().rate_limit_store == "database":
            self._check_database(key)
        else:
            self._check_memory(key)

    def _check_memory(self, key: str) -> None:
        now = time.monotonic()
        with self._lock:
            hits = self._hits[key]
            while hits and now - hits[0] > 60:
                hits.popleft()
            if len(hits) >= self.per_minute:
                raise _too_many(int(60 - (now - hits[0])) + 1)
            hits.append(now)

    def _check_database(self, key: str) -> None:
        from .db import main_pool

        with main_pool().connection() as conn:
            row = self._hit(conn, key)
        if row["hits"] > self.per_minute:
            raise _too_many(int(row["remaining"]) + 1)

    def _hit(self, conn, key: str) -> dict:
        row = conn.execute(
            """INSERT INTO app.rate_limits (bucket, window_start, hits)
               VALUES (%s, date_trunc('minute', clock_timestamp()), 1)
               ON CONFLICT (bucket, window_start) DO UPDATE SET hits = app.rate_limits.hits + 1
               RETURNING hits,
                         extract(epoch FROM date_trunc('minute', clock_timestamp()) + interval '1 minute'
                                 - clock_timestamp()) AS remaining""",
            (f"{self.name}:{key}"[:200],),
        ).fetchone()
        if random.random() < 0.02:
            conn.execute("DELETE FROM app.rate_limits WHERE window_start < clock_timestamp() - interval '5 minutes'")
        return row

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


def client_key(request: Request) -> str:
    header = get_settings().client_ip_header
    return (request.headers.get(header) if header else None) or (request.client.host if request.client else "unknown")
