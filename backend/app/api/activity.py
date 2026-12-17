"""Recent changes from wg.audit_log (register 139, 140). Read only, admin only."""
from fastapi import APIRouter, Depends

from ..services.alerts import AlertRepo
from .deps import get_alert_repo, require

router = APIRouter(prefix="/api/v1", tags=["activity"])


@router.get("/activity", dependencies=[Depends(require("users.manage"))])
def activity(repo: AlertRepo = Depends(get_alert_repo)) -> list[dict]:
    return repo.conn.execute(
        "select at, actor, action, entity, entity_id::text as entity_id "
        "from wg.audit_log order by at desc limit 200").fetchall()
