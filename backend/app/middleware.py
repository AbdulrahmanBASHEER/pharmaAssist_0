"""What every answer of the API gets: a reference, security headers and how long it may be kept. An error nobody
expected becomes a short JSON answer with that reference, and the reason goes to the log under the same one."""

import logging
import secrets
import time

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from .config import get_settings

log = logging.getLogger("pharmaassist")
SLOW_SECONDS = 10
# The published catalogue is the same for everyone and changes rarely
KEEP = ("/api/medicines", "/api/local")


class ApiAnswers(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        path = request.url.path
        if not path.startswith("/api/"):
            return await call_next(request)
        reference, start = secrets.token_hex(4), time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            log.exception("[%s] %s %s failed", reference, request.method, path)
            response = JSONResponse({"detail": f"Something went wrong on the server. Reference: {reference}"}, status_code=500)
        took = time.perf_counter() - start
        if took > SLOW_SECONDS:
            log.warning("[%s] %s %s took %.1f s", reference, request.method, path, took)
        headers = response.headers
        headers["X-Request-ID"] = reference
        headers["X-Content-Type-Options"] = "nosniff"
        headers["X-Frame-Options"] = "DENY"
        headers["Referrer-Policy"] = "no-referrer"
        if get_settings().app_base_url.startswith("https://"):
            headers["Strict-Transport-Security"] = "max-age=31536000"
        if "cache-control" not in headers:
            shared = request.method == "GET" and response.status_code == 200 and path.startswith(KEEP) and "authorization" not in request.headers
            headers["Cache-Control"] = "public, max-age=300" if shared else "no-store"
            if shared:
                headers.append("Vary", "Authorization")
        return response


class QuietChecks(logging.Filter):
    """The host asks /api/live every few seconds. Those lines would hide the others."""

    def filter(self, record: logging.LogRecord) -> bool:
        return "/api/live" not in record.getMessage()
