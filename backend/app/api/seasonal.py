"""Seasonal assessment API, mounted under /api/v1/sources by sources.py."""

from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..services.auth import User
from ..services.seasonal import SeasonalRepo
from ..services.source_automation import AutoRepo
from ..services.source_risk import SourceError, SourceRepo
from ..services.water_comparison import ComparisonRepo
from .deps import get_source_repo, require
from .incidents import read_upload

router = APIRouter()


def get_repo(repo: SourceRepo = Depends(get_source_repo)) -> SeasonalRepo:
    return SeasonalRepo(repo.conn)


class Body(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, allow_inf_nan=False)


class Schedule(Body):
    season: Literal["pre_monsoon", "post_monsoon"]
    window_start: date
    window_end: date
    due_date: date

    @model_validator(mode="after")
    def order(self):
        if not self.window_start <= self.window_end <= self.due_date:
            raise ValueError("Dates must be in order: window start, window end, due date")
        return self


class Mapping(Body):
    tag_id: UUID
    basis: Literal["height", "depth"]
    note: str = Field("Confirmed from the suggested sensors", min_length=10, max_length=500)


class Review(Body):
    approve: bool
    note: str | None = Field(None, max_length=500)
    official_level: float | None = None
    official_mld: float | None = Field(None, ge=0)
    official_ref: str | None = Field(None, max_length=300)


def _run(fn, *args):
    try:
        return fn(*args)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except SourceError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/{source_id}/seasonal")
def overview(source_id: UUID, repo: SeasonalRepo = Depends(get_repo)) -> dict:
    return _run(repo.overview, str(source_id))


@router.get("/{source_id}/seasonal/quality")
def quality(source_id: UUID, repo: SeasonalRepo = Depends(get_repo)) -> dict:
    return _run(ComparisonRepo(repo.conn).quality, str(source_id))


@router.post("/{source_id}/seasonal", status_code=201)
def schedule(source_id: UUID, body: Schedule, user: User = Depends(require("source.assess")), repo: SeasonalRepo = Depends(get_repo)):
    return _run(repo.schedule, user.username, str(source_id), body.model_dump())


@router.post("/{source_id}/sensor")
def map_sensor(source_id: UUID, body: Mapping, user: User = Depends(require("source.approve")), repo: SeasonalRepo = Depends(get_repo)):
    done = _run(repo.map_sensor, user.username, str(source_id), body.model_dump(mode="json"))
    AutoRepo(repo.conn).refresh(str(source_id))
    return done


@router.post("/seasonal/{seasonal_id}/readings")
async def submit(seasonal_id: UUID, request: Request,
                 observations: str = Query(min_length=3, max_length=1000),
                 measured_on: date | None = None, level: float | None = Query(None, allow_inf_nan=False),
                 level_unit: str | None = Query(None, max_length=10), level_basis: Literal["height", "depth"] | None = None,
                 availability_mld: float | None = Query(None, ge=0, allow_inf_nan=False),
                 availability_ref: str | None = Query(None, max_length=300), filename: str | None = Query(None, max_length=200),
                 user: User = Depends(require("source.assess")), repo: SeasonalRepo = Depends(get_repo)):
    """The request body is the evidence file; it is empty when a sensor reading is submitted without one."""
    file = await read_upload(request, filename) if filename else None
    values = {"observations": observations.strip(), "measured_on": measured_on, "level": level, "level_unit": level_unit,
              "level_basis": level_basis, "availability_mld": availability_mld, "availability_ref": availability_ref}
    return _run(repo.submit, user.username, str(seasonal_id), values, file)


@router.post("/seasonal/{seasonal_id}/review")
def review(seasonal_id: UUID, body: Review, user: User = Depends(require("source.approve")), repo: SeasonalRepo = Depends(get_repo)):
    done = _run(repo.decide, user.username, str(seasonal_id), body.model_dump())
    AutoRepo(repo.conn).refresh_for("source_seasonal", str(seasonal_id))
    return done
