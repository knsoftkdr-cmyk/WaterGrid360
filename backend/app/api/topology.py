"""Task 069 API, mounted under /api/v1 by registry.py."""

from fastapi import APIRouter, Depends, HTTPException, Request

from ..services import topology
from .deps import active_user, tenant_conn

router = APIRouter(dependencies=[Depends(active_user)])


def get_conn(request: Request):
    with tenant_conn(request) as conn:
        yield conn


@router.get("/map/topology")
def overview(conn=Depends(get_conn)) -> dict:
    return topology.overview(conn)


@router.get("/incidents/{ref}/impact")
def impact(ref: str, conn=Depends(get_conn)) -> dict:
    found = topology.impact(conn, ref)
    if found is None:
        raise HTTPException(404, "Incident not found")
    return found
