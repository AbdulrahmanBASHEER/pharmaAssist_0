from fastapi import APIRouter

from .. import __version__
from ..config import get_settings
from ..security import Db

router = APIRouter(prefix="/api", tags=["system"])


@router.get("/health", summary="Service and catalogue status")
def health(conn: Db):
    counts = conn.execute(
        """SELECT (SELECT count(*) FROM pharma_api.medicines)::int AS published_medicines,
                  (SELECT count(*) FROM pharma.label_versions)::int AS label_versions,
                  (SELECT max(published_at) FROM pharma_api.medicines) AS last_published_at"""
    ).fetchone()
    return {
        "status": "ok",
        "version": __version__,
        "database": "ok",
        "assistant_mode": "llm" if get_settings().llm_enabled else "label_excerpt",
        **counts,
    }
