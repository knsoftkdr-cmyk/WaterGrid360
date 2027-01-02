import hashlib
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from ..config import get_settings
from ..services.closure_check import ClosureCheck
from ..services import filescan
from ..services.escalation import EscalationError, EscalationRepo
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
    confirmed_cause: str | None = Field(default=None, max_length=1000)
    ai_verdict: str | None = Field(default=None, pattern="^(correct|partly|wrong)$")


class Evidence(BaseModel):
    kind: str = Field(pattern="^(note|photo|reading|document|link)$")
    description: str = Field(min_length=3, max_length=2000)
    url: str | None = Field(default=None, max_length=1000, pattern=r"^https?://")


# Which permission each workflow action needs. Operators may only work on incidents assigned to them.
ACTION_PERMISSION = {"assign": "incident.assign", "approve": "incident.approve", "reject": "incident.approve",
                     "reopen": "incident.approve", "start": "incident.work", "submit": "incident.work",
                     "comment": "incident.work", "acknowledge": "incident.work", "escalate": "incident.escalate"}
OWN_WORK = {"start", "submit", "evidence"}
OWN_OR_UNOWNED = {"acknowledge", "escalate"}


def _allow(user: User, action: str, incident: dict | None = None) -> None:
    perm = "incident.work" if action == "evidence" else ACTION_PERMISSION[action]
    if not user.can(perm):
        raise HTTPException(403, f"Your role ({user.role_name}) cannot {action} incidents")
    if action in OWN_WORK and incident is not None and not user.can("incident.assign"):
        if (incident.get("assigned_to") or "").lower() != user.username.lower():
            raise HTTPException(403, "Only the person this incident is assigned to can do this")
    if action in OWN_OR_UNOWNED and incident is not None and not user.can("incident.assign"):
        if (incident.get("assigned_to") or user.username).lower() != user.username.lower():
            raise HTTPException(403, "This incident is assigned to someone else")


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


@router.get("/incidents/{incident_id}/closure-check")
def closure_check(incident_id: str, repo: IncidentRepo = Depends(get_incident_repo)) -> dict:
    """Are the readings back to normal after the fix? (task 84)"""
    row = repo.get(incident_id)
    if row is None:
        raise HTTPException(404, "Incident not found")
    return ClosureCheck(repo.conn, get_settings().data_mode).run(row["id"])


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
                       assigned_to=assignee, resolution=body.resolution,
                       confirmed_cause=body.confirmed_cause, ai_verdict=body.ai_verdict, mode=get_settings().data_mode)
    except WorkflowError as exc:
        raise HTTPException(409, str(exc)) from exc
    if row is None:
        raise HTTPException(404, "Incident not found")
    return row


class Escalate(BaseModel):
    from_level: int = Field(ge=1, le=3)  # the level on screen, so a repeated request cannot escalate twice
    note: str = Field(min_length=3, max_length=1000)


@router.post("/incidents/{incident_id}/escalate")
def escalate(incident_id: str, body: Escalate, user: User = Depends(active_user),
             repo: IncidentRepo = Depends(get_incident_repo)) -> dict:
    cur = repo.get(incident_id)
    if cur is None:
        raise HTTPException(404, "Incident not found")
    _allow(user, "escalate", cur)
    note = body.note.strip()
    if len(note) < 3:
        raise HTTPException(422, "Say why you are escalating")
    try:
        if not EscalationRepo(repo.conn).manual(incident_id, user.username, body.from_level, note):
            raise HTTPException(404, "Incident not found")
    except EscalationError as exc:
        raise HTTPException(409, str(exc)) from exc
    return repo.get(incident_id)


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


# ---------------------------------------------------------------- photo / file evidence
MAX_FILE = 8 * 1024 * 1024
FILE_TYPES = {  # content type -> file signature it must start with
    "image/jpeg": (b"\xff\xd8\xff",), "image/png": (b"\x89PNG",), "image/webp": (b"RIFF",), "application/pdf": (b"%PDF",),
}


async def read_upload(request: Request, filename: str) -> dict:
    """A validated photo or PDF sent as the request body."""
    content_type = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if content_type not in FILE_TYPES:
        raise HTTPException(415, "Upload a JPG, PNG or WebP photo, or a PDF")
    return await run_in_threadpool(check_file, await request.body(), content_type, filename)


def check_file(data: bytes, content_type: str, filename: str) -> dict:
    """Type, size and safety checks shared by every upload. Raises HTTPException when the file is refused."""
    if content_type not in FILE_TYPES:
        raise HTTPException(415, "Upload a JPG, PNG or WebP photo, or a PDF")
    if not data:
        raise HTTPException(422, "The file is empty")
    if len(data) > MAX_FILE:
        raise HTTPException(413, "The file is larger than 8 MB")
    if not data.startswith(FILE_TYPES[content_type]):
        raise HTTPException(415, "The file content does not match its type")
    try:
        scanned = filescan.scan(data, content_type)
    except filescan.UnsafeFile as exc:
        raise HTTPException(422, str(exc)) from exc
    except filescan.ScannerDown as exc:
        raise HTTPException(503, str(exc)) from exc
    name = filename.replace("\\", "/").split("/")[-1][:200]
    return {"filename": name, "content_type": content_type, "data": data, "sha256": hashlib.sha256(data).hexdigest(),
            "scan_status": scanned}


def file_response(conn, f: dict, user: User, entity: str, entity_id) -> Response:
    """Send a stored file, after checking that it is still the file that was uploaded. Every opening is logged."""
    data = bytes(f["data"])
    if hashlib.sha256(data).hexdigest() != f["sha256"]:
        raise HTTPException(409, "This file has changed since it was uploaded, so it is not shown")
    conn.execute("insert into wg.audit_log(actor, action, entity, entity_id, detail) values (%s, 'file opened', %s, %s, %s)",
                 (user.username, entity, str(entity_id), Jsonb({"filename": f["filename"]})))
    safe = "".join(c for c in f["filename"] if c.isascii() and (c.isalnum() or c in "._- ")) or "evidence"
    return Response(data, media_type=f["content_type"],
                    headers={"Content-Disposition": f'inline; filename="{safe}"', "Cache-Control": "private, no-store",
                             "X-Content-Type-Options": "nosniff"})


@router.post("/incidents/{incident_id}/evidence/file", status_code=201)
async def evidence_file(incident_id: str, request: Request,
                        description: str = Query(min_length=3, max_length=2000),
                        filename: str = Query(min_length=1, max_length=200),
                        kind: str = Query("photo", pattern="^(photo|document|reading)$"),
                        user: User = Depends(active_user), repo: IncidentRepo = Depends(get_incident_repo)) -> dict:
    """Upload a photo or PDF as evidence. The request body is the file itself."""
    file = await read_upload(request, filename)
    cur = repo.get(incident_id)
    if cur is None:
        raise HTTPException(404, "Incident not found")
    _allow(user, "evidence", cur)
    try:
        return repo.add_evidence(incident_id, user.username, kind, description.strip(), None, file=file)
    except WorkflowError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/evidence/{evidence_id}/file")
def evidence_download(evidence_id: int, user: User = Depends(active_user), repo: IncidentRepo = Depends(get_incident_repo)) -> Response:
    f = repo.evidence_file(evidence_id)
    if f is None:
        raise HTTPException(404, "File not found")
    return file_response(repo.conn, f, user, "evidence", evidence_id)


# ---------------------------------------------------------------- work orders
class NewWorkOrder(BaseModel):
    task: str = Field(min_length=3, max_length=500)
    assigned_to: str | None = Field(default=None, max_length=80)
    due_at: datetime | None = None
    equipment_control: bool = False  # operates a pump, valve, dosing or power: needs a second person's approval


class EquipmentDecision(BaseModel):
    approve: bool
    note: str | None = Field(default=None, max_length=1000)


class FinishWorkOrder(BaseModel):
    status: str = Field(pattern="^(done|cancelled)$")
    note: str | None = Field(default=None, max_length=2000)


@router.post("/incidents/{incident_id}/work-orders", status_code=201)
def add_work_order(incident_id: str, body: NewWorkOrder, user: User = Depends(active_user),
                   repo: IncidentRepo = Depends(get_incident_repo)) -> dict:
    cur = repo.get(incident_id)
    if cur is None:
        raise HTTPException(404, "Incident not found")
    owner = (cur.get("assigned_to") or "").lower() == user.username.lower()
    if not (user.can("incident.assign") or (owner and user.can("incident.work"))):
        raise HTTPException(403, "Only an engineer or the incident owner can add work orders")
    if body.assigned_to and not user.can("incident.assign") and body.assigned_to.lower() != user.username.lower():
        raise HTTPException(403, "Only an engineer can give work to someone else")
    try:
        return repo.add_work_order(incident_id, user.username, body.task.strip(),
                                   _check_assignee(repo, body.assigned_to), body.due_at, body.equipment_control)
    except WorkflowError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.post("/work-orders/{wo_id}/approval")
def decide_equipment(wo_id: str, body: EquipmentDecision, user: User = Depends(active_user),
                     repo: IncidentRepo = Depends(get_incident_repo)) -> dict:
    """Authorise or refuse physical equipment work. WaterGrid itself never operates anything."""
    if not user.can("equipment.authorize"):
        raise HTTPException(403, f"Your role ({user.role_name}) cannot authorise equipment work")
    try:
        row = repo.decide_equipment(wo_id, user.username, body.approve, (body.note or "").strip() or None)
    except WorkflowError as exc:
        raise HTTPException(409, str(exc)) from exc
    if row is None:
        raise HTTPException(404, "Work order not found")
    return row


@router.post("/work-orders/{wo_id}/finish")
def finish_work_order(wo_id: str, body: FinishWorkOrder, user: User = Depends(active_user),
                      repo: IncidentRepo = Depends(get_incident_repo)) -> dict:
    wo = repo.work_order(wo_id)
    if wo is None:
        raise HTTPException(404, "Work order not found")
    me = user.username.lower()
    if body.status == "cancelled":
        if not user.can("incident.assign"):
            raise HTTPException(403, "Only an engineer can cancel a work order")
    elif not (user.can("incident.assign") or (user.can("incident.work") and me in
              ((wo["assigned_to"] or "").lower(), (wo["incident_owner"] or "").lower()))):
        raise HTTPException(403, "Only the person doing this work order can mark it done")
    try:
        return repo.finish_work_order(wo_id, user.username, body.status, (body.note or "").strip() or None)
    except WorkflowError as exc:
        raise HTTPException(409, str(exc)) from exc
