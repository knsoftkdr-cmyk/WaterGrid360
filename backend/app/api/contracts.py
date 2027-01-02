"""/api/v1/maintenance/contracts. Signed-in users read; engineers and admins (incident.assign) manage; field staff
(incident.work) record visits, which an engineer then approves through the existing maintenance review."""

from datetime import date
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from ..services.auth import User
from ..services.contracts import CONTRACT_COLUMNS, CONTRACTOR_COLUMNS, ContractError, ContractRepo, read_table
from ..services.maintenance import MaintenanceError
from .deps import active_user, require, tenant_conn

router = APIRouter(prefix="/contracts", tags=["contractors and AMC"], dependencies=[Depends(active_user)])
MAX_FILE = 5 * 1024 * 1024
MAGIC = {b"%PDF-": "application/pdf", b"\xff\xd8\xff": "image/jpeg", b"\x89PNG\r\n": "image/png"}


def get_repo(request: Request):
    with tenant_conn(request) as conn:
        yield ContractRepo(conn)


class Body(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


class Contractor(Body):
    name: str = Field(min_length=2, max_length=150)
    contact_person: str = Field(min_length=2, max_length=100)
    phone: str = Field(pattern=r"^[0-9+() -]{7,20}$")
    email: str | None = Field(None, max_length=150, pattern=r"^$|^[^@\s]+@[^@\s]+\.[^@\s]+$")
    active: bool = True


class Contract(Body):
    contractor_id: UUID
    kind: str = Field(pattern="^(amc|warranty)$")
    number: str = Field(min_length=1, max_length=80)
    start_date: date
    end_date: date
    dlp_end: date | None = None
    responsibilities: str | None = Field(None, max_length=2000)
    frequency_days: int | None = Field(None, ge=1, le=3650)
    first_service: date | None = None
    amount: float | None = Field(None, ge=0, lt=1e12)
    sla_days: int = Field(0, ge=0, le=90)
    sla_terms: str | None = Field(None, max_length=2000)
    officer: str = Field(min_length=2, max_length=60)
    assets: list[str] = Field(min_length=1, max_length=50)
    renews: UUID | None = None


class Visit(Body):
    schedule_id: UUID
    technician: str = Field(min_length=2, max_length=100)
    visit_at: AwareDatetime
    outcome: str = Field(pattern="^(completed|partial|not_possible)$")
    work: str = Field(min_length=10, max_length=2000)
    spare_refs: list[str] = Field(default_factory=list, max_length=20)


class Rows(Body):
    rows: list[dict] = Field(min_length=1, max_length=500)


def _run(fn, *args):
    try:
        return fn(*args)
    except ContractError as exc:
        raise HTTPException(exc.status, str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except (MaintenanceError, ValueError) as exc:
        raise HTTPException(409, str(exc)) from exc


def _media(data: bytes) -> str:
    kind = next((t for m, t in MAGIC.items() if data.startswith(m)), None)
    if not kind or len(data) > MAX_FILE:
        raise HTTPException(415, "Attach a PDF, JPEG or PNG of at most 5 MB")
    return kind


def _file(data: bytes, media: str, name: str) -> Response:
    return Response(data, media_type=media, headers={"Content-Disposition": f'attachment; filename="{name}"',
                                                     "X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"})


async def _read(request: Request) -> bytes:
    data = bytearray()
    async for chunk in request.stream():
        data += chunk
        if len(data) > MAX_FILE:
            raise HTTPException(413, "The file is larger than 5 MB")
    return bytes(data)


@router.get("")
def overview(user: User = Depends(active_user), repo: ContractRepo = Depends(get_repo)) -> dict:
    return {**repo.overview(), "options": repo.options(),
            "can": {"manage": user.can("incident.assign"), "work": user.can("incident.work")}}


@router.post("/contractors", status_code=201)
def add_contractor(body: Contractor, user: User = Depends(require("incident.assign")), repo: ContractRepo = Depends(get_repo)):
    return {"id": _run(repo.save_contractor, user.username, None, {**body.model_dump(), "email": body.email or None})}


@router.put("/contractors/{contractor_id}")
def edit_contractor(contractor_id: UUID, body: Contractor, user: User = Depends(require("incident.assign")),
                    repo: ContractRepo = Depends(get_repo)):
    return {"id": _run(repo.save_contractor, user.username, str(contractor_id), {**body.model_dump(), "email": body.email or None})}


@router.post("", status_code=201)
def add_contract(body: Contract, user: User = Depends(require("incident.assign")), repo: ContractRepo = Depends(get_repo)):
    data = {**body.model_dump(exclude={"renews"}), "contractor_id": str(body.contractor_id)}
    return {"id": _run(repo.save_contract, user.username, data, str(body.renews) if body.renews else None)}


@router.post("/{contract_id}/documents", status_code=201)
async def add_document(contract_id: UUID, request: Request, filename: str = Query(max_length=150),
                       user: User = Depends(require("incident.assign")), repo: ContractRepo = Depends(get_repo)):
    data = await _read(request)
    safe = "".join(c for c in filename if c.isalnum() or c in "._- ") or "document"
    _run(repo.add_document, user.username, str(contract_id), safe, _media(data), data)
    return {"ok": True}


@router.get("/documents/{document_id}")
def document(document_id: UUID, repo: ContractRepo = Depends(get_repo)) -> Response:
    row = repo.conn.execute("select filename, media_type, data from wg.contract_document where id = %s", (document_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Document not found")
    return _file(bytes(row["data"]), row["media_type"], row["filename"])


@router.post("/{contract_id}/visits", status_code=201)
def add_visit(contract_id: UUID, body: Visit, user: User = Depends(require("incident.work")),
              repo: ContractRepo = Depends(get_repo)):
    return {"record": _run(repo.visit, user.username, str(contract_id), str(body.schedule_id), body.model_dump())}


@router.get("/template/{kind}")
def template(kind: str) -> Response:
    from openpyxl import Workbook

    columns = {"contractors": CONTRACTOR_COLUMNS, "contracts": CONTRACT_COLUMNS}.get(kind)
    if not columns:
        raise HTTPException(404, "Not found")
    book = Workbook()
    book.active.append(columns)
    out = __import__("io").BytesIO()
    book.save(out)
    return _file(out.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", f"{kind}-template.xlsx")


@router.post("/import/{kind}/preview")
async def preview(kind: str, request: Request, filename: str = Query(max_length=150),
                  user: User = Depends(require("incident.assign")), repo: ContractRepo = Depends(get_repo)):
    columns = {"contractors": CONTRACTOR_COLUMNS, "contracts": CONTRACT_COLUMNS}.get(kind)
    if not columns:
        raise HTTPException(404, "Not found")
    data = await _read(request)
    return {"rows": _run(repo.check_import, kind, _run(read_table, data, filename, columns))}


@router.post("/import/{kind}/commit")
def commit(kind: str, body: Rows, user: User = Depends(require("incident.assign")), repo: ContractRepo = Depends(get_repo)):
    if kind not in ("contractors", "contracts"):
        raise HTTPException(404, "Not found")
    return {"saved": _run(repo.commit_import, user.username, kind, body.rows)}
