from fastapi import APIRouter, Depends

from ..config import get_settings
from ..services import monitoring
from ..services.auth import User
from .deps import _conn, require

router = APIRouter(prefix="/api/v1", tags=["monitoring"])


@router.get("/monitoring")
def system_monitoring(_: User = Depends(require("users.manage"))) -> dict:
    """Live health of the database, partitions, storage, queues, backups and restore checks. Administrators only."""
    with _conn() as conn:
        return monitoring.collect(conn, get_settings())
