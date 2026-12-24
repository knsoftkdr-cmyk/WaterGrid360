"""SLA and escalation API. Anyone signed in can read; changing a policy needs sla.manage (administrators)."""
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from ..services.auth import User
from ..services.sla import KINDS, LEVELS, SlaError, SlaRepo
from .deps import get_sla_repo, require

router = APIRouter(prefix="/api/v1/sla", tags=["sla"])


class Policy(BaseModel):
    response_minutes: int | None = Field(default=None, ge=1, le=525600)
    resolution_minutes: int = Field(ge=1, le=525600)
    warn_minutes: int = Field(ge=1, le=525600)
    escalate_after_minutes: int = Field(ge=0, le=525600)
    escalate_admin_after_minutes: int = Field(ge=0, le=525600)


@router.get("/policies")
def policies(repo: SlaRepo = Depends(get_sla_repo)) -> list[dict]:
    return repo.policies()


@router.put("/policies/{kind}/{level}")
def set_policy(kind: str, level: str, body: Policy, user: User = Depends(require("sla.manage")),
               repo: SlaRepo = Depends(get_sla_repo)) -> dict:
    if kind not in KINDS or level not in LEVELS:
        raise HTTPException(404, "Unknown policy")
    try:
        row = repo.set_policy(kind, level, user.username, body.model_dump())
    except SlaError as exc:
        raise HTTPException(422, str(exc)) from exc
    if row is None:
        raise HTTPException(404, "Unknown policy")
    return row


@router.get("/items")
def items(kind: str | None = Query(default=None, pattern="^(incident|work_order|maintenance|complaint)$"),
          status: str | None = Query(default=None, pattern="^(on_track|due_soon|overdue|breached)$"),
          assigned_to: str | None = None, repo: SlaRepo = Depends(get_sla_repo)) -> list[dict]:
    return repo.open_items(kind, status, assigned_to)


@router.get("/summary")
def summary(days: int = Query(default=30, ge=1, le=365), repo: SlaRepo = Depends(get_sla_repo)) -> dict:
    return repo.summary(days)


@router.get("/escalations")
def escalations(repo: SlaRepo = Depends(get_sla_repo)) -> list[dict]:
    return repo.escalations()
