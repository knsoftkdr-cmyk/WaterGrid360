"""/api/v1/maintenance/plan. Engineers (incident.assign) submit; officers (incident.approve) approve."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ..services.annual_plan import PlanError, PlanRepo
from ..services.auth import User
from ..services.maintenance import today_ist
from .deps import require, tenant_conn

router = APIRouter(prefix="/plan")


def get_repo(request: Request):
    with tenant_conn(request) as conn:
        yield PlanRepo(conn)


class Submit(BaseModel):
    year: int


class Review(BaseModel):
    decision: str = Field(pattern="^(approve|return)$")
    note: str | None = Field(default=None, max_length=500)


def _run(fn, *args):
    try:
        return fn(*args)
    except PlanError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


@router.get("")
def overview(year: int = Query(ge=2020, le=2100), repo: PlanRepo = Depends(get_repo)) -> dict:
    return repo.overview(year)


@router.post("/submit", status_code=201)
def submit(body: Submit, user: User = Depends(require("incident.assign")), repo: PlanRepo = Depends(get_repo)):
    if body.year not in (today_ist().year, today_ist().year + 1):
        raise HTTPException(422, "Only this year's or next year's plan can be submitted")
    _run(repo.submit, user.username, body.year)
    return {"ok": True}


@router.post("/{plan_id}/review")
def review(plan_id: UUID, body: Review, user: User = Depends(require("incident.approve")),
           repo: PlanRepo = Depends(get_repo)):
    _run(repo.review, str(plan_id), user.username, body.decision == "approve", (body.note or "").strip() or None)
    return {"ok": True}
