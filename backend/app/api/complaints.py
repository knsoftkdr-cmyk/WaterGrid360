"""Staff side of citizen complaints. Contains personal data, so every call needs a signed-in user who can work on
incidents. Anyone who opens a complaint's contact details is recorded in the audit log."""
from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, ConfigDict, Field

from ..services.auth import User
from ..services.complaints import ComplaintError, ComplaintService
from .deps import get_complaint_service, require

router = APIRouter(prefix="/api/v1/complaints", tags=["complaints"])
WORK = Depends(require("incident.work"))


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Triage(Body):
    assigned_to: str = Field(min_length=1, max_length=80)
    priority: str | None = Field(default=None, pattern="^(low|medium|high|critical)$")
    site_code: str | None = Field(default=None, max_length=40)
    note: str | None = Field(default=None, max_length=1000)


class Progress(Body):
    note: str | None = Field(default=None, max_length=500)


class Note(Body):
    text: str = Field(min_length=3, max_length=1000)
    public: bool = False


class Closing(Body):
    note: str = Field(min_length=10, max_length=1000)


class NewIncident(Body):
    title: str | None = Field(default=None, min_length=3, max_length=200)


def _run(fn):
    try:
        out = fn()
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ComplaintError as exc:
        raise HTTPException(409, str(exc)) from exc
    if out is None:
        raise HTTPException(404, "Complaint not found")
    return out


def _mine_or_lead(svc: ComplaintService, ref: str, user: User) -> None:
    c = _run(lambda: svc.get(ref))
    if not user.can("incident.assign") and (c["assigned_to"] or "").lower() != user.username.lower():
        raise HTTPException(403, "Only the person this complaint is assigned to, or an engineer, can do this")


@router.get("")
def list_complaints(status: str | None = Query(default="open", pattern="^(open|new|assigned|in_progress|resolved|rejected)?$"),
                    mine: bool = False, user: User = WORK, svc: ComplaintService = Depends(get_complaint_service)) -> list[dict]:
    return svc.list(status or None, user.username if mine else None)


@router.get("/{ref}")
def get_complaint(ref: str, user: User = WORK, svc: ComplaintService = Depends(get_complaint_service)) -> dict:
    c = _run(lambda: svc.get(ref))
    svc.audit_contact_view(user.username, ref)
    return c


@router.post("/{ref}/triage")
def triage(ref: str, body: Triage, user: User = Depends(require("incident.assign")),
           svc: ComplaintService = Depends(get_complaint_service)) -> dict:
    return _run(lambda: svc.triage(ref, user.username, body.assigned_to, body.priority, body.site_code, body.note))


@router.post("/{ref}/progress")
def progress(ref: str, body: Progress, user: User = WORK, svc: ComplaintService = Depends(get_complaint_service)) -> dict:
    _mine_or_lead(svc, ref, user)
    return _run(lambda: svc.progress(ref, user.username, body.note or None))


@router.post("/{ref}/notes")
def note(ref: str, body: Note, user: User = WORK, svc: ComplaintService = Depends(get_complaint_service)) -> dict:
    _mine_or_lead(svc, ref, user)
    return _run(lambda: svc.add_note(ref, user.username, body.text, body.public))


@router.post("/{ref}/resolve")
def resolve(ref: str, body: Closing, user: User = WORK, svc: ComplaintService = Depends(get_complaint_service)) -> dict:
    _mine_or_lead(svc, ref, user)
    return _run(lambda: svc.finish(ref, user.username, "resolved", body.note))


@router.post("/{ref}/reject")
def reject(ref: str, body: Closing, user: User = Depends(require("incident.assign")),
           svc: ComplaintService = Depends(get_complaint_service)) -> dict:
    return _run(lambda: svc.finish(ref, user.username, "rejected", body.note))


@router.post("/{ref}/incident")
def open_incident(ref: str, body: NewIncident, user: User = Depends(require("incident.create")),
                  svc: ComplaintService = Depends(get_complaint_service)) -> dict:
    if not user.can("incident.assign"):
        raise HTTPException(403, "Only an engineer can open an incident from a complaint")
    return _run(lambda: svc.open_incident(ref, user.username, body.title))


@router.get("/photos/{photo_id}")
def photo(photo_id: str, user: User = WORK, svc: ComplaintService = Depends(get_complaint_service)) -> Response:
    p = svc.photo(photo_id)
    if p is None:
        raise HTTPException(404, "Photo not found")
    return Response(bytes(p["data"]), media_type="image/jpeg", headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
        "Content-Disposition": 'inline; filename="complaint-photo.jpg"'})
