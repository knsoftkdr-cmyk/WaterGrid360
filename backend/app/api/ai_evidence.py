"""GET /api/v1/ai/evidence: any signed-in user, limited to their tenant."""

from fastapi import APIRouter, Depends, Query, Request
from pydantic import AwareDatetime

from ..services.ai_evidence import evidence
from .deps import tenant_conn

router = APIRouter(tags=["explainable AI"])


def get_conn(request: Request):
    with tenant_conn(request) as conn:
        yield conn


@router.get("/ai/evidence")
def read(device: list[str] = Query(default=[], max_length=6), site: str | None = Query(default=None, max_length=60),
         incident: str | None = Query(default=None, max_length=40), until: AwareDatetime | None = None,
         conn=Depends(get_conn)) -> list[dict]:
    return evidence(conn, device, site, incident, until)
