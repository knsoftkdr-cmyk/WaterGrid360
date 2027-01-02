"""SOP library API, mounted under /api/v1 by maintenance.py."""

from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from ..config import get_settings
from ..services.agents import AgentError
from ..services.ai_gateway import gateway_caller
from ..services.auth import User
from ..services.maintenance import MaintenanceError, MaintenanceRepo
from ..services.sop import SopError, SopRepo
from .deps import active_user, require, tenant_conn
from .incidents import read_upload

router = APIRouter(prefix="/sops", dependencies=[Depends(active_user)])


def get_repo(request: Request):
    with tenant_conn(request) as conn:
        yield SopRepo(conn)


def _caller():
    s = get_settings()
    return gateway_caller(s.gemini_api_key.strip(), s.gemini_model, timeout=90) if s.gemini_api_key.strip() else None


class Body(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


Purpose = Literal["installation", "routine_inspection", "preventive_maintenance", "corrective_maintenance",
                  "operation", "storage_preservation", "safety_procedures", "complete_manual"]


class Extract(Body):
    purpose: Purpose | None = None
    replace: bool = False


class Task(Body):
    kind: Literal["task", "inspection", "safety"] = "task"
    text: str = Field(min_length=3, max_length=1000)
    frequency: str | None = Field(None, max_length=200)
    page: int | None = Field(None, ge=1, le=5000)


class Order(Body):
    ids: list[UUID] = Field(max_length=2000)


class Move(Body):
    note: str | None = Field(None, max_length=500)


class Link(Body):
    kind: Literal["schedule", "incident", "device"]
    target: str = Field(min_length=1, max_length=60)


class Sheet(Body):
    sop_id: str
    done: list[str] = Field(max_length=2000)
    acknowledged: bool
    note: str | None = Field(None, max_length=1000)


class Work(Body):
    due_on: date
    performed_on: date
    outcome: Literal["completed", "partial", "not_possible"]
    notes: str = Field(min_length=10, max_length=2000)
    checklists: list[Sheet]


class Sheets(Body):
    checklists: list[Sheet]


def _run(repo, fn, *args, **kw):
    try:
        out = fn(*args, **kw)
        repo.conn.commit()
        return out
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except (SopError, MaintenanceError) as exc:
        raise HTTPException(409, str(exc)) from exc
    except AgentError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get("")
def library(user: User = Depends(active_user), repo: SopRepo = Depends(get_repo)) -> dict:
    manage, approve = user.can("sop.manage"), user.can("sop.approve")
    return {"sops": repo.documents(not (manage or approve)), "can": {"manage": manage, "approve": approve},
            "ai": _caller() is not None, **(repo.options() if manage else {})}


@router.get("/applicable")
def applicable(schedule: str | None = None, incident: str | None = None, repo: SopRepo = Depends(get_repo)) -> list[dict]:
    return repo.applicable(schedule, incident) if schedule or incident else []


@router.post("", status_code=201)
async def upload(request: Request, filename: str = Query(min_length=1, max_length=200),
                 title: str = Query(min_length=3, max_length=200), equipment: str = Query(min_length=2, max_length=200),
                 effective_date: date = Query(), purpose: Purpose = "complete_manual", scheme_id: UUID | None = None, previous_id: UUID | None = None,
                 user: User = Depends(require("sop.manage")), repo: SopRepo = Depends(get_repo)):
    file = await read_upload(request, filename)
    if file["content_type"] != "application/pdf":
        raise HTTPException(415, "Upload a PDF")
    meta = {"title": title.strip(), "equipment": equipment.strip(), "effective_date": effective_date, "purpose": purpose,
            "scheme_id": scheme_id and str(scheme_id), "previous_id": previous_id and str(previous_id)}
    return {"id": _run(repo, repo.upload, user.username, meta, file)}


@router.get("/{sop_id}")
def detail(sop_id: UUID, user: User = Depends(active_user), repo: SopRepo = Depends(get_repo)) -> dict:
    d = _run(repo, repo.detail, str(sop_id))
    if d["status"] in ("draft", "submitted") and not (user.can("sop.manage") or user.can("sop.approve")):
        raise HTTPException(404, "SOP not found")
    return d


@router.get("/{sop_id}/file")
def original(sop_id: UUID, repo: SopRepo = Depends(get_repo)) -> Response:
    f = repo.conn.execute("select f.data from wg.sop_document d join wg.sop_file f on f.id = d.file_id where d.id = %s",
                          (str(sop_id),)).fetchone()
    if not f:
        raise HTTPException(404, "SOP not found")
    return Response(bytes(f["data"]), media_type="application/pdf",
                    headers={"Content-Disposition": "inline; filename=sop.pdf", "X-Content-Type-Options": "nosniff"})


@router.get("/{sop_id}/pages/{page}")
def page_text(sop_id: UUID, page: int, repo: SopRepo = Depends(get_repo)) -> dict:
    row = repo.conn.execute("select f.pages ->> %s as text from wg.sop_document d join wg.sop_file f on f.id = d.file_id where d.id = %s",
                            (page - 1, str(sop_id))).fetchone()
    if not row or row["text"] is None:
        raise HTTPException(404, "Page not found")
    return row


@router.post("/{sop_id}/extract")
def run_extraction(sop_id: UUID, body: Extract | None = None, user: User = Depends(require("sop.manage")), repo: SopRepo = Depends(get_repo)):
    call = _caller()
    if call is None:
        raise HTTPException(503, "AI is not configured. Add the tasks by hand")
    _run(repo, repo.extract, user.username, str(sop_id), call, body and body.purpose, bool(body and body.replace))
    return {"ok": True}


@router.post("/{sop_id}/tasks", status_code=201)
def add_task(sop_id: UUID, body: Task, user: User = Depends(require("sop.manage")), repo: SopRepo = Depends(get_repo)):
    _run(repo, repo.save_task, user.username, str(sop_id), None, body.model_dump())
    return {"ok": True}


@router.put("/{sop_id}/tasks/{task_id}")
def edit_task(sop_id: UUID, task_id: UUID, body: Task, user: User = Depends(require("sop.manage")), repo: SopRepo = Depends(get_repo)):
    _run(repo, repo.save_task, user.username, str(sop_id), str(task_id), body.model_dump())
    return {"ok": True}


@router.delete("/{sop_id}/tasks/{task_id}")
def delete_task(sop_id: UUID, task_id: UUID, user: User = Depends(require("sop.manage")), repo: SopRepo = Depends(get_repo)):
    _run(repo, repo.delete_task, user.username, str(sop_id), str(task_id))
    return {"ok": True}


@router.post("/{sop_id}/order")
def order(sop_id: UUID, body: Order, user: User = Depends(require("sop.manage")), repo: SopRepo = Depends(get_repo)):
    _run(repo, repo.reorder, user.username, str(sop_id), [str(i) for i in body.ids])
    return {"ok": True}


@router.post("/{sop_id}/submit")
def submit(sop_id: UUID, user: User = Depends(require("sop.manage")), repo: SopRepo = Depends(get_repo)):
    _run(repo, repo.move, user.username, str(sop_id), "submit", None)
    return {"ok": True}


@router.post("/{sop_id}/decision/{action}")
def decide(sop_id: UUID, action: Literal["approve", "return"], body: Move, user: User = Depends(require("sop.approve")),
           repo: SopRepo = Depends(get_repo)):
    _run(repo, repo.move, user.username, str(sop_id), action, body.note)
    return {"ok": True}


@router.post("/{sop_id}/revise", status_code=201)
def revise(sop_id: UUID, user: User = Depends(require("sop.manage")), repo: SopRepo = Depends(get_repo)):
    return {"id": _run(repo, repo.revise, user.username, str(sop_id))}


@router.post("/{sop_id}/links", status_code=201)
def link(sop_id: UUID, body: Link, user: User = Depends(require("sop.manage")), repo: SopRepo = Depends(get_repo)):
    _run(repo, repo.link, user.username, str(sop_id), body.kind, body.target)
    return {"ok": True}


@router.delete("/{sop_id}/links/{link_id}")
def unlink(sop_id: UUID, link_id: UUID, user: User = Depends(require("sop.manage")), repo: SopRepo = Depends(get_repo)):
    _run(repo, repo.unlink, user.username, str(sop_id), str(link_id))
    return {"ok": True}


@router.post("/maintenance/{schedule_id}", status_code=201)
def complete_with_checklist(schedule_id: UUID, body: Work, user: User = Depends(require("incident.work")),
                            repo: SopRepo = Depends(get_repo)):
    """The service record and its checklist are saved together, or not at all."""
    maintenance = MaintenanceRepo(repo.conn)
    owner = (_run(repo, maintenance.get, str(schedule_id)) or {}).get("assigned_to") or ""
    if owner and owner.lower() != user.username.lower() and not user.can("incident.assign"):
        raise HTTPException(403, "Only the assigned person or an engineer can record this work")

    def save():
        with repo.conn.transaction():
            done = maintenance.complete(str(schedule_id), user.username, due_on=body.due_on,
                                                        performed_on=body.performed_on, outcome=body.outcome, notes=body.notes)
            if done is None:
                raise LookupError("Schedule not found")
            repo.execute(user.username, [c.model_dump() for c in body.checklists], repo.applicable(str(schedule_id)),
                         body.outcome == "completed", record_ref=done["record_ref"])
            return {"record_ref": done["record_ref"]}

    return _run(repo, save)


@router.post("/work-orders/{ref}", status_code=201)
def work_order(ref: str, body: Sheets, user: User = Depends(require("incident.work")), repo: SopRepo = Depends(get_repo)):
    def save():
        sheets = [c.model_dump() for c in body.checklists]
        chosen = [s for s in repo.applicable(incident=ref) if s["id"] in {c["sop_id"] for c in sheets}]
        if not chosen:
            raise SopError("No approved checklist applies")
        repo.execute(user.username, sheets, chosen, False, incident=ref)

    _run(repo, save)
    return {"ok": True}
