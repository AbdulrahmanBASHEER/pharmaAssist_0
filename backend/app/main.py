import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from psycopg import OperationalError

from . import __version__
from .config import get_settings
from .db import close_pools
from .middleware import ApiAnswers, QuietChecks
from .routers import auth, chat, health, me, medicines, outbox, setup, staff
from .services import bundled, notices, schema

DESCRIPTION = """
The PharmaAssist API. It serves approved medicine labels from the PostgreSQL catalogue, explains them
through the assistant, and keeps accounts, saved conversations, searches, saved medicines and feedback.

* **Catalogue**: only published label versions (`pharma_api`) are visible.
* **Assistant**: finds the medicine first, asks the person to choose when the match is ambiguous, and
  answers only from that label. Without an OpenAI key it quotes the label directly.
* **Guests** can search and chat; nothing about them is stored.
* **Staff** routes need a pharmacist or admin role.

General information only. Never a diagnosis, a prescription or a personal dose.
"""


@asynccontextmanager
async def lifespan(_: FastAPI):
    schema.ensure()
    bundled.start()
    notices.start()
    yield
    close_pools()


def create_app() -> FastAPI:
    logger = logging.getLogger("pharmaassist")
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s %(name)s: %(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    settings = get_settings()
    app = FastAPI(title="PharmaAssist API", version=__version__, description=DESCRIPTION, lifespan=lifespan)
    logging.getLogger("uvicorn.access").addFilter(QuietChecks())
    app.add_middleware(ApiAnswers)           # inside CORS, so that the page can also read an error
    app.add_middleware(
        CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=False,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"], allow_headers=["Authorization", "Content-Type"],
    )

    @app.exception_handler(OperationalError)
    async def database_unavailable(_: Request, exc: OperationalError):
        return JSONResponse(status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                            content={"detail": "The database is unavailable. Try again shortly."})

    for module in (health, medicines, chat, auth, me, staff, setup, outbox):
        app.include_router(module.router)

    if settings.serve_frontend and settings.frontend_dir.is_dir():
        website, prototype, old = (settings.frontend_dir / name for name in ("website", "prototype", "old"))
        if prototype.is_dir():
            app.mount("/prototype", StaticFiles(directory=prototype, html=True), name="prototype")
        if old.is_dir():                                  # the design before December 2026: /old/website/
            app.mount("/old", StaticFiles(directory=old, html=True), name="old")
        if website.is_dir():
            app.mount("/", StaticFiles(directory=website, html=True), name="website")
    else:
        @app.get("/", include_in_schema=False)
        def root():
            return RedirectResponse(settings.site_url or "/docs")

    return app


app = create_app()
