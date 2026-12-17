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
    start: datetime | None = None,
    end: datetime | None = None,
    hourly: bool = False,
    daily: bool = False,
    repo: TelemetryRepo = Depends(get_telemetry_repo),
) -> dict:
    if start and end:
        # custom range chosen on the chart (both carry a time zone)
        if start.tzinfo is None or end.tzinfo is None or end <= start:
            raise HTTPException(status_code=422, detail="End must be after start")
        hours = (end - start).total_seconds() / 3600
    else:
        end = end or repo.data_end(get_settings().data_mode)
    result = repo.series(device_code, tag_code, hours, end=end, hourly=hourly, daily=daily)
    if result is None:
        raise HTTPException(status_code=404, detail=f"Tag {tag_code} not found on {device_code}")
    return result
