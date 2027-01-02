"""RSFP inspection API, mounted under /api/v1/maintenance by maintenance.py."""

from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from ..services.auth import User
from ..services.incident_repo import WorkflowError
from ..services.maintenance import MaintenanceError
from ..services.rsfp import RsfpError, RsfpRepo
from .deps import active_user, require, tenant_conn

router = APIRouter(prefix="/rsfp", dependencies=[Depends(active_user)])


def get_repo(request: Request):
    with tenant_conn(request) as conn:
        yield RsfpRepo(conn)


class Body(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


class Item(Body):
    name: str = Field(min_length=2, max_length=100)
    category: Literal["pump", "motor", "valve", "lubrication", "filter_media", "under_drain", "gallery", "hygiene", "mechanical", "electrical"]
    sop_family: UUID
    device: str | None = None
    filter_id: UUID | None = None
    schedule_id: UUID | None = None
    interval_days: int | None = Field(None, ge=1, le=3650)
    next_due: date | None = None


class Point(Body):
    task_id: str
    result: Literal["normal", "defect", "not_inspected", "not_applicable"]
    note: str | None = Field(None, max_length=1000)
    severity: Literal["low", "medium", "high", "critical"] | None = None
    assignee: str | None = None


class Inspection(Body):
    sop_id: str
    results: list[Point] = Field(min_length=1, max_length=500)


def _run(repo, fn, *args):
    try:
        with repo.conn.transaction():
            out = fn(*args)
        repo.conn.commit()
        return out
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except (RsfpError, MaintenanceError, WorkflowError) as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/{site}")
def overview(site: str, user: User = Depends(active_user), repo: RsfpRepo = Depends(get_repo)) -> dict:
    can = {"setup": user.can("incident.assign"), "record": user.can("incident.work"), "review": user.can("incident.approve")}
    return {**repo.overview(site), "options": repo.options(site), "can": can, "me": user.username}


@router.post("/{site}/items", status_code=201)
def add_item(site: str, body: Item, user: User = Depends(require("incident.assign")), repo: RsfpRepo = Depends(get_repo)):
    data = {**body.model_dump(), "sop_family": str(body.sop_family), "filter_id": body.filter_id and str(body.filter_id),
            "schedule_id": body.schedule_id and str(body.schedule_id)}
    return {"id": _run(repo, repo.add_item, user.username, site, data)}


@router.get("/items/{item_id}/form")
def form(item_id: UUID, repo: RsfpRepo = Depends(get_repo)) -> dict:
    return _run(repo, repo.form, str(item_id))


@router.post("/items/{item_id}/inspections", status_code=201)
def inspect(item_id: UUID, body: Inspection, user: User = Depends(require("incident.work")), repo: RsfpRepo = Depends(get_repo)):
    return _run(repo, repo.inspect, user.username, str(item_id), body.sop_id, [p.model_dump() for p in body.results], user.can("incident.assign"))
