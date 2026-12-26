from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from ..config import get_settings
from ..services.analytics import AnalyticsRepo, ist_day
from ..services.anomalies import anomalies
from ..services.auth import User
from ..services.forecast import next_day
from .deps import active_user, get_analytics_repo

router = APIRouter(prefix="/api/v1", tags=["analytics"])


@router.get("/analytics/operations")
def operations(days: int = Query(7, ge=1, le=31), repo: AnalyticsRepo = Depends(get_analytics_repo)) -> dict:
    """Daily energy, volume, kWh/m³, pumping hours, bulk deliveries, water balance and reservoir levels."""
    return repo.operations(days, get_settings().data_mode)


@router.get("/analytics/forecast")
def forecast(repo: AnalyticsRepo = Depends(get_analytics_repo)) -> dict:
    """Next-day energy and water forecast from past days."""
    return next_day(repo, get_settings().data_mode)


@router.get("/analytics/anomalies")
def unusual_readings(repo: AnalyticsRepo = Depends(get_analytics_repo)) -> dict:
    """Sensors whose last complete day is far from their own usual (fixed rules, no AI)."""
    last_day = ist_day(repo._end(get_settings().data_mode)) - timedelta(days=1)
    return anomalies(repo.conn, last_day)


@router.get("/analytics/operations.xlsx")
def operations_report(days: int = Query(7, ge=1, le=31), user: User = Depends(active_user),
                      repo: AnalyticsRepo = Depends(get_analytics_repo)) -> Response:
    """The same figures as the page, as an Excel report with a summary, water balance and per-station sheets."""
    try:
        from ..services.report import operations_workbook
        ops = repo.operations(days, get_settings().data_mode)
        data = operations_workbook(ops, user.full_name, datetime.now(timezone.utc).isoformat(timespec="minutes"))
    except ModuleNotFoundError as exc:
        raise HTTPException(503, "Excel export needs openpyxl: run pip install -r requirements.txt") from exc
    name = f"WaterGrid360_operations_{ops['window']['first_day']}_to_{ops['window']['last_day']}.xlsx"
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})
