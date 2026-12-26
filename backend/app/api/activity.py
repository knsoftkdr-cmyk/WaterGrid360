"""Recent changes from wg.audit_log (register 139, 140). Read only, admin only."""
from fastapi import APIRouter, Depends, Query

from ..services import ai_usage
from ..services.alerts import AlertRepo
from .deps import get_alert_repo, require

router = APIRouter(prefix="/api/v1", tags=["activity"])


@router.get("/activity", dependencies=[Depends(require("users.manage"))])
def activity(repo: AlertRepo = Depends(get_alert_repo)) -> list[dict]:
    return repo.conn.execute(
        "select at, actor, action, entity, entity_id::text as entity_id "
        "from wg.audit_log order by at desc limit 200").fetchall()


@router.get("/activity/ai-usage", dependencies=[Depends(require("users.manage"))])
def ai_usage_summary(days: int = Query(30, ge=1, le=366), repo: AlertRepo = Depends(get_alert_repo)) -> dict:
    """Tokens and list-price cost of the AI runs (task 91)."""
    return ai_usage.usage(repo.conn, days)
