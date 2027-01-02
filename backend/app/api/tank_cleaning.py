"""/api/v1/maintenance/cleaning. Anyone signed in reads; incident.assign sets the schedule."""

from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from ..services.auth import User
from ..services.maintenance import MaintenanceError
from ..services.tank_cleaning import CleaningError, CleaningRepo
from .deps import active_user, require, tenant_conn

router = APIRouter(prefix="/cleaning", tags=["tank cleaning"], dependencies=[Depends(active_user)])


def get_repo(request: Request):
    with tenant_conn(request) as conn:
        yield CleaningRepo(conn)


class Plan(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    interval_days: int = Field(ge=1, le=186)
    assigned_to: str = Field(min_length=2, max_length=60)
    next_due: date
    rule_reference: str = Field(min_length=3, max_length=200)
    months: int = Field(6, ge=1, le=6)


@router.get("/{site}")
def overview(site: str, user: User = Depends(active_user), repo: CleaningRepo = Depends(get_repo)) -> dict:
    try:
        return {**repo.overview(site), "can": {"configure": user.can("incident.assign"), "work": user.can("incident.work")}}
    except CleaningError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.put("/{site}")
def configure(site: str, body: Plan, user: User = Depends(require("incident.assign")), repo: CleaningRepo = Depends(get_repo)):
    try:
        repo.configure(user.username, site, **body.model_dump())
    except (CleaningError, MaintenanceError, LookupError, ValueError) as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"ok": True}
