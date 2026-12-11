from fastapi import APIRouter, Depends, HTTPException

from ..config import get_settings
from ..services.registry_repo import RegistryRepo
from .deps import get_registry_repo

router = APIRouter(prefix="/api/v1", tags=["registry"])


@router.get("/summary")
def summary(repo: RegistryRepo = Depends(get_registry_repo)) -> dict:
    return {**repo.summary(), "data_mode": get_settings().data_mode}


@router.get("/sites")
def list_sites(repo: RegistryRepo = Depends(get_registry_repo)) -> list[dict]:
    return repo.list_sites()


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
