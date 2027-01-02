"""Spare parts API, mounted under /api/v1/maintenance by maintenance.py."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from ..services.agents import AgentError
from ..services.auth import User
from ..services.sop import SopError, read_pages
from ..services.spares import COLUMNS, SpareError, SpareRepo, pdf_rows, read_table, workbook
from .deps import active_user, require, tenant_conn
from .incidents import read_upload
from .sop import _caller

router = APIRouter(prefix="/spares", dependencies=[Depends(active_user)])


def get_repo(request: Request):
    with tenant_conn(request) as conn:
        yield SpareRepo(conn)


class Body(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, allow_inf_nan=False)


class Part(Body):
    scheme_id: UUID | None = None
    name: str = Field(min_length=2, max_length=150)
    category: str = Field(min_length=2, max_length=80)
    unit: str = Field(min_length=1, max_length=20)
    location: str = Field(min_length=2, max_length=150)
    compatible: str | None = Field(None, max_length=300)
    min_stock: float = Field(0, ge=0, le=1e9)
    quantity: float = Field(0, ge=0, le=1e9)
    active: bool = True
    devices: list[str] = []


class Stock(Body):
    kind: Literal["received", "adjustment"]
    quantity: float = Field(ge=-1e9, le=1e9)
    note: str = Field(min_length=3, max_length=300)
    key: str = Field(min_length=8, max_length=60)


class Ask(Body):
    part_id: UUID
    quantity: float = Field(gt=0, le=1e9)
    purpose: Literal["work_order", "preventive", "incident", "replacement", "chlorination", "other"]
    link_type: Literal["incident", "schedule", "device", "unit"] | None = None
    link: str | None = Field(None, max_length=60)
    note: str = Field(min_length=3, max_length=500)


class Decision(Body):
    approve: bool
    note: str | None = Field(None, max_length=300)


class Issue(Body):
    received_by: str = Field(min_length=2, max_length=100)


class Return(Body):
    quantity: float = Field(gt=0, le=1e9)
    note: str = Field(min_length=3, max_length=300)
    key: str = Field(min_length=8, max_length=60)


class Rows(Body):
    scheme_id: UUID
    rows: list[dict] = Field(min_length=1, max_length=2000)


def _run(repo, fn, *args):
    try:
        with repo.conn.transaction():
            out = fn(*args)
        repo.conn.commit()
        return out
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except (SpareError, SopError) as exc:
        raise HTTPException(409, str(exc)) from exc
    except AgentError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get("")
def inventory(user: User = Depends(active_user), repo: SpareRepo = Depends(get_repo)) -> dict:
    return {"parts": repo.parts(), "requests": repo.requests(), "history": repo.transactions(), "options": repo.options(),
            "can": {p: user.can(f"spare.{p}") for p in ("request", "manage", "approve")}, "ai": _caller() is not None,
            "me": user.username}


@router.get("/context")
def context(incident: str | None = None, schedule: str | None = None, device: str | None = None, site: str | None = None,
            sop: str | None = None, repo: SpareRepo = Depends(get_repo)) -> dict:
    return repo.context(incident, schedule, device, site, sop)


@router.get("/planned")
def planned(repo: SpareRepo = Depends(get_repo)) -> list[dict]:
    return repo.planned()


@router.get("/availability")
def availability(repo: SpareRepo = Depends(get_repo)) -> dict:
    return repo.availability()


def _xlsx(rows, columns, name):
    return Response(workbook(rows, columns), media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename={name}.xlsx"})


@router.get("/template")
def template() -> Response:
    return _xlsx([], COLUMNS, "spare-parts-template")


@router.get("/export/{kind}")
def export(kind: Literal["inventory", "usage", "low-stock"], repo: SpareRepo = Depends(get_repo)) -> Response:
    rows = repo.report(kind)
    return _xlsx(rows, list(rows[0]) if rows else ["No records"], f"spares-{kind}")


@router.post("/import/preview")
async def preview(request: Request, scheme_id: UUID, filename: str = Query(min_length=1, max_length=200),
                  user: User = Depends(require("spare.manage")), repo: SpareRepo = Depends(get_repo)):
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > 8 * 1024 * 1024:
            raise HTTPException(413, "The file is larger than 8 MB")
    if filename.lower().endswith(".pdf"):
        call = _caller()
        if call is None:
            raise HTTPException(503, "AI is not configured; use Excel or CSV")
        rows = _run(repo, lambda: pdf_rows(read_pages(bytes(data)), call))
    else:
        rows = _run(repo, read_table, bytes(data), filename)
    return _run(repo, repo.preview, str(scheme_id), rows)


@router.post("/import", status_code=201)
def commit(body: Rows, user: User = Depends(require("spare.manage")), repo: SpareRepo = Depends(get_repo)):
    return {"added": _run(repo, repo.commit, user.username, str(body.scheme_id), body.rows)}


@router.post("/parts", status_code=201)
def add(body: Part, user: User = Depends(require("spare.manage")), repo: SpareRepo = Depends(get_repo)):
    return {"id": _run(repo, repo.save_part, user.username, None, body.model_dump(mode="json"))}


@router.put("/parts/{part_id}")
def edit(part_id: UUID, body: Part, user: User = Depends(require("spare.manage")), repo: SpareRepo = Depends(get_repo)):
    _run(repo, repo.save_part, user.username, str(part_id), body.model_dump(mode="json"))
    return {"ok": True}


@router.post("/parts/{part_id}/stock")
def stock(part_id: UUID, body: Stock, user: User = Depends(require("spare.manage")), repo: SpareRepo = Depends(get_repo)):
    _run(repo, repo.stock, user.username, str(part_id), body.kind, body.quantity, body.note, body.key)
    return {"ok": True}


@router.post("/requests", status_code=201)
def ask(body: Ask, user: User = Depends(require("spare.request")), repo: SpareRepo = Depends(get_repo)):
    return {"ref": _run(repo, repo.request, user.username, body.model_dump(mode="json"))}


@router.post("/requests/{request_id}/decision")
def decide(request_id: UUID, body: Decision, user: User = Depends(require("spare.approve")), repo: SpareRepo = Depends(get_repo)):
    _run(repo, repo.decide, user.username, str(request_id), body.approve, body.note)
    return {"ok": True}


@router.post("/requests/{request_id}/issue")
def issue(request_id: UUID, body: Issue, user: User = Depends(require("spare.manage")), repo: SpareRepo = Depends(get_repo)):
    _run(repo, repo.issue, user.username, str(request_id), body.received_by)
    return {"ok": True}


@router.post("/requests/{request_id}/return")
def give_back(request_id: UUID, body: Return, user: User = Depends(require("spare.manage")), repo: SpareRepo = Depends(get_repo)):
    _run(repo, repo.give_back, user.username, str(request_id), body.quantity, body.note, body.key)
    return {"ok": True}
