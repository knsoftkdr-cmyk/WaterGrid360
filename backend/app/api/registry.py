from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..config import get_settings
from ..services.registry_repo import RegistryRepo
from ..services.auth import User
from .deps import get_registry_repo, require

router = APIRouter(prefix="/api/v1", tags=["registry"])


@router.get("/summary")
def summary(repo: RegistryRepo = Depends(get_registry_repo)) -> dict:
    return {**repo.summary(), "data_mode": get_settings().data_mode}


@router.get("/usage")
def usage(repo: RegistryRepo = Depends(get_registry_repo)) -> dict:
    """Read-only counts for the Overview Usage card."""
    return repo.usage()


@router.get("/sites")
def list_sites(repo: RegistryRepo = Depends(get_registry_repo)) -> list[dict]:
    return repo.list_sites()


class Location(BaseModel):
    # the scheme lies around Tadipatri; a wider box still catches typing mistakes such as swapped lat/lon
    lat: float = Field(ge=13.5, le=16.5)
    lon: float = Field(ge=76.5, le=79.5)
    source: str = Field("surveyed", pattern="^(surveyed|approximate)$")
    note: str | None = Field(default=None, max_length=300)


@router.get("/map/sites")
def map_sites(repo: RegistryRepo = Depends(get_registry_repo)) -> list[dict]:
    return repo.map_sites()


@router.patch("/sites/{code}/location")
def set_location(code: str, body: Location, user: User = Depends(require("assets.manage")),
                 repo: RegistryRepo = Depends(get_registry_repo)) -> dict:
    row = repo.set_location(code, body.lat, body.lon, body.source, body.note, user.username)
    if row is None:
        raise HTTPException(404, f"Site {code} not found")
    return row


@router.get("/sites/{code}")
def get_site(code: str, repo: RegistryRepo = Depends(get_registry_repo)) -> dict:
    site = repo.get_site(code)
    if site is None:
        raise HTTPException(status_code=404, detail=f"Site {code} not found")
    return site


@router.get("/devices/{code}/tags")
def list_tags(code: str, repo: RegistryRepo = Depends(get_registry_repo)) -> list[dict]:
    return repo.list_tags(code)


@router.get("/devices")
def list_devices(repo: RegistryRepo = Depends(get_registry_repo)) -> list[dict]:
    return repo.list_devices()


@router.get("/devices/{code}")
def get_device(code: str, repo: RegistryRepo = Depends(get_registry_repo)) -> dict:
    device = repo.get_device(code)
    if device is None:
        raise HTTPException(status_code=404, detail=f"Device {code} not found")
    return device
