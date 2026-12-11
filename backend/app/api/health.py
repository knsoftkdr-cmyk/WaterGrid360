from fastapi import APIRouter

from .. import __version__
from ..config import get_settings
from ..db import get_pool

router = APIRouter(tags=["health"])


@router.get("/api/health")
def health() -> dict:
    """App status plus a live database check. Never raises: reports what is wrong instead."""
    settings = get_settings()
    result: dict = {"status": "ok", "version": __version__, "env": settings.app_env, "database": {}}
    if not settings.database_configured:
        result["status"] = "degraded"
        result["database"] = {"ok": False, "error": "DATABASE_URL not set in .env"}
        return result
    try:
        with get_pool().connection() as conn:
            row = conn.execute(
                "select version() as pg, "
                " (select extversion from pg_extension where extname = 'postgis') as postgis, "
                " exists(select 1 from information_schema.tables "
                "        where table_schema = 'wg' and table_name = 'schema_migrations') as migrated"
            ).fetchone()
        result["database"] = {
            "ok": True,
            "postgres": row["pg"].split(",")[0],
            "postgis": row["postgis"],
            "migrated": row["migrated"],
        }
    except Exception as exc:  # report, don't crash the health endpoint
        result["status"] = "degraded"
        result["database"] = {"ok": False, "error": type(exc).__name__}
    return result
