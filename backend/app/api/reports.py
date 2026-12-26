from datetime import date, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from ..config import get_settings
from ..services.auth import User
from ..services import compliance_intelligence as ci
from ..services import report_library as lib
from ..services.agents import Agent, AgentError
from ..services.report_writers import write as write_report
from ..services.reports import ReportError, ReportRepo, device_export
from .agents import get_llm
from .deps import active_user, require, tenant_conn

router = APIRouter(prefix="/api/v1", tags=["reports"])


class ReportRequest(BaseModel):
    kind: str = Field(pattern="^(readings|operations|alerts_incidents)$")
    title: str | None = Field(default=None, max_length=120)
    format: str = Field(default="xlsx", pattern="^(xlsx|csv)$")
    start: date | None = None
    end: date | None = None
    tag_ids: list[str] = Field(default_factory=list, max_length=60)
    interval: str = Field(default="hour", pattern="^(raw|15min|hour|day)$")
    agg: str = Field(default="avg", pattern="^(avg|min|max|last)$")
    include_bad: bool = False
    days: int = Field(default=7, ge=1, le=31)
    sheet: str = Field(default="alerts", pattern="^(alerts|incidents)$")


def get_repo(request: Request):
    with tenant_conn(request) as conn:
        yield ReportRepo(conn, get_settings().data_mode)


@router.get("/reports/catalog")
def catalog(repo: ReportRepo = Depends(get_repo)) -> dict:
    """Tags that can go in a readings report, and the days that have data."""
    return {"tags": repo.catalog(), "range": repo.data_range()}


@router.post("/reports", status_code=201)
def generate(body: ReportRequest, user: User = Depends(active_user), repo: ReportRepo = Depends(get_repo)) -> dict:
    if body.kind != "operations" and (body.start is None or body.end is None):
        raise HTTPException(422, "Choose the start and end dates")
    try:
        return repo.generate(body.model_dump(), user)
    except ReportError as exc:
        raise HTTPException(400, str(exc)) from exc
    except ModuleNotFoundError as exc:
        raise HTTPException(503, "Excel export needs openpyxl: run pip install -r requirements.txt") from exc


# ---------------------------------------------------------------------------------------------- report library
# The Master Reports Module: predefined reports, previewed on screen and downloaded as PDF, Excel or CSV.
# Nothing is stored; each download is built from the readings when asked.

@router.get("/reports/compliance")
def compliance(start: date | None = None, end: date | None = None, user: User = Depends(active_user),
               repo: ReportRepo = Depends(get_repo)) -> dict:
    try:
        return ci.compliance(repo.conn, repo.mode, start, end)
    except lib.ReportError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.post("/reports/compliance")
def compliance_advice(start: date | None = None, end: date | None = None,
                      user: User = Depends(require("incident.assign")), llm=Depends(get_llm),
                      repo: ReportRepo = Depends(get_repo)) -> dict:
    call, model = llm
    try:
        return {"advised": ci.advise(Agent(repo.conn, call, model, repo.mode), user.username, repo.mode, start, end)}
    except lib.ReportError as exc:
        raise HTTPException(400, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(409, str(exc)) from exc
    except AgentError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get("/reports/library")
def report_library(repo: ReportRepo = Depends(get_repo)) -> dict:
    return {**lib.library(), "range": repo.data_range(), "supply_points": lib.supply_point_list(repo.conn)}


def _run(repo: ReportRepo, user: User, report_id: str, start, end, site, include_sample) -> dict:
    try:
        return lib.run(repo.conn, report_id, start, end, site, include_sample, user.full_name, repo.mode)
    except (lib.ReportError, ReportError) as exc:
        raise HTTPException(404 if str(exc) == "Unknown report" else 400, str(exc)) from exc


@router.get("/reports/library/{report_id}")
def report_preview(report_id: str, start: date | None = None, end: date | None = None,
                   site: str | None = Query(None, max_length=60), include_sample: bool = False,
                   user: User = Depends(active_user), repo: ReportRepo = Depends(get_repo)) -> dict:
    return _run(repo, user, report_id, start, end, site, include_sample)


@router.get("/reports/library/{report_id}/download")
def report_download(report_id: str, format: str = Query("pdf", pattern="^(pdf|xlsx|csv)$"),
                    start: date | None = None, end: date | None = None, site: str | None = Query(None, max_length=60),
                    include_sample: bool = False, user: User = Depends(active_user),
                    repo: ReportRepo = Depends(get_repo)) -> Response:
    result = _run(repo, user, report_id, start, end, site, include_sample)
    try:
        data, name, ctype = write_report(result, format)
    except ModuleNotFoundError as exc:
        raise HTTPException(503, "Report export needs openpyxl and fpdf2: run pip install -r requirements.txt") from exc
    return Response(data, media_type=ctype, headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/reports")
def history(mine: bool = Query(False), user: User = Depends(active_user), repo: ReportRepo = Depends(get_repo)) -> list[dict]:
    return repo.history(mine, user.username)


@router.get("/reports/{run_id}/file")
def download(run_id: str, repo: ReportRepo = Depends(get_repo)) -> Response:
    f = repo.file(run_id)
    if f is None:
        raise HTTPException(404, "Report not found")
    return Response(bytes(f["data"]), media_type=f["content_type"],
                    headers={"Content-Disposition": f'attachment; filename="{f["file_name"]}"'})


@router.get("/devices/{device_code}/download")
def device_download(device_code: str, hours: float = Query(24, gt=0, le=24 * 92),
                    tags: str = Query("", max_length=4000), interval: str = Query("raw", pattern="^(raw|15min|hour|day)$"),
                    agg: str = Query("avg", pattern="^(avg|min|max|last)$"), format: str = Query("xlsx", pattern="^(xlsx|csv)$"),
                    include_bad: bool = False, end: datetime | None = None, user: User = Depends(active_user), repo: ReportRepo = Depends(get_repo)) -> Response:
    codes = [c for c in tags.split(",") if c]
    try:
        data, name, ctype = device_export(repo.conn, repo.mode, device_code, codes, hours, interval, agg, format,
                                          include_bad, user.full_name, end)
    except ReportError as exc:
        raise HTTPException(404 if "not found" in str(exc) else 400, str(exc)) from exc
    return Response(data, media_type=ctype, headers={"Content-Disposition": f'attachment; filename="{name}"'})
