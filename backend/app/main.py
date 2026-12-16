import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import __version__
from .api import activity, agents, alerts, analytics, auth, health, incidents, quality, registry, reports, telemetry
from .api.deps import active_user
from .config import get_settings
from .db import close_pool, get_pool


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    task = None
    if settings.database_configured and settings.alert_interval_minutes > 0:
        task = asyncio.create_task(_alert_loop(settings.alert_interval_minutes * 60, settings.data_mode))
    yield
    if task:
        task.cancel()
    close_pool()


log = logging.getLogger("watergrid.alerts")


def _check_alerts(mode: str) -> dict:
    from .services.alerts import AlertEngine

    with get_pool().connection() as conn:
        return AlertEngine(conn, mode).run()


async def _alert_loop(every: float, mode: str) -> None:
    """Check alert rules in the background. Monitoring only: nothing is switched in the field."""
    await asyncio.sleep(20)
    while True:
        try:
            log.info("alerts checked: %s", await asyncio.to_thread(_check_alerts, mode))
        except Exception:  # keep checking even if one run fails
            log.exception("alert check failed")
        await asyncio.sleep(every)


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="WaterGrid 360 API", version=__version__, lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["GET", "POST", "PATCH"],
        expose_headers=["Content-Disposition"],
        allow_headers=["*"],
    )
    app.include_router(health.router)
    app.include_router(auth.router)
    # Every data endpoint needs a signed-in user; write endpoints check the role's permissions as well.
    signed_in = [Depends(active_user)]
    for module in (activity, registry, telemetry, quality, incidents, analytics, alerts, agents, reports):
        app.include_router(module.router, dependencies=signed_in)
    return app


app = create_app()
