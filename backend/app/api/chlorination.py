"""Chlorination control evidence API, mounted under /api/v1 by quality.py."""

from datetime import date, datetime, timedelta, timezone
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from ..services.auth import User
from ..services.chlorination import ChlorinationError, ChlorinationRepo
from .deps import active_user, require, tenant_conn

router = APIRouter(prefix="/chlorination")


def get_repo(request: Request):
    with tenant_conn(request) as conn:
        yield ChlorinationRepo(conn)


class Body(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, allow_inf_nan=False)


class Unit(Body):
    name: str = Field(min_length=2, max_length=100)
    serial_no: str | None = Field(None, max_length=80)
    installation_ref: str = Field(min_length=3, max_length=200)
    installed_on: date
    schedule_id: UUID | None = None
    frc_interval_hours: int | None = Field(None, gt=0, le=8760)
    frc_interval_ref: str | None = Field(None, max_length=200)


class Sop(Body):
    title: str = Field(min_length=3, max_length=200)
    reference: str = Field(min_length=3, max_length=200)


class Record(Body):
    kind: Literal["function_check", "dosing", "corrective"]
    happened_at: AwareDatetime
    note: str = Field(min_length=3, max_length=1000)
    unit_id: UUID | None = None
    working: bool | None = None
    quantity: float | None = Field(None, gt=0)
    quantity_unit: str | None = Field(None, max_length=20)
    chemical: str | None = Field(None, max_length=100)
    sop_id: UUID | None = None
    incident_ref: str | None = Field(None, max_length=30)


def _run(repo, fn, *args):
    try:
        out = fn(*args)
        repo.conn.commit()
        return out
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ChlorinationError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/{site}")
def overview(site: str, user: User = Depends(active_user), repo: ChlorinationRepo = Depends(get_repo)) -> dict:
    data = _run(repo, repo.overview, site)
    return {**data, "can": {"record": user.can("chlorination.record"), "approve": user.can("chlorination.approve")}}


@router.get("/{site}/trend")
def trend(site: str, view: Literal["hourly", "daily", "monthly"] = "hourly", start: date | None = None,
          end: date | None = None, user: User = Depends(active_user), repo: ChlorinationRepo = Depends(get_repo)) -> dict:
    return _run(repo, repo.trend, site, view, start, end)


@router.post("/{site}/units", status_code=201)
def unit(site: str, body: Unit, user: User = Depends(require("chlorination.approve")), repo: ChlorinationRepo = Depends(get_repo)):
    _run(repo, repo.add_unit, user.username, site, body.model_dump())
    return {"ok": True}


@router.post("/{site}/sops", status_code=201)
def sop(site: str, body: Sop, user: User = Depends(require("chlorination.approve")), repo: ChlorinationRepo = Depends(get_repo)):
    _run(repo, repo.add_sop, user.username, site, body.title, body.reference)
    return {"ok": True}


@router.post("/approve/{what}/{item_id}")
def approve(what: Literal["unit", "sop", "check"], item_id: UUID, user: User = Depends(require("chlorination.approve")),
            repo: ChlorinationRepo = Depends(get_repo)):
    _run(repo, repo.approve, user.username, what, str(item_id))
    return {"ok": True}


@router.post("/{site}/records", status_code=201)
def record(site: str, body: Record, user: User = Depends(require("chlorination.record")), repo: ChlorinationRepo = Depends(get_repo)):
    if body.happened_at > datetime.now(timezone.utc) + timedelta(minutes=5):
        raise HTTPException(422, "The time cannot be in the future")
    _run(repo, repo.record, user.username, site, body.model_dump())
    return {"ok": True}


@router.post("/{site}/incidents/{issue}")
def incident(site: str, issue: Literal["equipment", "reading", "maintenance", "frc", "retest"],
             user: User = Depends(require("chlorination.record")), repo: ChlorinationRepo = Depends(get_repo)):
    return {"ref": _run(repo, repo.raise_incident, user.username, site, issue)}
