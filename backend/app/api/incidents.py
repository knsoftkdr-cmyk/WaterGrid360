from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..services.incident_flow import TRANSITIONS, WorkflowError
from ..services.incident_repo import IncidentRepo
from ..services.auth import User
from .deps import active_user, get_incident_repo

router = APIRouter(prefix="/api/v1", tags=["incidents"])


class NewIncident(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    description: str | None = Field(default=None, max_length=4000)
    category: str = Field(default="other", pattern="^(data_quality|equipment|water_quality|supply|energy|other)$")
    severity: str = Field(pattern="^(low|medium|high|critical)$")
    site_code: str | None = None
    device_code: str | None = None
    quality_issue_id: str | None = None
    assigned_to: str | None = Field(default=None, max_length=80)
    due_at: datetime | None = None


class Action(BaseModel):
    action: str = Field(pattern="^(" + "|".join(TRANSITIONS) + ")$")
    note: str | None = Field(default=None, max_length=4000)
    assigned_to: str | None = Field(default=None, max_length=80)
    resolution: str | None = Field(default=None, max_length=4000)


class Evidence(BaseModel):
    kind: str = Field(pattern="^(note|photo|reading|document|link)$")
    description: str = Field(min_length=3, max_length=2000)
    url: str | None = Field(default=None, max_length=1000, pattern=r"^https?://")


# Which permission each workflow action needs. Operators may only work on incidents assigned to them.
ACTION_PERMISSION = {"assign": "incident.assign", "approve": "incident.approve", "reject": "incident.approve",
                     "reopen": "incident.approve", "start": "incident.work", "submit": "incident.work",
                     "comment": "incident.work"}
OWN_WORK = {"start", "submit", "evidence"}


def _allow(user: User, action: str, incident: dict | None = None) -> None:
    perm = "incident.work" if action == "evidence" else ACTION_PERMISSION[action]
    if not user.can(perm):
        raise HTTPException(403, f"Your role ({user.role_name}) cannot {action} incidents")
    if action in OWN_WORK and incident is not None and not user.can("incident.assign"):
        if (incident.get("assigned_to") or "").lower() != user.username.lower():
            raise HTTPException(403, "Only the person this incident is assigned to can do this")


def _check_assignee(repo: IncidentRepo, username: str | None) -> str | None:
    if not username:
        return None
    row = repo.conn.execute("select username from wg.app_user where lower(username) = lower(%s) and active",
                            (username.strip(),)).fetchone()
    if row is None:
        raise HTTPException(422, f"'{username}' is not an active user")
    return row["username"]


@router.get("/incidents")
def list_incidents(status: str | None = Query("active"), site: str | None = None, assigned_to: str | None = None,
                   repo: IncidentRepo = Depends(get_incident_repo)) -> list[dict]:
    return repo.list(status or None, site, assigned_to)


@router.post("/incidents", status_code=201)
def create(body: NewIncident, user: User = Depends(active_user), repo: IncidentRepo = Depends(get_incident_repo)) -> dict:
    if not user.can("incident.create"):
        raise HTTPException(403, f"Your role ({user.role_name}) cannot raise incidents")
    if body.assigned_to and not user.can("incident.assign"):
        raise HTTPException(403, "Only an engineer can assign incidents")
    data = body.model_dump()
    data["assigned_to"] = _check_assignee(repo, body.assigned_to)
    try:
        return repo.create(**data, actor=user.username)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except WorkflowError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/incidents/{incident_id}")
def get(incident_id: str, repo: IncidentRepo = Depends(get_incident_repo)) -> dict:
    row = repo.get(incident_id)
    if row is None:
        raise HTTPException(404, "Incident not found")
    return row


@router.post("/incidents/{incident_id}/actions")
def act(incident_id: str, body: Action, user: User = Depends(active_user),
        repo: IncidentRepo = Depends(get_incident_repo)) -> dict:
    cur = repo.get(incident_id)
    if cur is None:
        raise HTTPException(404, "Incident not found")
    _allow(user, body.action, cur)
    assignee = _check_assignee(repo, body.assigned_to) if body.action == "assign" else None
    try:
        row = repo.act(incident_id, body.action, user.username, note=body.note,
                       assigned_to=assignee, resolution=body.resolution)
    except WorkflowError as exc:
        raise HTTPException(409, str(exc)) from exc
    if row is None:
        raise HTTPException(404, "Incident not found")
    return row


@router.post("/incidents/{incident_id}/evidence", status_code=201)
def evidence(incident_id: str, body: Evidence, user: User = Depends(active_user),
             repo: IncidentRepo = Depends(get_incident_repo)) -> dict:
    cur = repo.get(incident_id)
    if cur is None:
        raise HTTPException(404, "Incident not found")
    _allow(user, "evidence", cur)
    try:
        row = repo.add_evidence(incident_id, user.username, body.kind, body.description.strip(), body.url)
    except WorkflowError as exc:
        raise HTTPException(409, str(exc)) from exc
    if row is None:
        raise HTTPException(404, "Incident not found")
    return row
