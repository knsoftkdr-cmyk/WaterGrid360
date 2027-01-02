"""Pipeline network API, mounted under /api/v1 by registry.py."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from ..services.auth import User
from ..services.pipelines import NetworkError, NetworkRepo
from .deps import active_user, require, tenant_conn

router = APIRouter()


def get_network_repo(request: Request):
    with tenant_conn(request) as conn:
        yield NetworkRepo(conn)


class Body(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)


class Import(Body):
    source_ref: str = Field(min_length=3, max_length=200)
    collection: dict


class Draw(Body):
    source_ref: str = Field(min_length=3, max_length=200)
    reason: str = Field(min_length=5, max_length=500)  # why it is drawn by hand
    geometry: dict
    properties: dict


class Review(Body):
    ids: list[UUID] = Field(min_length=1, max_length=2000)
    action: Literal["verify", "reject", "retire"]
    note: str | None = Field(None, max_length=500)


def _run(fn, *args):
    try:
        return fn(*args)
    except NetworkError as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/map/network")
def features(user: User = Depends(active_user), repo: NetworkRepo = Depends(get_network_repo)) -> list[dict]:
    return repo.features(user.can("assets.manage") or user.can("location.verify"))


@router.post("/map/network/import", status_code=201)
def import_survey(body: Import, user: User = Depends(require("assets.manage")), repo: NetworkRepo = Depends(get_network_repo)):
    return _run(repo.import_geojson, user.username, body.collection, body.source_ref)


@router.post("/map/network", status_code=201)
def draw(body: Draw, user: User = Depends(require("assets.manage")), repo: NetworkRepo = Depends(get_network_repo)):
    return _run(repo.draw, user.username, body.geometry, {**body.properties, "note": body.reason}, body.source_ref)


@router.post("/map/network/review")
def review(body: Review, user: User = Depends(require("location.verify")), repo: NetworkRepo = Depends(get_network_repo)):
    return _run(repo.review, user.username, [str(i) for i in body.ids], body.action, body.note)


@router.post("/map/network/{feature_id}/delete")
def delete(feature_id: UUID, user: User = Depends(require("assets.manage")), repo: NetworkRepo = Depends(get_network_repo)):
    return _run(repo.delete, user.username, str(feature_id))
