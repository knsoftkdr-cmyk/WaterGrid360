import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import __version__
from .api import (
    activity, agents, alerts, analytics, auth, certificates, health, hr,
    complaints, incidents, maintenance, monitoring, platform, public, sla, quality, registry, reports, telemetry,
)
from .api import location
from .api.deps import active_user
from .config import get_settings
from .db import close_pool, get_pool
from .services.monitoring import record_run


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    tasks = []
    if settings.database_configured and settings.alert_interval_minutes > 0:
        tasks.append(asyncio.create_task(_alert_loop(settings.alert_interval_minutes * 60, settings.data_mode)))
    if settings.database_configured and settings.sla_interval_minutes > 0:
        tasks.append(asyncio.create_task(_sla_loop(settings.sla_interval_minutes * 60)))
    if settings.database_configured and settings.maintenance_interval_minutes > 0:
        tasks.append(asyncio.create_task(_maintenance_loop(settings.maintenance_interval_minutes * 60)))
    if settings.database_configured and settings.source_interval_minutes > 0:
        tasks.append(asyncio.create_task(_source_loop(settings.source_interval_minutes * 60)))
    if settings.database_configured and settings.quality_interval_minutes > 0:
        tasks.append(asyncio.create_task(_quality_loop(settings.quality_interval_minutes * 60)))
    if settings.database_configured and 0 <= settings.daily_report_hour <= 23:
        tasks.append(asyncio.create_task(_daily_report_loop(settings.daily_report_hour, settings.data_mode)))
    yield
    for task in tasks:
        task.cancel()
    close_pool()


log = logging.getLogger("watergrid.alerts")
report_log = logging.getLogger("watergrid.reports")
IST = timezone(timedelta(hours=5, minutes=30))


def _check_alerts(mode: str) -> dict:
    from .services.alerts import AlertEngine

    with get_pool().connection() as conn:
        return AlertEngine(conn, mode).run()


async def _alert_loop(every: float, mode: str) -> None:
    """Check alert rules in the background. Monitoring only: nothing is switched in the field."""
    await asyncio.sleep(20)
    while True:
        try:
            log.info("alerts checked: %s", await asyncio.to_thread(_check_alerts, mode))
            record_run("alerts", True)
        except Exception as exc:  # keep checking even if one run fails
            log.exception("alert check failed")
            record_run("alerts", False, f"{type(exc).__name__}: {exc}")
        await asyncio.sleep(every)


def _check_maintenance() -> dict:
    from .services.maintenance import run_due, send_emails

    with get_pool().connection() as conn:
        from .services.complaints import housekeeping

        done = run_due(conn)
        from .services.testing_calendar import send_reminders

        done["test_reminders"] = send_reminders(conn)
        return {**done, "emails": send_emails(conn), **housekeeping(conn)}


async def _maintenance_loop(every: float) -> None:
    await asyncio.sleep(30)
    while True:
        try:
            log.info("maintenance checked: %s", await asyncio.to_thread(_check_maintenance))
            record_run("maintenance", True)
        except Exception as exc:  # keep checking even if one run fails
            log.exception("maintenance check failed")
            record_run("maintenance", False, f"{type(exc).__name__}: {exc}")
        await asyncio.sleep(every)


def _check_sla() -> dict:
    from .services.sla import SlaRepo

    from .services.maintenance import send_emails
    from .services.rules import RuleRepo
    from .services.workflow import WorkflowRepo

    with get_pool().connection() as conn:
        done = SlaRepo(conn).run()
        conn.commit()  # release the incident row locks before talking to the mail server
        done = {**done, "rules_applied": RuleRepo(conn).apply_due(), "workflow_escalated": WorkflowRepo(conn).escalate_due()}
        conn.commit()
        return {**done, "emails": send_emails(conn)}


async def _sla_loop(every: float) -> None:
    await asyncio.sleep(45)
    while True:
        try:
            log.info("sla checked: %s", await asyncio.to_thread(_check_sla))
            record_run("sla", True)
        except Exception as exc:  # keep checking even if one run fails
            log.exception("sla check failed")
            record_run("sla", False, f"{type(exc).__name__}: {exc}")
        await asyncio.sleep(every)


def _check_quality() -> dict:
    from .services.quality import run_if_needed

    with get_pool().connection() as conn:
        return run_if_needed(conn)


async def _quality_loop(every: float) -> None:
    await asyncio.sleep(90)
    while True:
        try:
            log.info("data quality checked: %s", await asyncio.to_thread(_check_quality))
            record_run("quality", True)
        except Exception as exc:  # keep checking even if one run fails
            log.exception("data quality check failed")
            record_run("quality", False, f"{type(exc).__name__}: {exc}")
        await asyncio.sleep(every)


def _seconds_until(hour: int, now: datetime) -> float:
    """Seconds from now to the next time the IST clock shows hour:00."""
    target = now.replace(hour=hour, minute=0, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return (target - now).total_seconds()


def _make_daily_report(mode: str) -> str:
    from .services.reports import ReportRepo

    with get_pool().connection() as conn:
        done = conn.execute(
            """select 1 from wg.report_run where created_by = 'scheduler' and status = 'done'
               and (created_at at time zone 'Asia/Kolkata')::date = (now() at time zone 'Asia/Kolkata')::date"""
        ).fetchone()
        if done:
            return "already made today"
        user = SimpleNamespace(username="scheduler", full_name="Automatic daily report")
        run = ReportRepo(conn, mode).generate({"kind": "operations", "days": 1}, user)
        return run["title"]


def _refresh_sources() -> int:
    from .services.source_automation import AutoRepo

    with get_pool().connection() as conn:
        return AutoRepo(conn).refresh_all()


async def _source_loop(every: float) -> None:
    """Schedule seasonal assessments, collect sensor readings and prepare risk results for approval."""
    await asyncio.sleep(60)
    while True:
        try:
            log.info("water sources refreshed: %s", await asyncio.to_thread(_refresh_sources))
        except Exception:
            log.exception("water source refresh failed")
        await asyncio.sleep(every)


async def _daily_report_loop(hour: int, mode: str) -> None:
    """Save one Operations report a day in the report history. Nothing is e-mailed."""
    while True:
        await asyncio.sleep(_seconds_until(hour, datetime.now(IST)))
        try:
            report_log.info("daily report: %s", await asyncio.to_thread(_make_daily_report, mode))
        except Exception:  # try again the next day
            report_log.exception("daily report failed")
        await asyncio.sleep(60)


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(title="WaterGrid 360 API", version=__version__, lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_methods=["GET", "POST", "PATCH", "PUT", "DELETE"],
        expose_headers=["Content-Disposition"],
        allow_headers=["*"],
    )
    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(public.router)   # citizens: no sign-in, own checks and rate limits
    # Every data endpoint needs a signed-in user; write endpoints check the role's permissions as well.
    signed_in = [Depends(active_user)]
    for module in (activity, registry, telemetry, quality, incidents, analytics, alerts, agents, reports, certificates, monitoring, maintenance, sla, complaints, hr, platform):
        app.include_router(module.router, dependencies=signed_in)
    from .api import sources as source_api
    app.include_router(source_api.router, dependencies=signed_in)
    app.include_router(location.router, dependencies=signed_in)
    return app


app = create_app()