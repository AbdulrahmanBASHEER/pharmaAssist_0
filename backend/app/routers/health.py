from fastapi import APIRouter

from .. import __version__
from ..config import get_settings
from ..security import Db
from ..services import image_search

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/live", summary="Whether the server runs")
def live():
    """For the host's checks: it does not wake the database."""
    return {"status": "ok"}


@router.get("/health", summary="Service and catalogue status")
def health(conn: Db):
    settings = get_settings()
    counts = conn.execute(
        """SELECT (SELECT count(*) FROM pharma_api.medicines)::int AS published_medicines,
                  (SELECT count(*) FROM pharma.label_versions)::int AS label_versions,
                  (SELECT max(published_at) FROM pharma_api.medicines) AS last_published_at,
                  (SELECT count(*) FROM pharma_api.interactions)::int AS reviewed_interactions,
                  (SELECT count(*) FROM pharma_api.market_offers
                    WHERE observed_at > now() - make_interval(days => %s))::int AS current_offers""",
        (settings.offer_max_age_days,),
    ).fetchone()
    return {
        "status": "ok",
        "version": __version__,
        "database": "ok",
        "assistant_mode": "llm" if settings.llm_enabled else "label_excerpt",
        "translation_mode": settings.translation_mode,
        "mail_mode": settings.mail_mode,
        "confirm_email": settings.confirm_email,
        "rate_limit_store": settings.rate_limit_store,
        "photo_search": image_search.recognizer_status(),
        **counts,
    }
