"""/api/v1/maintenance/filters. Signed-in users read; incident.assign sets filters up; incident.work records;
incident.approve reviews."""

import base64
import binascii
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from ..services.auth import User
from ..services.filters import FilterError, FilterRepo
from .deps import active_user, require, tenant_conn

router = APIRouter(prefix="/filters", tags=["sand filters"], dependencies=[Depends(active_user)])
MAGIC = {b"%PDF-": "application/pdf", b"\xff\xd8\xff": "image/jpeg", b"\x89PNG\r\n": "image/png"}
MAX_FILE = 5 * 1024 * 1024


def get_repo(request: Request):
    with tenant_conn(request) as conn:
        yield FilterRepo(conn)


class Body(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


class Filter(Body):
    site: str = Field(max_length=60)
    name: str = Field(min_length=2, max_length=60)
    sop_id: UUID
    limit_source: str = Field(min_length=3, max_length=200)
    head_loss_limit: float | None = Field(None, gt=0, lt=1e6)
    backwash_hours: int | None = Field(None, ge=1, le=720)
    inlet_valve: str | None = None
    outlet_valve: str | None = None
    level: str | None = None
    head_loss: str | None = None
    inlet_turbidity: str | None = None
    outlet_turbidity: str | None = None


class Check(Body):
    shift: str = Field(pattern="^(morning|afternoon|night)$")
    sand_bed: str = Field(pattern="^(good|attention)$")
    media: str = Field(pattern="^(good|attention)$")
    observations: str | None = Field(None, max_length=1000)
    done_tasks: list[str] = Field(max_length=500)


class Backwash(Body):
    started_at: AwareDatetime
    ended_at: AwareDatetime
    observations: str = Field(min_length=3, max_length=1000)
    evidence: str | None = Field(None, max_length=MAX_FILE * 4 // 3 + 8)


class Review(Body):
    approve: bool
    note: str | None = Field(None, max_length=500)


def _run(fn, *args):
    try:
        return fn(*args)
    except FilterError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


def _me(user: User) -> dict:
    return {"configure": user.can("incident.assign"), "record": user.can("incident.work"), "review": user.can("incident.approve"),
            "name": user.username}


@router.get("")
def overview(site: str, user: User = Depends(active_user), repo: FilterRepo = Depends(get_repo)) -> dict:
    return {**repo.overview(site), "can": _me(user)}


@router.post("", status_code=201)
def add(body: Filter, user: User = Depends(require("incident.assign")), repo: FilterRepo = Depends(get_repo)):
    return {"id": _run(repo.save_filter, user.username, None, {**body.model_dump(), "sop_id": str(body.sop_id)})}


@router.put("/{filter_id}")
def edit(filter_id: UUID, body: Filter, user: User = Depends(require("incident.assign")), repo: FilterRepo = Depends(get_repo)):
    return {"id": _run(repo.save_filter, user.username, str(filter_id), {**body.model_dump(), "sop_id": str(body.sop_id)})}


@router.get("/{filter_id}/trend")
def trend(filter_id: UUID, hours: int = Query(24, ge=1, le=2160), repo: FilterRepo = Depends(get_repo)) -> list[dict]:
    return _run(repo.trend, str(filter_id), hours)


@router.post("/{filter_id}/checks", status_code=201)
def check(filter_id: UUID, body: Check, user: User = Depends(require("incident.work")), repo: FilterRepo = Depends(get_repo)):
    _run(repo.check, user.username, str(filter_id), body.model_dump())
    return {"ok": True}


@router.post("/{filter_id}/backwashes", status_code=201)
def backwash(filter_id: UUID, body: Backwash, user: User = Depends(require("incident.work")),
             repo: FilterRepo = Depends(get_repo)):
    evidence = None
    if body.evidence:
        try:
            data = base64.b64decode(body.evidence, validate=True)
        except binascii.Error as exc:
            raise HTTPException(422, "The evidence file could not be read") from exc
        kind = next((t for m, t in MAGIC.items() if data.startswith(m)), None)
        if not kind or len(data) > MAX_FILE:
            raise HTTPException(415, "Attach a PDF, JPEG or PNG of at most 5 MB")
        evidence = (kind, data)
    return {"ref": _run(repo.backwash, user.username, str(filter_id), body.started_at, body.ended_at, body.observations, evidence)}


@router.post("/backwashes/{ref}/review")
def review(ref: str, body: Review, user: User = Depends(require("incident.approve")), repo: FilterRepo = Depends(get_repo)):
    _run(repo.review, user.username, ref, body.approve, body.note or None)
    return {"ok": True}


@router.get("/backwashes/{ref}/evidence")
def evidence(ref: str, repo: FilterRepo = Depends(get_repo)) -> Response:
    row = repo.conn.execute("select evidence, evidence_type from wg.filter_backwash where ref = %s", (ref,)).fetchone()
    if not row or not row["evidence"]:
        raise HTTPException(404, "No evidence attached")
    return Response(bytes(row["evidence"]), media_type=row["evidence_type"], headers={
        "Content-Disposition": f'attachment; filename="{ref}.{row["evidence_type"].split("/")[1]}"', "X-Content-Type-Options": "nosniff"})
