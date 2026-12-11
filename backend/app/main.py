from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import __version__
from .api import auth, health, incidents, quality, registry, telemetry
from .api.deps import active_user
from .config import get_settings
from .db import close_pool


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield
    close_pool()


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
    for module in (registry, telemetry, quality, incidents):
        app.include_router(module.router, dependencies=signed_in)
    return app


app = create_app()
