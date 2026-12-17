from datetime import datetime
from fastapi import APIRouter, Depends, HTTPException, Query

from ..config import get_settings

from ..services.telemetry_repo import TelemetryRepo
from .deps import get_telemetry_repo

router = APIRouter(prefix="/api/v1", tags=["telemetry"])


@router.get("/latest")
def latest(at: datetime | None = Query(None, description="Past moment for replay (default: now)"),
           repo: TelemetryRepo = Depends(get_telemetry_repo)) -> list[dict]:
    return repo.at(at) if at else repo.latest()


@router.get("/devices/{device_code}/tags/{tag_code}/series")
def series(
    device_code: str,
    tag_code: str,
    hours: float = Query(24, gt=0, le=24 * 400),
    end: datetime | None = Query(None, description="Window end (default: latest data)"),
    repo: TelemetryRepo = Depends(get_telemetry_repo),
) -> dict:
    result = repo.series(device_code, tag_code, hours, end=end or repo.data_end(get_settings().data_mode))
    if result is None:
        raise HTTPException(status_code=404, detail=f"Tag {tag_code} not found on {device_code}")
    return result
