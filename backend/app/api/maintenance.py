"""Preventive maintenance API. Anyone signed in can read. Planning needs incident.assign (engineer, admin);
recording work needs incident.work, and an assigned schedule only by that person or an engineer."""
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from ..config import get_settings
from ..services.agents import Agent, AgentError
from ..services.auth import User
from ..services.maintenance import InvalidAssignee, MaintenanceError, MaintenanceRepo
from ..services.maintenance_intelligence import advise, intelligence
from .agents import get_llm
from .deps import active_user, get_maintenance_repo, require
from ..services.rsfp import is_rsfp_schedule
from ..services.sop import SopRepo
from .incidents import read_upload

router = APIRouter(prefix="/api/v1/maintenance", tags=["maintenance"])


class Body(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


class Asset(Body):
    site_code: str | None = None
    device_code: str | None = None
    component: str | None = Field(default=None, max_length=80)
    title: str = Field(min_length=3, max_length=200)


class NewSchedule(Asset):
    instructions: str | None = Field(default=None, max_length=2000)
    interval_days: int = Field(ge=1, le=3650)
    next_due: date
    assigned_to: str | None = None
    priority: str = Field(default="medium", pattern="^(low|medium|high|critical)$")


class ScheduleChange(Body):
    component: str | None = Field(default=None, max_length=80)
    title: str | None = Field(default=None, min_length=3, max_length=200)
    instructions: str | None = Field(default=None, max_length=2000)
    interval_days: int | None = Field(default=None, ge=1, le=3650)
    next_due: date | None = None
    assigned_to: str | None = None
    active: bool | None = None
    priority: str | None = Field(default=None, pattern="^(low|medium|high|critical)$")


class Done(Body):
    performed_on: date
    outcome: str = Field(pattern="^(completed|partial|not_possible)$")
    notes: str = Field(min_length=10, max_length=2000)


class Completion(Done):
    due_on: date


class Unscheduled(Asset, Done):
    pass


def _run(fn):
    try:
        result = fn()
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except InvalidAssignee as exc:
        raise HTTPException(422, str(exc)) from exc
    except MaintenanceError as exc:
        raise HTTPException(409, str(exc)) from exc
    if result is None:
        raise HTTPException(404, "Schedule not found")
    return result


@router.get("/schedules")
def schedules(site: str | None = None, device: str | None = None,
              repo: MaintenanceRepo = Depends(get_maintenance_repo)) -> list[dict]:
    return repo.schedules(site, device)


@router.get("/history")
def history(site: str | None = None, device: str | None = None, review: str | None = None,
            repo: MaintenanceRepo = Depends(get_maintenance_repo)) -> list[dict]:
    return repo.history(site, device, review)


@router.get("/intelligence")
def device_intelligence(repo: MaintenanceRepo = Depends(get_maintenance_repo)) -> dict:
    return intelligence(repo.conn)


@router.post("/intelligence")
def ai_advice(user: User = Depends(require("incident.assign")), llm=Depends(get_llm),
              repo: MaintenanceRepo = Depends(get_maintenance_repo)) -> dict:
    call, model = llm
    try:
        return {"advised": advise(Agent(repo.conn, call, model, get_settings().data_mode), user.username)}
    except LookupError as exc:
        raise HTTPException(409, str(exc)) from exc
    except AgentError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.post("/schedules", status_code=201)
def create(body: NewSchedule, user: User = Depends(require("incident.assign")),
           repo: MaintenanceRepo = Depends(get_maintenance_repo)) -> dict:
    return _run(lambda: repo.create(user.username, **body.model_dump()))


@router.patch("/schedules/{schedule_id}")
def update(schedule_id: str, body: ScheduleChange, user: User = Depends(require("incident.assign")),
           repo: MaintenanceRepo = Depends(get_maintenance_repo)) -> dict:
    changes = body.model_dump(exclude_unset=True)
    for key in ("title", "interval_days", "next_due", "active", "priority"):
        if key in changes and changes[key] is None:
            raise HTTPException(422, f"{key} cannot be empty")
    return _run(lambda: repo.update(schedule_id, user.username, changes))


@router.post("/schedules/{schedule_id}/complete")
def complete(schedule_id: str, body: Completion, user: User = Depends(require("incident.work")),
             repo: MaintenanceRepo = Depends(get_maintenance_repo)) -> dict:
    cur = _run(lambda: repo.get(schedule_id))
    owner = (cur["assigned_to"] or "").lower()
    if owner and owner != user.username.lower() and not user.can("incident.assign"):
        raise HTTPException(403, "Only the assigned person or an engineer can record this work")
    if is_rsfp_schedule(repo.conn, schedule_id):
        raise HTTPException(409, "Record this under Water Treatment Plant, Filter Operations, Inspections & Defects")
    if SopRepo(repo.conn).applicable(schedule_id):
        raise HTTPException(409, "An approved SOP applies: complete its checklist with this work")
    return _run(lambda: repo.complete(schedule_id, user.username, **body.model_dump()))


@router.post("/records", status_code=201)
def record(body: Unscheduled, user: User = Depends(require("incident.work")),
           repo: MaintenanceRepo = Depends(get_maintenance_repo)) -> dict:
    return {"ref": _run(lambda: repo.record_unscheduled(user.username, **body.model_dump()))}


class Review(Body):
    approve: bool
    note: str | None = Field(default=None, max_length=1000)


@router.post("/records/{ref}/review")
def review(ref: str, body: Review, user: User = Depends(require("incident.approve")),
           repo: MaintenanceRepo = Depends(get_maintenance_repo)) -> dict:
    return _run(lambda: repo.review(ref, user.username, body.approve, body.note or None))


@router.post("/records/{ref}/files", status_code=201)
async def add_file(ref: str, request: Request, filename: str = Query(min_length=1, max_length=200),
                   user: User = Depends(require("incident.work")),
                   repo: MaintenanceRepo = Depends(get_maintenance_repo)) -> dict:
    file = await read_upload(request, filename)
    rec = repo.record(ref)
    if rec is None:
        raise HTTPException(404, "Record not found")
    if rec["performed_by"].lower() != user.username.lower() and not user.can("incident.assign"):
        raise HTTPException(403, "Only the person who did the work or an engineer can add files")
    if rec["review_status"] != "submitted":
        raise HTTPException(409, "Files can only be added while the work awaits review")
    _run(lambda: repo.add_file(rec["id"], user.username, file) or True)
    return {"filename": file["filename"]}


@router.get("/files/{file_id}")
def get_file(file_id: str, repo: MaintenanceRepo = Depends(get_maintenance_repo)) -> Response:
    f = repo.file(file_id)
    if f is None:
        raise HTTPException(404, "File not found")
    safe = "".join(c for c in f["filename"] if c.isascii() and (c.isalnum() or c in "._- ")) or "evidence"
    return Response(bytes(f["data"]), media_type=f["content_type"], headers={
        "Content-Disposition": f'attachment; filename="{safe}"', "X-Content-Type-Options": "nosniff"})


@router.get("/notifications")
def notifications(user: User = Depends(active_user),
                  repo: MaintenanceRepo = Depends(get_maintenance_repo)) -> list[dict]:
    return repo.notifications(user.username)


@router.post("/notifications/read")
def mark_read(user: User = Depends(active_user), repo: MaintenanceRepo = Depends(get_maintenance_repo)) -> dict:
    repo.mark_read(user.username)
    return {"ok": True}


from .annual_plan import router as annual_plan_router  # noqa: E402

router.include_router(annual_plan_router)


from .sop import router as sop_router  # noqa: E402

router.include_router(sop_router)


from .spares import router as spares_router  # noqa: E402

router.include_router(spares_router)

from .contracts import router as contracts_router  # noqa: E402

router.include_router(contracts_router)

from .contracts import router as contracts_router  # noqa: E402
from .filters import router as filters_router  # noqa: E402

router.include_router(contracts_router)
router.include_router(filters_router)


from .rsfp import router as rsfp_router  # noqa: E402

router.include_router(rsfp_router)


from .tank_cleaning import router as tank_cleaning_router  # noqa: E402

router.include_router(tank_cleaning_router)

from .dpr import router as dpr_router  # noqa: E402

router.include_router(dpr_router)
