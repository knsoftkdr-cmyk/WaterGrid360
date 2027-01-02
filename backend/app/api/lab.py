"""Task 087 endpoints under /api/v1/lab. Reading needs a sign-in; each step needs its own permission."""

import base64
import binascii
from datetime import datetime, timedelta, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import AwareDatetime, BaseModel, Field

from ..services.auth import User
from ..services.lims import LabError, LabRepo, approved_results
from .deps import require, tenant_conn

router = APIRouter(prefix="/lab", tags=["laboratory"])
MAX_REPORT = 5 * 1024 * 1024
MAGIC = {b"%PDF-": "application/pdf", b"\xff\xd8\xff": "image/jpeg", b"\x89PNG\r\n": "image/png"}


def get_repo(request: Request):
    with tenant_conn(request) as conn:
        yield LabRepo(conn)


class Collect(BaseModel):
    site: str = Field(max_length=60)
    water_type: str = Field(pattern="^(treated|raw|source)$")
    device: str | None = Field(default=None, max_length=80)
    collected_at: AwareDatetime
    note: str | None = Field(default=None, max_length=500)
    retest_of: UUID | None = None
    seal_number: str = Field(min_length=3, max_length=40, pattern=r"^\s*\S.*\S\s*$")


class Note(BaseModel):
    note: str | None = Field(default=None, max_length=500)


class Transfer(Note):
    to_holder: str = Field(min_length=2, max_length=120, pattern=r"^\s*\S.*\S\s*$")


class Receipt(Note):
    seal_number: str | None = Field(default=None, max_length=40)
    seal_intact: bool
    condition: str = Field(pattern="^good$")


class Rejection(BaseModel):
    condition: str = Field(pattern="^(damaged|unsuitable)$")
    reason: str = Field(min_length=5, max_length=500, pattern=r"^\s*\S.{3,}\S\s*$")


class Result(BaseModel):
    parameter: str = Field(max_length=40)
    value: float = Field(ge=0, le=1_000_000, allow_inf_nan=False)
    method: str = Field(min_length=2, max_length=120)


class Test(BaseModel):
    analyst: str = Field(min_length=2, max_length=120)
    results: list[Result] = Field(min_length=1, max_length=40)
    report_name: str | None = Field(default=None, max_length=200)
    report: str | None = Field(default=None, max_length=MAX_REPORT * 4 // 3 + 8)  # base64


class Review(Note):
    decision: str = Field(pattern="^(approve|reject)$")


def _report(body: Test) -> tuple[str, str, bytes] | None:
    if not body.report:
        return None
    try:
        data = base64.b64decode(body.report, validate=True)
    except binascii.Error as exc:
        raise HTTPException(422, "The report file could not be read") from exc
    kind = next((t for m, t in MAGIC.items() if data.startswith(m)), None)
    if kind is None or len(data) > MAX_REPORT:
        raise HTTPException(422, "Attach a PDF, JPEG or PNG of at most 5 MB")
    name = "".join(c for c in (body.report_name or "report") if c.isalnum() or c in "._- ")[:120] or "report"
    return name, kind, data


def _run(fn, *args):
    try:
        return fn(*args)
    except LabError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


@router.get("/options")
def options(repo: LabRepo = Depends(get_repo)) -> dict:
    return repo.options()


@router.get("/samples")
def samples(repo: LabRepo = Depends(get_repo)) -> list[dict]:
    return repo.samples()


@router.get("/samples/{sample_id}")
def detail(sample_id: UUID, repo: LabRepo = Depends(get_repo)) -> dict:
    return repo.detail(str(sample_id))


@router.get("/results/approved")
def approved(site: str | None = None, repo: LabRepo = Depends(get_repo)) -> list[dict]:
    return approved_results(repo.conn, site)


@router.post("/samples", status_code=201)
def collect(body: Collect, user: User = Depends(require("lab.collect")), repo: LabRepo = Depends(get_repo)) -> dict:
    if body.collected_at > datetime.now(timezone.utc) + timedelta(minutes=5):
        raise HTTPException(422, "The collection time is in the future")
    code = _run(repo.collect, user.username, body.site, body.water_type, body.device, body.collected_at,
                body.note, str(body.retest_of) if body.retest_of else None, body.seal_number.strip())
    return {"sample_code": code}


@router.post("/samples/{sample_id}/receive")
def receive(sample_id: UUID, body: Receipt, user: User = Depends(require("lab.test")), repo: LabRepo = Depends(get_repo)):
    _run(repo.receive, str(sample_id), user.username, body.note, body.seal_number, body.seal_intact)
    return {"ok": True}


@router.post("/samples/{sample_id}/transfer")
def transfer(sample_id: UUID, body: Transfer, user: User = Depends(require("lab.collect")), repo: LabRepo = Depends(get_repo)):
    _run(repo.transfer, str(sample_id), user.username, body.to_holder.strip(), body.note)
    return {"ok": True}


@router.post("/samples/{sample_id}/reject-receipt")
def reject_receipt(sample_id: UUID, body: Rejection, user: User = Depends(require("lab.test")),
                   repo: LabRepo = Depends(get_repo)):
    _run(repo.reject_receipt, str(sample_id), user.username, body.condition, body.reason.strip())
    return {"ok": True}


@router.post("/samples/{sample_id}/test")
def test(sample_id: UUID, body: Test, user: User = Depends(require("lab.test")), repo: LabRepo = Depends(get_repo)):
    _run(repo.test, str(sample_id), user.username, body.analyst, [r.model_dump() for r in body.results], _report(body))
    return {"ok": True}


@router.post("/samples/{sample_id}/review")
def review(sample_id: UUID, body: Review, user: User = Depends(require("lab.review")), repo: LabRepo = Depends(get_repo)):
    note = (body.note or "").strip() or None
    if body.decision == "reject" and not note:
        raise HTTPException(422, "Give a reason for rejecting")
    _run(repo.review, str(sample_id), user.username, body.decision == "approve", note)
    return {"ok": True}


@router.post("/limits/{parameter}/approve")
def approve_limit(parameter: str, user: User = Depends(require("lab.review")), repo: LabRepo = Depends(get_repo)):
    _run(repo.approve_limit, parameter, user.username)
    return {"ok": True}


@router.get("/reports/{report_id}")
def report(report_id: UUID, repo: LabRepo = Depends(get_repo)) -> Response:
    row = repo.report(str(report_id))
    if row is None:
        raise HTTPException(404, "Report not found")
    return Response(bytes(row["data"]), media_type=row["media_type"], headers={
        "Content-Disposition": f'attachment; filename="{row["filename"]}"', "X-Content-Type-Options": "nosniff",
        "Cache-Control": "private, no-store"})
