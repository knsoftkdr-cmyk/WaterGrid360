import csv
import io
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from ..config import get_settings
from ..services.importer import replay_rejected
from ..services.quality_repo import QualityRepo
from ..services.auth import User
from ..services import analyser_monitor
from .deps import active_user, get_quality_repo, require, tenant_conn

router = APIRouter(prefix="/api/v1", tags=["quality"])


class IssueAction(BaseModel):
    action: str = Field(pattern="^(assign|acknowledge|resolve|reopen)$")
    assigned_to: str | None = Field(default=None, max_length=80)
    note: str | None = Field(default=None, max_length=1000)


class Replay(BaseModel):
    ts: datetime
    value: float
    note: str | None = Field(default=None, max_length=1000)


class Ignore(BaseModel):
    note: str | None = Field(default=None, max_length=1000)


@router.get("/quality/summary")
def summary(repo: QualityRepo = Depends(get_quality_repo)) -> dict:
    return repo.summary()


@router.get("/quality/issues")
def issues(
    status: str | None = Query("active"),
    severity: str | None = None,
    rule: str | None = None,
    site: str | None = None,
    repo: QualityRepo = Depends(get_quality_repo),
) -> list[dict]:
    return repo.issues(status or None, severity, rule, site)


@router.get("/quality/issues/{issue_id}")
def issue(issue_id: str, repo: QualityRepo = Depends(get_quality_repo)) -> dict:
    row = repo.issue(issue_id)
    if row is None:
        raise HTTPException(404, "Issue not found")
    return row


@router.patch("/quality/issues/{issue_id}")
def act(issue_id: str, body: IssueAction, user: User = Depends(active_user),
        repo: QualityRepo = Depends(get_quality_repo)) -> dict:
    perm = "quality.acknowledge" if body.action == "acknowledge" else "quality.manage"
    if not user.can(perm):
        raise HTTPException(403, f"Your role ({user.role_name}) cannot {body.action} data quality issues")
    assignee = body.assigned_to
    if body.action == "assign" and assignee:
        found = repo.conn.execute("select username from wg.app_user where lower(username) = lower(%s) and active",
                                  (assignee.strip(),)).fetchone()
        if found is None:
            raise HTTPException(422, f"'{assignee}' is not an active user")
        assignee = found["username"]
    try:
        row = repo.act(issue_id, body.action, user.username, assignee, body.note)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if row is None:
        raise HTTPException(404, "Issue not found")
    return row


@router.get("/quality/rejected")
def rejected(status: str | None = None, repo: QualityRepo = Depends(get_quality_repo)) -> list[dict]:
    return repo.rejected(status)


@router.post("/quality/rejected/{row_id}/replay")
def replay(row_id: int, body: Replay, user: User = Depends(require("quality.manage")),
           repo: QualityRepo = Depends(get_quality_repo)) -> dict:
    ts = body.ts if body.ts.tzinfo else body.ts.replace(tzinfo=timezone(timedelta(hours=5, minutes=30)))
    try:
        return replay_rejected(repo.conn, row_id, ts, body.value, user.username, body.note)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/quality/rejected/{row_id}/ignore")
def ignore(row_id: int, body: Ignore, user: User = Depends(require("quality.manage")),
           repo: QualityRepo = Depends(get_quality_repo)) -> dict:
    if not repo.ignore_rejected(row_id, user.username, body.note):
        raise HTTPException(409, "Row not found or not open")
    return {"id": row_id, "status": "ignored"}


@router.get("/quality/completeness")
def completeness(repo: QualityRepo = Depends(get_quality_repo)) -> list[dict]:
    return repo.completeness()


@router.get("/imports")
def imports(repo: QualityRepo = Depends(get_quality_repo)) -> list[dict]:
    return repo.imports()


@router.get("/resolve/{device_code}/{tag_code}")
def resolve(device_code: str, tag_code: str, repo: QualityRepo = Depends(get_quality_repo)) -> dict:
    row = repo.resolve(device_code, tag_code)
    if row is None:
        raise HTTPException(404, "Tag not found")
    return row


@router.get("/devices/{device_code}/tags/{tag_code}/export.csv")
def export_csv(
    device_code: str,
    tag_code: str,
    hours: float = Query(24, gt=0, le=24 * 400),
    start: datetime | None = None,
    end: datetime | None = None,
    repo: QualityRepo = Depends(get_quality_repo),
) -> StreamingResponse:
    """DATA-05 export: stored change-only rows with their quality bits, timestamps in UTC."""
    if not (start and end):
        end = datetime.now(timezone.utc)
        if get_settings().data_mode == "export":
            end = repo.conn.execute("select coalesce(max(ts), now()) as ts from wg.tag_latest").fetchone()["ts"]
        start = end - timedelta(hours=hours)
    rows = repo.export_rows(device_code, tag_code, start, end)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["ts_utc", "value", "quality_bits"])
    for r in rows:
        w.writerow([r["ts"].isoformat(), r["value"], r["quality"]])
    buf.seek(0)
    name = f"{device_code}_{tag_code}.csv"
    return StreamingResponse(iter([buf.getvalue()]), media_type="text/csv",
                             headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ---- Task 086: online analyser status -------------------------------------------------------------

def _monitor_conn(request: Request):
    with tenant_conn(request) as conn:
        yield conn


class ConfirmReading(BaseModel):
    num: int
    at: datetime
    note: str = Field(min_length=5, max_length=500)


@router.get("/quality/analysers")
def analysers(site: str | None = None, device: str | None = None, user: User = Depends(active_user),
              conn=Depends(_monitor_conn)) -> list[dict]:
    return analyser_monitor.status(conn, site, device)


@router.post("/quality/analysers/confirm")
def confirm_reading(body: ConfirmReading, user: User = Depends(require("quality.manage")), conn=Depends(_monitor_conn)):
    if not analyser_monitor.confirm(conn, user.username, body.num, body.at, body.note):
        raise HTTPException(409, "This reading is not waiting for verification")
    conn.commit()
    return {"confirmed": True}


from .lab import router as lab_router  # noqa: E402  Task 087: /api/v1/lab

router.include_router(lab_router)

from .ftk import router as ftk_router  # noqa: E402  Task 088: /api/v1/ftk

router.include_router(ftk_router)

from .testing import router as testing_router  # noqa: E402  testing calendar: /api/v1/testing

router.include_router(testing_router)


from .chlorination import router as chlorination_router  # noqa: E402

router.include_router(chlorination_router)

from .ai_evidence import router as ai_evidence_router  # noqa: E402  Explainable AI

router.include_router(ai_evidence_router)
