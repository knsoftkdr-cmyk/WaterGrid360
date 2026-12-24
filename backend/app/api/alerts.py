from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..config import get_settings
from ..services.alerts import AlertEngine, AlertRepo
from ..services.auth import User
from ..services.incident_flow import WorkflowError
from .deps import get_alert_repo, require

router = APIRouter(prefix="/api/v1", tags=["alerts"])


class Ack(BaseModel):
    note: str | None = Field(default=None, max_length=1000)


class RuleChange(BaseModel):
    threshold: float | None = None
    clear_at: float | None = None
    hold_minutes: int | None = Field(default=None, ge=0, le=1440)
    severity: str | None = Field(default=None, pattern="^(info|warning|critical)$")
    auto_incident: bool | None = None
    assign_to: str | None = Field(default=None, max_length=40)
    enabled: bool | None = None


@router.get("/alerts/summary")
def summary(repo: AlertRepo = Depends(get_alert_repo)) -> dict:
    return repo.summary()


@router.get("/alerts")
def alerts(status: str | None = Query("open", pattern="^(open|active|acknowledged|cleared|all)$"),
           repo: AlertRepo = Depends(get_alert_repo)) -> list[dict]:
    return repo.list(None if status == "all" else status)


@router.get("/alerts/rules")
def rules(repo: AlertRepo = Depends(get_alert_repo)) -> list[dict]:
    return repo.rules()


@router.patch("/alerts/rules/{code}")
def update_rule(code: str, body: RuleChange, user: User = Depends(require("alerts.manage")),
                repo: AlertRepo = Depends(get_alert_repo)) -> dict:
    changes = body.model_dump(exclude_unset=True)
    if "assign_to" in changes and not changes["assign_to"]:
        changes["assign_to"] = None
    try:
        row = repo.update_rule(code, changes, user.username)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if row is None:
        raise HTTPException(404, "Rule not found")
    return row


@router.post("/alerts/evaluate")
def evaluate(_user: User = Depends(require("alerts.manage")), repo: AlertRepo = Depends(get_alert_repo)) -> dict:
    """Check every enabled rule now (it also runs on its own every few minutes)."""
    return AlertEngine(repo.conn, get_settings().data_mode).run()


@router.get("/alerts/{alert_id}")
def alert(alert_id: str, repo: AlertRepo = Depends(get_alert_repo)) -> dict:
    row = repo.get(alert_id)
    if row is None:
        raise HTTPException(404, "Alert not found")
    return row


@router.post("/alerts/{alert_id}/acknowledge")
def acknowledge(alert_id: str, body: Ack, user: User = Depends(require("alerts.acknowledge")),
                repo: AlertRepo = Depends(get_alert_repo)) -> dict:
    try:
        row = repo.acknowledge(alert_id, user.username, body.note)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    if row is None:
        raise HTTPException(404, "Alert not found")
    return row


class Verdict(BaseModel):
    false_alarm: bool


@router.post("/alerts/{alert_id}/verdict")
def verdict(alert_id: str, body: Verdict, user: User = Depends(require("alerts.acknowledge")),
            repo: AlertRepo = Depends(get_alert_repo)) -> dict:
    row = repo.verdict(alert_id, user.username, body.false_alarm)
    if row is None:
        raise HTTPException(404, "Alert not found")
    return row


@router.post("/alerts/{alert_id}/incident")
def open_incident(alert_id: str, user: User = Depends(require("incident.create")),
                  repo: AlertRepo = Depends(get_alert_repo)) -> dict:
    try:
        row = repo.open_incident(alert_id, user.username)
    except (ValueError, WorkflowError, LookupError) as exc:
        raise HTTPException(409, str(exc)) from exc
    if row is None:
        raise HTTPException(404, "Alert not found")
    return row
