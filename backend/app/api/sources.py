"""Source Risk Assessment API. Reading needs a sign-in; writing needs the source.* permissions (migration 0042)."""

from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..services.auth import User
from ..services.source_automation import AutoRepo
from ..services.source_risk import SourceError, SourceRepo
from .deps import get_source_repo, require
from .incidents import read_upload
from .seasonal import router as seasonal_router

router = APIRouter(prefix="/api/v1/sources", tags=["sources"])


class Body(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, allow_inf_nan=False)


class Source(Body):
    scheme_id: UUID
    site_id: UUID | None = None
    name: str = Field(min_length=2, max_length=150)
    source_type: Literal["river", "reservoir", "canal", "borewell", "open_well", "infiltration_well",
                         "summer_storage_tank", "intake", "other"]
    location: str = Field(min_length=2, max_length=300)


class Priority(Body):
    priority: str | None = Field(None, pattern="^P[1-9]$")
    reference: str | None = Field(None, max_length=200)


class Shortage(Body):
    started_on: date
    ended_on: date | None = None
    details: str = Field(min_length=3, max_length=1000)
    reference: str = Field(min_length=3, max_length=200)

    @model_validator(mode="after")
    def dates(self):
        if self.started_on > date.today() or (self.ended_on and not self.started_on <= self.ended_on <= date.today()):
            raise ValueError("Check the shortage dates")
        return self


class Assessment(Body):
    assessed_on: date
    normal_availability: float | None = Field(None, gt=0)
    lean_availability: float | None = Field(None, ge=0)
    required_quantity: float | None = Field(None, gt=0)
    availability_reference: str | None = Field(None, max_length=300)
    shortage_history_checked: bool = False
    seasonal_year: int | None = None  # take availability from this year's verified seasonal results

    @model_validator(mode="after")
    def evidence(self):
        if self.assessed_on > date.today():
            raise ValueError("The assessment date cannot be in the future")
        has_figures = any(v is not None for v in (self.normal_availability, self.lean_availability, self.required_quantity))
        if self.seasonal_year and (self.normal_availability is not None or self.lean_availability is not None):
            raise ValueError("Availability comes from the seasonal results; do not type it too")
        if has_figures and not self.seasonal_year and len(self.availability_reference or "") < 3:
            raise ValueError("Give the record the availability figures come from")
        return self


class Decision(Body):
    approve: bool
    note: str | None = Field(None, max_length=500)


class Rule(Body):
    level: Literal["high", "medium", "low"]
    factor: str
    op: str
    value: float | str


class RuleSet(Body):
    scheme_id: UUID
    title: str = Field(min_length=3, max_length=150)
    approval_reference: str = Field(min_length=3, max_length=200)
    inspection_valid_days: int = Field(gt=0, le=3650)
    shortage_lookback_years: int = Field(gt=0, le=50)
    rules: list[Rule] = Field(min_length=3, max_length=40)


def _run(fn, *args):
    try:
        return fn(*args)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except SourceError as exc:
        raise HTTPException(409, str(exc)) from exc


def _existing(repo: SourceRepo, source_id: UUID) -> str:
    if repo.source(str(source_id)) is None:
        raise HTTPException(404, "Source not found")
    return str(source_id)


@router.get("")
def list_sources(repo: SourceRepo = Depends(get_source_repo)) -> list[dict]:
    return AutoRepo(repo.conn).list_with_actions()


@router.get("/options")
def options(repo: SourceRepo = Depends(get_source_repo)) -> dict:
    return repo.options()


class Calendar(Body):
    scheme_id: UUID
    season: Literal["pre_monsoon", "post_monsoon"]
    start_month: int = Field(ge=1, le=12)
    start_day: int = Field(ge=1, le=31)
    end_month: int = Field(ge=1, le=12)
    end_day: int = Field(ge=1, le=31)
    due_days: int = Field(ge=0, le=90)
    approval_reference: str = Field(min_length=3, max_length=200)

    @model_validator(mode="after")
    def window(self):
        if date(2001, self.start_month, self.start_day) > date(2001, self.end_month, self.end_day):
            raise ValueError("The window must start and end in the same year")
        return self


class Requirement(Body):
    required_mld: float = Field(gt=0)
    reference: str = Field(min_length=3, max_length=200)


class FromIncident(Body):
    incident_id: UUID
    started_on: date
    ended_on: date | None = None

    @model_validator(mode="after")
    def dates(self):
        if self.started_on > date.today() or (self.ended_on and not self.started_on <= self.ended_on <= date.today()):
            raise ValueError("Check the shortage dates")
        return self


@router.get("/calendar")
def calendar(repo: SourceRepo = Depends(get_source_repo)) -> list[dict]:
    return AutoRepo(repo.conn).calendar()


@router.post("/calendar", status_code=201)
def add_calendar(body: Calendar, user: User = Depends(require("source.rules")), repo: SourceRepo = Depends(get_source_repo)):
    return _run(AutoRepo(repo.conn).add_calendar, user.username, body.model_dump(mode="json"))


@router.post("/calendar/{calendar_id}/approve")
def approve_calendar(calendar_id: UUID, user: User = Depends(require("source.approve")),
                     repo: SourceRepo = Depends(get_source_repo)):
    auto = AutoRepo(repo.conn)
    done = _run(auto.approve_calendar, user.username, str(calendar_id))
    auto.refresh_all()
    return done


@router.get("/rules")
def rules(repo: SourceRepo = Depends(get_source_repo)) -> list[dict]:
    return repo.rule_sets()


@router.post("/rules", status_code=201)
def add_rules(body: RuleSet, user: User = Depends(require("source.rules")), repo: SourceRepo = Depends(get_source_repo)):
    return _run(repo.add_rule_set, user.username, body.model_dump(mode="json"))


@router.post("/rules/{rule_set_id}/approve")
def approve_rules(rule_set_id: UUID, user: User = Depends(require("source.approve")), repo: SourceRepo = Depends(get_source_repo)):
    done = _run(repo.approve_rule_set, user.username, str(rule_set_id))
    AutoRepo(repo.conn).refresh_all()
    return done


@router.post("/inspections/{inspection_id}/decision")
def decide_inspection(inspection_id: UUID, body: Decision, user: User = Depends(require("source.approve")),
                      repo: SourceRepo = Depends(get_source_repo)):
    done = _run(repo.decide_inspection, user.username, str(inspection_id), body.approve)
    AutoRepo(repo.conn).refresh_for("source_inspection", str(inspection_id))
    return done


@router.get("/inspections/{inspection_id}/file")
def inspection_file(inspection_id: UUID, repo: SourceRepo = Depends(get_source_repo)) -> Response:
    f = repo.inspection_file(str(inspection_id))
    if f is None:
        raise HTTPException(404, "File not found")
    safe = "".join(c for c in f["filename"] if c.isascii() and (c.isalnum() or c in "._- ")) or "evidence"
    return Response(bytes(f["data"]), media_type=f["content_type"],
                    headers={"Content-Disposition": f'attachment; filename="{safe}"', "X-Content-Type-Options": "nosniff"})


@router.post("/assessments/{assessment_id}/decision")
def decide_assessment(assessment_id: UUID, body: Decision, user: User = Depends(require("source.approve")),
                      repo: SourceRepo = Depends(get_source_repo)):
    return _run(AutoRepo(repo.conn).decide_assessment, user.username, str(assessment_id), body.approve, body.note)


@router.post("", status_code=201)
def add_source(body: Source, user: User = Depends(require("source.assess")), repo: SourceRepo = Depends(get_source_repo)):
    return _run(repo.add_source, user.username, body.model_dump(mode="json"))


@router.get("/{source_id}")
def detail(source_id: UUID, repo: SourceRepo = Depends(get_source_repo)) -> dict:
    row = repo.detail(str(source_id))
    if row is None:
        raise HTTPException(404, "Source not found")
    return row


@router.patch("/{source_id}/priority")
def priority(source_id: UUID, body: Priority, user: User = Depends(require("source.approve")),
             repo: SourceRepo = Depends(get_source_repo)):
    return _run(repo.set_priority, user.username, _existing(repo, source_id), body.priority, body.reference)


@router.post("/{source_id}/inspections", status_code=201)
async def add_inspection(source_id: UUID, request: Request,
                         inspected_on: date, inspector: str = Query(min_length=2, max_length=150),
                         condition: Literal["adequate", "reduced", "critical", "dry"] = Query(),
                         observations: str = Query(min_length=3, max_length=1000),
                         filename: str = Query(min_length=1, max_length=200),
                         user: User = Depends(require("source.assess")), repo: SourceRepo = Depends(get_source_repo)):
    if inspected_on > date.today():
        raise HTTPException(422, "The inspection date cannot be in the future")
    file = await read_upload(request, filename)
    body = {"inspected_on": inspected_on, "inspector": inspector.strip(), "condition": condition,
            "observations": observations.strip()}
    return _run(repo.add_inspection, user.username, _existing(repo, source_id), body, file)


@router.post("/{source_id}/shortages", status_code=201)
def add_shortage(source_id: UUID, body: Shortage, user: User = Depends(require("source.assess")),
                 repo: SourceRepo = Depends(get_source_repo)):
    sid = _existing(repo, source_id)
    done = _run(repo.add_shortage, user.username, sid, body.model_dump())
    AutoRepo(repo.conn).refresh(sid)
    return done


@router.post("/{source_id}/assessments", status_code=201)
def assess(source_id: UUID, body: Assessment, user: User = Depends(require("source.assess")),
           repo: SourceRepo = Depends(get_source_repo)):
    return _run(repo.assess, user.username, str(source_id), body.model_dump())


@router.get("/{source_id}/workspace")
def workspace(source_id: UUID, repo: SourceRepo = Depends(get_source_repo)) -> dict:
    return _run(AutoRepo(repo.conn).workspace, str(source_id))


@router.post("/{source_id}/refresh")
def refresh(source_id: UUID, user: User = Depends(require("source.assess")), repo: SourceRepo = Depends(get_source_repo)):
    sid = _existing(repo, source_id)
    AutoRepo(repo.conn).refresh(sid)
    return {"id": sid}


@router.put("/{source_id}/requirement")
def requirement(source_id: UUID, body: Requirement, user: User = Depends(require("source.assess")),
                repo: SourceRepo = Depends(get_source_repo)):
    auto, sid = AutoRepo(repo.conn), _existing(repo, source_id)
    done = _run(auto.set_requirement, user.username, sid, body.required_mld, body.reference)
    auto.refresh(sid)
    return done


@router.post("/{source_id}/shortage-check")
def shortage_check(source_id: UUID, user: User = Depends(require("source.assess")), repo: SourceRepo = Depends(get_source_repo)):
    auto, sid = AutoRepo(repo.conn), _existing(repo, source_id)
    done = _run(auto.check_shortages, user.username, sid)
    auto.refresh(sid)
    return done


@router.post("/{source_id}/shortage-from-incident", status_code=201)
def shortage_from_incident(source_id: UUID, body: FromIncident, user: User = Depends(require("source.assess")),
                           repo: SourceRepo = Depends(get_source_repo)):
    auto, sid = AutoRepo(repo.conn), _existing(repo, source_id)
    done = _run(auto.shortage_from_incident, user.username, sid, body.model_dump(mode="json"))
    auto.refresh(sid)
    return done


router.include_router(seasonal_router)
