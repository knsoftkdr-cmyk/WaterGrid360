"""Task 088 endpoints under /api/v1/ftk."""

from datetime import date, datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import AwareDatetime, BaseModel, Field

from ..services.auth import User
from ..services.ftk import FtkRepo, water_quality_results
from ..services.lims import LabError
from .deps import require, tenant_conn
from .location import _photo

router = APIRouter(prefix="/ftk", tags=["field testing"])


def get_repo(request: Request):
    with tenant_conn(request) as conn:
        yield FtkRepo(conn)


class Result(BaseModel):
    parameter: str = Field(max_length=40)
    value: float = Field(ge=0, le=1_000_000, allow_inf_nan=False)


class Capture(BaseModel):
    client_id: UUID
    site: str = Field(max_length=60)
    water_type: str = Field(pattern="^(treated|raw|source)$")
    kit_code: str = Field(min_length=1, max_length=60)
    reagent_lot: str = Field(min_length=1, max_length=60)
    reagent_expiry: date
    lat: float = Field(ge=13.5, le=16.5)  # the same box and accuracy limit as Task 061
    lon: float = Field(ge=76.5, le=79.5)
    accuracy_m: float = Field(ge=0, le=500)
    captured_at: AwareDatetime
    note: str | None = Field(default=None, max_length=500)
    results: list[Result] = Field(min_length=1, max_length=40)
    photos: list[str] = Field(default_factory=list, max_length=3)


class Review(BaseModel):
    decision: str = Field(pattern="^(approve|reject)$")
    reason: str | None = Field(default=None, max_length=500)


class Kit(BaseModel):
    code: str = Field(min_length=1, max_length=60)
    valid_until: date


class Training(BaseModel):
    username: str = Field(min_length=3, max_length=40)
    trained_on: date
    valid_until: date
    reference: str = Field(min_length=2, max_length=120)


def _run(fn, *args):
    try:
        return fn(*args)
    except LabError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


@router.get("")
def overview(repo: FtkRepo = Depends(get_repo)) -> dict:
    return repo.overview()


@router.get("/results/verified")
def verified(site: str | None = None, repo: FtkRepo = Depends(get_repo)) -> list[dict]:
    return water_quality_results(repo.conn, site)


@router.post("/tests", status_code=201)
def submit(body: Capture, user: User = Depends(require("ftk.test")), repo: FtkRepo = Depends(get_repo)) -> dict:
    if body.captured_at > datetime.now(timezone.utc) + timedelta(minutes=10):
        raise HTTPException(422, "The test time is in the future: check the phone clock")
    data = body.model_dump(exclude={"photos"})
    data["client_id"] = str(body.client_id)
    return {"test_code": _run(repo.submit, user.username, data, [_photo(p) for p in body.photos])}


@router.post("/tests/{test_id}/review")
def review(test_id: UUID, body: Review, user: User = Depends(require("ftk.review")), repo: FtkRepo = Depends(get_repo)):
    reason = (body.reason or "").strip() or None
    if body.decision == "reject" and not reason:
        raise HTTPException(422, "Give a reason for rejecting")
    _run(repo.review, str(test_id), user.username, body.decision == "approve", reason)
    return {"ok": True}


@router.post("/kits")
def kit(body: Kit, user: User = Depends(require("ftk.review")), repo: FtkRepo = Depends(get_repo)):
    _run(repo.save_kit, user.username, body.code.strip(), body.valid_until)
    return {"ok": True}


@router.post("/training")
def training(body: Training, user: User = Depends(require("ftk.review")), repo: FtkRepo = Depends(get_repo)):
    _run(repo.save_training, user.username, body.username, body.trained_on, body.valid_until, body.reference.strip())
    return {"ok": True}


@router.get("/photos/{photo_id}")
def photo(photo_id: UUID, repo: FtkRepo = Depends(get_repo)) -> Response:
    data = repo.photo(str(photo_id))
    if data is None:
        raise HTTPException(404, "Photo not found")
    return Response(data, media_type="image/jpeg",
                    headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})
