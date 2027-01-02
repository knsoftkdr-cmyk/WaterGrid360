"""Shared platform services: workflows, rules, forms, master data, lineage, reconciliation, evidence and documents (tasks 1-7, 9, 10)."""

import base64
import binascii
import logging
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import UUID

import psycopg
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from ..config import PROJECT_ROOT, get_settings
from ..services import report_library as lib
from ..services.agents import AgentError
from ..services.auth import User
from ..services.documents import DocumentError, DocumentRepo
from ..services.dpr_approval import DprRepo
from ..services.forms import FormError, FormRepo
from ..services.lineage import LineageRepo, SnapshotRepo, TracingConn, report_lineage
from ..services.master_data import MasterError, MasterRepo, read_csv
from ..services.matching import MatchError, ReconRepo, match
from ..services.rules import RuleRepo
from ..services.workflow import NotAllowed, WorkflowError, WorkflowRepo
from .agents import get_llm
from .deps import _conn, active_user, require, tenant_conn
from .incidents import check_file, file_response, read_upload

router = APIRouter(prefix="/api/v1", tags=["platform"])
log = logging.getLogger("watergrid.platform")


def get_conn(request: Request):
    with tenant_conn(request) as conn:
        yield conn


class Body(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")


def run(fn):
    """Turn the services' errors into answers a person can read."""
    try:
        out = fn()
    except NotAllowed as exc:
        raise HTTPException(403, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except WorkflowError as exc:
        raise HTTPException(409, str(exc)) from exc
    except (FormError, MasterError, MatchError, DocumentError) as exc:
        raise HTTPException(422, str(exc)) from exc
    except AgentError as exc:
        raise HTTPException(502, str(exc)) from exc
    except psycopg.errors.UniqueViolation as exc:
        raise HTTPException(409, "Already saved by someone else. Refresh and look again") from exc
    except lib.ReportError as exc:
        raise HTTPException(404 if str(exc) == "Unknown report" else 400, str(exc)) from exc
    if out is None:
        raise HTTPException(404, "Not found")
    return out


# ---------------------------------------------------------------- workflows (task 1)
class NewTemplate(Body):
    code: str = Field(pattern=r"^[a-z][a-z0-9_]{2,40}$")
    name: str = Field(min_length=3, max_length=120)
    entity_type: str = Field(pattern=r"^[a-z][a-z0-9_]{2,40}$")
    definition: dict[str, Any]


class StartItem(Body):
    template_code: str = Field(max_length=41)
    title: str = Field(min_length=3, max_length=300)
    entity_id: str | None = Field(default=None, max_length=80)


class Move(Body):
    action: str = Field(max_length=41)
    note: str | None = Field(default=None, max_length=2000)


class Assign(Body):
    assigned_to: str = Field(min_length=3, max_length=80)


# These are started by their own screens, together with the thing they approve.
OWN_SCREEN = {"dpr", "report_snapshot", "form_submission", "rule_change", "document"}


@router.get("/workflow/templates")
def workflow_templates(_u: User = Depends(active_user), conn=Depends(get_conn)) -> list[dict]:
    return WorkflowRepo(conn).templates()


@router.post("/workflow/templates", status_code=201)
def add_workflow_template(body: NewTemplate, user: User = Depends(require("workflow.manage")), conn=Depends(get_conn)) -> dict:
    return run(lambda: WorkflowRepo(conn).add_template(body.code, body.name, body.entity_type, body.definition, user.username))


@router.post("/workflow/templates/{template_id}/activate")
def activate_template(template_id: str, user: User = Depends(require("workflow.manage")), conn=Depends(get_conn)) -> dict:
    return run(lambda: WorkflowRepo(conn).activate(template_id, user.username))


@router.get("/workflow/items")
def workflow_items(open_only: bool = True, entity_type: str | None = Query(None, max_length=41),
                   user: User = Depends(active_user), conn=Depends(get_conn)) -> list[dict]:
    repo = WorkflowRepo(conn)
    return [repo.view(r, user) for r in repo.list(open_only, entity_type)]


@router.post("/workflow/items", status_code=201)
def start_item(body: StartItem, user: User = Depends(require("workflow.start")), conn=Depends(get_conn)) -> dict:
    repo = WorkflowRepo(conn)

    def start():
        t = next((t for t in repo.templates() if t["code"] == body.template_code and t["status"] == "active"), None)
        if t is None:
            raise LookupError("No active workflow with that name")
        if t["entity_type"] in OWN_SCREEN:
            raise WorkflowError("This kind of item is started from its own page")
        if t["entity_type"] == "complaint":
            if not body.entity_id or not conn.execute("select 1 from wg.complaint where ref = %s", (body.entity_id,)).fetchone():
                raise LookupError("Complaint not found. Give its reference number")
        return repo.view(repo.get(str(repo.start(body.template_code, body.title, body.entity_id, user.username)["id"])), user)

    return run(start)


def _item(repo: WorkflowRepo, row: dict, user: User) -> dict:
    """One item for the page; a DPR also carries its proposal."""
    row = repo.view(row, user)
    row["dpr"] = DprRepo(repo.conn).detail(row["id"]) if row["entity_type"] == "dpr" else None
    return row


async def _dpr_file(request: Request, filename: str = Query(min_length=1, max_length=200)) -> dict:
    return await read_upload(request, filename)


@router.post("/dprs", status_code=201)
def send_dpr(user: User = Depends(require("dpr.send")), title: str = Query(min_length=3, max_length=200), purpose: str = Query(min_length=10, max_length=1000),
             cost: float | None = Query(None, gt=0, lt=1e12, allow_inf_nan=False), site_code: str | None = Query(None, max_length=80),
             file: dict = Depends(_dpr_file), conn=Depends(get_conn)) -> dict:
    """An engineer's proposal. The request body is the PDF itself."""
    repo = WorkflowRepo(conn)
    return run(lambda: _item(repo, repo.get(DprRepo(conn).send(title.strip(), purpose.strip(), cost, site_code, file, user.username)), user))


@router.get("/dprs/{ref}/file")
def dpr_file(ref: str, user: User = Depends(active_user), conn=Depends(get_conn)) -> Response:
    return file_response(conn, run(lambda: DprRepo(conn).file(ref)), user, "dpr", ref)


@router.get("/workflow/items/{ref}")
def workflow_item(ref: str, user: User = Depends(active_user), conn=Depends(get_conn)) -> dict:
    repo = WorkflowRepo(conn)
    return _item(repo, run(lambda: repo.get(ref)), user)


@router.post("/workflow/items/{ref}/move")
def move_item(ref: str, body: Move, user: User = Depends(active_user), conn=Depends(get_conn)) -> dict:
    repo = WorkflowRepo(conn)
    return _item(repo, run(lambda: repo.move(ref, body.action, user, body.note)), user)


@router.post("/workflow/items/{ref}/assign")
def assign_item(ref: str, body: Assign, user: User = Depends(require("workflow.review")), conn=Depends(get_conn)) -> dict:
    repo = WorkflowRepo(conn)
    return repo.view(run(lambda: repo.assign(ref, body.assigned_to, user.username)), user)


# ---------------------------------------------------------------- rules (task 2)
class RuleChangeBody(Body):
    domain: Literal["quality", "alert", "sla"]
    code: str = Field(max_length=80)
    changes: dict[str, Any] = Field(min_length=1)
    reason: str = Field(min_length=5, max_length=1000)
    effective_from: date


@router.get("/rules")
def rules(_u: User = Depends(active_user), conn=Depends(get_conn)) -> dict:
    repo = RuleRepo(conn)
    return {"rules": repo.list(), "changes": repo.changes()}


@router.get("/rules/{domain}/{code}/history")
def rule_history(domain: str, code: str, _u: User = Depends(active_user), conn=Depends(get_conn)) -> list[dict]:
    return RuleRepo(conn).history(domain, code)


@router.post("/rules/changes", status_code=201)
def propose_rule(body: RuleChangeBody, user: User = Depends(active_user), conn=Depends(get_conn)) -> dict:
    need = {"quality": "quality.manage", "alert": "alerts.manage", "sla": "sla.manage"}[body.domain]
    if not user.can(need):
        raise HTTPException(403, f"Your role ({user.role_name}) cannot change these rules")
    return run(lambda: RuleRepo(conn).propose(body.domain, body.code, body.changes, body.reason, body.effective_from, user.username))


# ---------------------------------------------------------------- forms (task 3)
class Question(Body):
    code: str = Field(max_length=41)
    label: str = Field(max_length=200)
    type: str = Field(max_length=20)
    required: bool = False
    options: list[str] | None = Field(default=None, max_length=50)
    min: float | None = None
    max: float | None = None


class NewForm(Body):
    code: str = Field(max_length=41)
    name: str = Field(min_length=3, max_length=120)
    asset: Literal["none", "site", "device"] = "none"
    gps_required: bool = False
    fields: list[Question] = Field(max_length=80)


class Photo(Body):
    field: str = Field(max_length=41)
    filename: str = Field(min_length=1, max_length=200)
    content_type: str = Field(max_length=60)
    data: str = Field(max_length=11_500_000)   # base64 of at most 8 MB


class Submission(Body):
    client_id: UUID
    template_id: UUID
    answers: dict[str, Any]
    site_code: str | None = Field(default=None, max_length=80)
    device_code: str | None = Field(default=None, max_length=80)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)
    accuracy_m: float | None = Field(default=None, ge=0)
    captured_at: datetime
    photos: list[Photo] = Field(default_factory=list, max_length=6)


@router.get("/forms")
def forms(_u: User = Depends(active_user), conn=Depends(get_conn)) -> list[dict]:
    return FormRepo(conn).templates()


@router.post("/forms", status_code=201)
def add_form(body: NewForm, user: User = Depends(require("forms.manage")), conn=Depends(get_conn)) -> dict:
    fields = [q.model_dump(exclude_none=True) for q in body.fields]
    return run(lambda: FormRepo(conn).add_template(body.code, body.name, body.asset, body.gps_required, fields, user.username))


@router.post("/forms/{template_id}/publish")
def publish_form(template_id: str, user: User = Depends(require("forms.manage")), conn=Depends(get_conn)) -> dict:
    return run(lambda: FormRepo(conn).publish(template_id, user.username))


@router.get("/form-submissions")
def submissions(_u: User = Depends(active_user), conn=Depends(get_conn)) -> list[dict]:
    return FormRepo(conn).submissions()


@router.post("/form-submissions", status_code=201)
def submit_form(body: Submission, user: User = Depends(require("incident.work")), conn=Depends(get_conn)) -> dict:
    if body.captured_at.tzinfo is None:
        raise HTTPException(422, "captured_at needs a time zone")
    if (body.latitude is None) != (body.longitude is None):
        raise HTTPException(422, "Send both latitude and longitude")
    photos = []
    for p in body.photos:
        try:
            data = base64.b64decode(p.data, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise HTTPException(422, "A photo could not be read") from exc
        photos.append({"field": p.field, **check_file(data, p.content_type, p.filename)})
    data = {**body.model_dump(exclude={"photos"}), "template_id": str(body.template_id)}
    return run(lambda: FormRepo(conn).submit(data, photos, user.username))


@router.get("/form-submissions/{ref}")
def submission(ref: str, _u: User = Depends(active_user), conn=Depends(get_conn)) -> dict:
    return run(lambda: FormRepo(conn).get(ref))


@router.get("/form-files/{file_id}")
def form_file(file_id: str, user: User = Depends(active_user), conn=Depends(get_conn)) -> Response:
    return file_response(conn, run(lambda: FormRepo(conn).file(file_id)), user, "form_file", file_id)


# ---------------------------------------------------------------- master data (task 4)
class AreaBody(Body):
    level: str
    code: str = Field(min_length=1, max_length=60)
    name: str = Field(min_length=1, max_length=200)
    name_te: str | None = Field(default=None, max_length=200)
    lgd_code: str | None = Field(default=None, max_length=10)
    parent_code: str | None = Field(default=None, max_length=60)


class SiteArea(Body):
    area_code: str | None = Field(default=None, max_length=60)


async def read_text(request: Request) -> str:
    data = await request.body()
    if len(data) > 5 * 1024 * 1024:
        raise HTTPException(413, "The file is larger than 5 MB")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise HTTPException(422, "Save the file as CSV UTF-8 and try again") from exc


@router.get("/master/areas")
def areas(_u: User = Depends(active_user), conn=Depends(get_conn)) -> dict:
    repo = MasterRepo(conn)
    return {"areas": repo.areas(), **repo.gaps()}


@router.put("/master/areas")
def save_area(body: AreaBody, user: User = Depends(require("assets.manage")), conn=Depends(get_conn)) -> dict:
    row = {**{k: v or None for k, v in body.model_dump().items()}, "row": 1}
    res = run(lambda: MasterRepo(conn).load([row], user.username, False))
    if res["problems"]:
        raise HTTPException(422, ". ".join(p["problem"] for p in res["problems"]))
    return res


@router.post("/master/areas/import")
def import_areas(dry_run: bool = True, text: str = Depends(read_text), user: User = Depends(require("assets.manage")),
                 conn=Depends(get_conn)) -> dict:
    return run(lambda: MasterRepo(conn).load(read_csv(text), user.username, dry_run))


@router.put("/master/sites/{site_code}/area")
def site_area(site_code: str, body: SiteArea, user: User = Depends(require("assets.manage")), conn=Depends(get_conn)) -> dict:
    if not run(lambda: MasterRepo(conn).link_site(site_code, body.area_code or None, user.username)):
        raise HTTPException(404, "Site not found")
    return {"ok": True}


# ---------------------------------------------------------------- lineage (task 5)
class SnapshotBody(Body):
    report_id: str = Field(max_length=10)
    start: date | None = None
    end: date | None = None
    site: str | None = Field(default=None, max_length=60)
    include_sample: bool = False


def _traced(conn, user: User, report_id: str, start, end, site, include_sample) -> tuple[dict, dict]:
    trace = TracingConn(conn)
    result = lib.run(trace, report_id, start, end, site, include_sample, user.full_name, get_settings().data_mode)
    period = result["period"]
    return result, report_lineage(conn, trace, date.fromisoformat(period["start"]), date.fromisoformat(period["end"]))


@router.get("/lineage/report/{report_id}")
def lineage_report(report_id: str, start: date | None = None, end: date | None = None, site: str | None = Query(None, max_length=60),
                   include_sample: bool = False, user: User = Depends(active_user), conn=Depends(get_conn)) -> dict:
    return run(lambda: _traced(conn, user, report_id, start, end, site, include_sample)[1])


@router.get("/lineage/tag/{device}/{tag}")
def lineage_tag(device: str, tag: str, start: date, end: date, _u: User = Depends(active_user), conn=Depends(get_conn)) -> dict:
    if end < start or (end - start).days > 366:
        raise HTTPException(422, "Choose a period of at most a year")
    return run(lambda: LineageRepo(conn).day(device, tag, start, end))


@router.get("/lineage/reading/{device}/{tag}")
def lineage_reading(device: str, tag: str, at: datetime, _u: User = Depends(active_user), conn=Depends(get_conn)) -> dict:
    if at.tzinfo is None:
        raise HTTPException(422, "at needs a time zone")
    return run(lambda: LineageRepo(conn).reading(device, tag, at))


@router.get("/report-snapshots")
def snapshots(_u: User = Depends(active_user), conn=Depends(get_conn)) -> list[dict]:
    return SnapshotRepo(conn).list()


@router.post("/report-snapshots", status_code=201)
def add_snapshot(body: SnapshotBody, user: User = Depends(require("workflow.start")), conn=Depends(get_conn)) -> dict:
    def make():
        result, lineage = _traced(conn, user, body.report_id, body.start, body.end, body.site, body.include_sample)
        return SnapshotRepo(conn).create(body.report_id, body.model_dump(), result, lineage, user.username)
    return run(make)


@router.get("/report-snapshots/{ref}")
def snapshot(ref: str, _u: User = Depends(active_user), conn=Depends(get_conn)) -> dict:
    return run(lambda: SnapshotRepo(conn).get(ref))


# ---------------------------------------------------------------- reconciliation (task 7) and quality run (task 6)
def export_root() -> Path:
    root = Path(get_settings().mirrant_export_dir)
    return root if root.is_absolute() else (PROJECT_ROOT / "backend" / root).resolve()


@router.get("/reconciliation")
def reconciliation(_u: User = Depends(active_user), conn=Depends(get_conn)) -> dict:
    repo = ReconRepo(conn)
    return {"balance": repo.balance(), "runs": repo.runs(), "files_here": export_root().is_dir()}


@router.get("/reconciliation/{run_id}")
def reconciliation_run(run_id: int, _u: User = Depends(active_user), conn=Depends(get_conn)) -> dict:
    return run(lambda: ReconRepo(conn).run(run_id))


def _reconcile_now(actor: str) -> None:
    from ..services.reconcile import reconcile
    try:
        with _conn() as conn:
            if conn.execute("select pg_try_advisory_xact_lock(7360, 7) ok").fetchone()["ok"]:
                reconcile(conn, export_root(), actor)
    except Exception:
        log.exception("reconciliation failed")


@router.post("/reconciliation/run", status_code=202)
def start_reconciliation(tasks: BackgroundTasks, user: User = Depends(require("quality.manage"))) -> dict:
    if not export_root().is_dir():
        raise HTTPException(409, "The original Mirrant files are not on this server")
    tasks.add_task(_reconcile_now, user.username)
    return {"started": True}


@router.post("/reconciliation/match", status_code=201)
def match_source(source: str = Query(pattern=r"^[a-z][a-z0-9_]{2,40}$"), tolerance_pct: float = Query(ge=0, le=50),
                 text: str = Depends(read_text), user: User = Depends(require("quality.manage")), conn=Depends(get_conn)) -> dict:
    if source == "mirrant_csv":
        raise HTTPException(422, "Choose another name for this source")
    return run(lambda: match(conn, text, source, tolerance_pct, user.username))


@router.post("/quality/run", status_code=202)
def run_quality(tasks: BackgroundTasks, _u: User = Depends(require("quality.manage"))) -> dict:
    from ..services.quality import run_if_needed

    def now() -> None:
        try:
            with _conn() as conn:
                run_if_needed(conn, force=True)
        except Exception:
            log.exception("quality check failed")
    tasks.add_task(now)
    return {"started": True}


# ---------------------------------------------------------------- evidence repository (task 9)
@router.get("/evidence")
def evidence_list(q: str = Query("", max_length=80), _u: User = Depends(active_user), conn=Depends(get_conn)) -> list[dict]:
    like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    return conn.execute(
        """select * from (
             select 'incident' as area, e.id::text as id, i.ref, i.title, f.filename, f.content_type, f.size_bytes, f.sha256, f.scan_status,
                    e.actor, e.at, e.description from wg.evidence_file f join wg.incident_evidence e on e.id = f.evidence_id join wg.incident i on i.id = e.incident_id
             union all
             select 'maintenance', f.id::text, r.ref, r.title, f.filename, f.content_type, f.size_bytes, f.sha256, f.scan_status, f.uploaded_by, f.created_at, null
             from wg.maintenance_file f join wg.maintenance_record r on r.id = f.record_id
             union all
             select 'form', f.id::text, s.ref, t.name, f.filename, f.content_type, f.size_bytes, f.sha256, f.scan_status, f.created_by, f.created_at, f.field
             from wg.form_file f join wg.form_submission s on s.id = f.submission_id join wg.form_template t on t.id = s.template_id
             union all
             select 'document', d.ref, d.ref, d.title, d.filename, 'application/pdf', d.size_bytes, d.sha256, d.scan_status, d.created_by, d.created_at, d.kind
             from wg.document d
             union all
             select 'dpr', w.ref, w.ref, w.title, p.filename, p.content_type, p.size_bytes, p.sha256, p.scan_status, p.created_by, p.created_at, p.purpose
             from wg.dpr p join wg.workflow_instance w on w.id = p.workflow_id) x
           where %s = '%%' or concat_ws(' ', ref, title, filename, actor, sha256) ilike %s order by at desc limit 300""", (like if q else "%", like)).fetchall()


# ---------------------------------------------------------------- documents (task 10)
class FieldBody(Body):
    name: str = Field(max_length=60)
    value: str = Field(min_length=1, max_length=2000)
    page: int = Field(ge=1)
    quote: str = Field(min_length=1, max_length=500)


class Decide(Body):
    status: Literal["confirmed", "corrected", "rejected"]
    final_value: str | None = Field(default=None, max_length=2000)


@router.get("/documents")
def documents(_u: User = Depends(active_user), conn=Depends(get_conn)) -> list[dict]:
    return DocumentRepo(conn).list()


async def _document_file(request: Request, filename: str = Query(min_length=1, max_length=200)) -> dict:
    return await read_upload(request, filename)


@router.post("/documents", status_code=201)
def add_document(kind: str = Query(pattern="^(dpr|order|inspection_report|other)$"), title: str = Query(min_length=3, max_length=200),
                 file: dict = Depends(_document_file), user: User = Depends(require("workflow.start")), conn=Depends(get_conn)) -> dict:
    return run(lambda: DocumentRepo(conn).add(kind, title.strip(), file, user.username))


@router.get("/documents/{ref}")
def document(ref: str, _u: User = Depends(active_user), conn=Depends(get_conn)) -> dict:
    return run(lambda: DocumentRepo(conn).get(ref))


@router.get("/documents/{ref}/file")
def document_file(ref: str, user: User = Depends(active_user), conn=Depends(get_conn)) -> Response:
    return file_response(conn, run(lambda: DocumentRepo(conn).file(ref)), user, "document", ref)


@router.post("/documents/{ref}/extract")
def extract(ref: str, user: User = Depends(require("workflow.start")), llm=Depends(get_llm), conn=Depends(get_conn)) -> dict:
    call, model = llm
    return run(lambda: DocumentRepo(conn).extract(ref, call, model, user.username))


@router.post("/documents/{ref}/fields", status_code=201)
def add_field(ref: str, body: FieldBody, user: User = Depends(require("workflow.start")), conn=Depends(get_conn)) -> dict:
    return run(lambda: DocumentRepo(conn).add_field(ref, body.name, body.value, body.page, body.quote, user.username))


@router.post("/documents/{ref}/fields/{field_id}")
def decide_field(ref: str, field_id: str, body: Decide, user: User = Depends(require("workflow.review")), conn=Depends(get_conn)) -> dict:
    return run(lambda: DocumentRepo(conn).decide(ref, field_id, body.status, body.final_value, user.username))
