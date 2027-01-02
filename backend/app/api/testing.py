"""Water testing calendar under /api/v1/testing."""

from datetime import date, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ..services.auth import User
from ..services.testing_calendar import CalendarError, CalendarRepo
from .deps import require, tenant_conn

router = APIRouter(prefix="/testing", tags=["testing calendar"])


def get_repo(request: Request):
    with tenant_conn(request) as conn:
        yield CalendarRepo(conn)


class Target(BaseModel):
    site: str = Field(max_length=60)
    test_type: str = Field(pattern="^(laboratory|field)$")
    water_type: str = Field(pattern="^(treated|raw|source)$")
    frequency: str = Field(pattern="^(daily|weekly|monthly|quarterly|half_yearly|yearly)$")
    tests_per_period: int = Field(ge=1, le=100)
    priority: str = Field(pattern="^(high|medium|low)$")
    first_due: date
    reference: str = Field(min_length=3, max_length=200)


@router.get("/schedule")
def overview(test_type: str = Query(pattern="^(laboratory|field)$"), repo: CalendarRepo = Depends(get_repo)) -> dict:
    return repo.overview(test_type)


@router.post("/targets", status_code=201)
def add(body: Target, user: User = Depends(require("testing.plan")), repo: CalendarRepo = Depends(get_repo)):
    if not date.today() - timedelta(days=366) <= body.first_due <= date.today() + timedelta(days=731):
        raise HTTPException(422, "The first due date must be within the last year or the next two years")
    try:
        repo.add(user.username, {**body.model_dump(), "reference": body.reference.strip()})
    except CalendarError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    return {"ok": True}


@router.post("/targets/{target_id}/end")
def end(target_id: UUID, user: User = Depends(require("testing.plan")), repo: CalendarRepo = Depends(get_repo)):
    try:
        repo.end(user.username, str(target_id))
    except CalendarError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    return {"ok": True}
