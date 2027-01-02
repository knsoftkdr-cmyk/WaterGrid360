"""/api/v1/maintenance/dpr. Signed-in users read; incident.assign prepares; incident.approve reviews and sets rules."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, ConfigDict, Field

from ..services.auth import User
from ..services.dpr import DprError, DprRepo, extract
from ..services.sop import SopError, read_pages
from .deps import active_user, require, tenant_conn
from .sop import _caller

router = APIRouter(prefix="/dpr", tags=["DPR"], dependencies=[Depends(active_user)])
MAX_FILE = 20 * 1024 * 1024
MAGIC = {b"%PDF-": "application/pdf", b"\xff\xd8\xff": "image/jpeg", b"\x89PNG\r\n": "image/png"}


def get_repo(request: Request):
    with tenant_conn(request) as conn:
        yield DprRepo(conn)


class Body(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


class Value(Body):
    kind: str = Field(pattern="^(parameter|assumption|cost|contingency)$")
    name: str = Field(min_length=2, max_length=200)
    value: str = Field(min_length=1, max_length=500)
    unit: str | None = Field(None, max_length=30)
    page: int | None = Field(None, ge=1, le=5000)


class Justify(Body):
    name: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=5, max_length=1000)


class Review(Body):
    approve: bool
    note: str | None = Field(None, max_length=500)


class Rule(Body):
    item_pct: float = Field(ge=0, le=1000)
    total_pct: float = Field(ge=0, le=1000)
    contingency_pct: float = Field(ge=0, le=100)
    rule_reference: str = Field(min_length=3, max_length=200)


def _run(fn, *args):
    try:
        return fn(*args)
    except DprError as exc:
        raise HTTPException(exc.status, str(exc)) from exc


@router.get("")
def overview(user: User = Depends(active_user), repo: DprRepo = Depends(get_repo)) -> dict:
    return {**repo.overview(), "can": {"prepare": user.can("incident.assign"), "approve": user.can("incident.approve"),
                                       "name": user.username}}


@router.post("/files", status_code=201)
async def upload(request: Request, filename: str = Query(max_length=150), kind: str = Query("dpr", pattern="^(dpr|drawing|supporting)$"),
                 scheme_id: str = "", title: str = Query("", max_length=200), version_id: str | None = None,
                 user: User = Depends(require("incident.assign")), repo: DprRepo = Depends(get_repo)) -> dict:
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_FILE:
            raise HTTPException(413, "The file is larger than 20 MB")
    data = bytes(data)
    media = next((t for m, t in MAGIC.items() if data.startswith(m)), None)
    if not media or (kind == "dpr" and media != "application/pdf"):
        raise HTTPException(415, "A DPR must be a PDF; drawings and supporting files may be PDF, JPEG or PNG")
    if not version_id and len(title.strip()) < 3:
        raise HTTPException(422, "Give the document a title")
    safe = "".join(c for c in filename if c.isalnum() or c in "._- ") or "document"

    def work():
        out = _run(repo.upload, user.username, scheme_id, title.strip(), kind, safe, media, data, version_id)
        if kind == "dpr" and out["new"]:  # extracted once and saved; the upload stays even if this fails
            call = _caller()
            if call is None:
                out["note"] = "AI is not configured. Enter the values by hand."
            else:
                try:
                    items, note = extract(read_pages(data), call)
                except (SopError, DprError) as exc:
                    items, note = [], str(exc)
                except Exception:
                    items, note = [], "Extraction failed. Enter the values by hand."
                _run(repo.save_extraction, user.username, out["version_id"], items, note)
        return out

    return await run_in_threadpool(work)


@router.get("/files/{file_id}")
def download(file_id: UUID, repo: DprRepo = Depends(get_repo)) -> Response:
    row = repo.conn.execute("select filename, media_type, data from wg.dpr_file where id = %s", (file_id,)).fetchone()
    if not row:
        raise HTTPException(404, "File not found")
    return Response(bytes(row["data"]), media_type=row["media_type"], headers={
        "Content-Disposition": f'attachment; filename="{row["filename"]}"', "X-Content-Type-Options": "nosniff"})


@router.post("/versions/{vid}/values", status_code=201)
def add_value(vid: UUID, body: Value, user: User = Depends(require("incident.assign")), repo: DprRepo = Depends(get_repo)):
    _run(repo.value, user.username, str(vid), None, body.model_dump())
    return {"ok": True}


@router.put("/versions/{vid}/values/{value_id}")
def edit_value(vid: UUID, value_id: UUID, body: Value, user: User = Depends(require("incident.assign")), repo: DprRepo = Depends(get_repo)):
    _run(repo.value, user.username, str(vid), str(value_id), body.model_dump())
    return {"ok": True}


@router.delete("/versions/{vid}/values/{value_id}")
def delete_value(vid: UUID, value_id: UUID, user: User = Depends(require("incident.assign")), repo: DprRepo = Depends(get_repo)):
    _run(repo.value, user.username, str(vid), str(value_id), None)
    return {"ok": True}


@router.post("/versions/{vid}/submit")
def submit(vid: UUID, user: User = Depends(require("incident.assign")), repo: DprRepo = Depends(get_repo)):
    _run(repo.submit, user.username, str(vid))
    return {"ok": True}


@router.post("/versions/{vid}/review")
def review(vid: UUID, body: Review, user: User = Depends(require("incident.approve")), repo: DprRepo = Depends(get_repo)):
    _run(repo.review, user.username, str(vid), body.approve, body.note or None)
    return {"ok": True}


@router.post("/versions/{vid}/justifications")
def justify(vid: UUID, body: Justify, user: User = Depends(require("incident.assign")), repo: DprRepo = Depends(get_repo)):
    _run(repo.justify, user.username, str(vid), body.name, body.text)
    return {"ok": True}


@router.get("/compare")
def comparison(base: UUID, revised: UUID, repo: DprRepo = Depends(get_repo)) -> dict:
    return _run(repo.comparison, str(base), str(revised))


@router.put("/rules/{scheme_id}")
def rule(scheme_id: UUID, body: Rule, user: User = Depends(require("incident.approve")), repo: DprRepo = Depends(get_repo)):
    _run(repo.set_rule, user.username, str(scheme_id), body.model_dump())
    return {"ok": True}
