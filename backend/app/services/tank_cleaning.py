"""Tank cleaning and disinfection register over preventive maintenance. Records and reads only: no dosing control."""

from __future__ import annotations

import calendar
import json
from datetime import date, timedelta

from .ftk import water_quality_results
from .maintenance import MaintenanceRepo, today_ist

TANK_TYPES = ("glbr", "glsr", "sump")
QUALITY_DAYS = 14  # approved results collected this soon after a cleaning are linked to it


class CleaningError(ValueError):
    pass


def add_months(day: date, months: int) -> date:
    year, month = divmod(day.month - 1 + months, 12)
    year, month = day.year + year, month + 1
    return date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def compliance(records: list[dict], months: int, today: date) -> tuple[str, date | None]:
    """Only approved, completed cleaning counts. Returns (status, last verified cleaning date)."""
    verified = [r["performed_on"] for r in records if r["review_status"] == "approved" and r["outcome"] == "completed"]
    if not verified:
        return "insufficient", None
    last = max(verified)
    return ("compliant" if add_months(last, months) >= today else "overdue"), last


def quality_check(results: list[dict], cleaned: date | None) -> tuple[str, list[dict]]:
    """Approved treated-water results taken after the last verified cleaning."""
    if not cleaned:
        return "none", []
    linked = [r for r in results if r["water_type"] == "treated"
              and cleaned <= r["collected_at"].date() <= cleaned + timedelta(days=QUALITY_DAYS)]
    outcomes = {r["outcome"] for r in linked}
    return ("fail" if "fail" in outcomes else "pass" if "pass" in outcomes else "none"), linked


class CleaningRepo:
    def __init__(self, conn):
        self.conn = conn

    def _one(self, sql, args=()):
        return self.conn.execute(sql, args).fetchone()

    def _all(self, sql, args=()):
        return self.conn.execute(sql, args).fetchall()

    def _site(self, code: str) -> dict:
        site = self._one("select id, code, name, site_type from wg.site where code = %s", (code,))
        if not site:
            raise CleaningError("Site not found")
        return site

    def overview(self, code: str) -> dict:
        site = self._site(code)
        if site["site_type"] not in TANK_TYPES:
            return {"tank": False}
        plan = self._one("select c.months, c.rule_reference, m.ref, m.interval_days, m.next_due, m.assigned_to, m.active"
                         " from wg.tank_cleaning c join wg.maintenance_schedule m on m.id = c.schedule_id"
                         " where c.site_id = %s", (site["id"],))
        records = self._all(
            "select r.ref, r.performed_on, r.recorded_at, r.performed_by, r.outcome, r.notes, r.review_status, r.reviewed_by,"
            " r.review_note, array(select json_build_object('id', f.id, 'filename', f.filename) from wg.maintenance_file f"
            " where f.record_id = r.id) as files from wg.maintenance_record r join wg.tank_cleaning c"
            " on c.schedule_id = r.schedule_id where c.site_id = %s order by r.performed_on desc, r.recorded_at desc", (site["id"],))
        months = plan["months"] if plan else 6
        status, last = compliance(records, months, today_ist())
        check, linked = quality_check(water_quality_results(self.conn, site["code"]), last)
        return {"tank": True, "plan": plan, "status": status, "last_cleaning": last, "months": months, "records": records,
                "quality": check, "results": linked,
                "overdue_task": bool(plan and plan["active"] and plan["next_due"] < today_ist()),
                "people": self._all("select username, full_name from wg.app_user where active and role <> 'viewer' order by full_name")}

    def configure(self, actor: str, code: str, interval_days: int, assigned_to: str, next_due: date, rule_reference: str,
                  months: int) -> None:
        with self.conn.transaction():
            site = self._site(code)
            if site["site_type"] not in TANK_TYPES:
                raise CleaningError("Cleaning schedules are for reservoirs, tanks and sumps")
            if interval_days > months * 31:
                raise CleaningError(f"The frequency cannot be longer than the {months}-month rule")
            self.conn.execute("select pg_advisory_xact_lock(hashtext(%s))", (f"cleaning:{site['id']}",))
            current = self._one("select schedule_id from wg.tank_cleaning where site_id = %s", (site["id"],))
            if current:  # one schedule per tank: change it, never add a second
                self.conn.execute("update wg.maintenance_schedule set interval_days = %s, assigned_to = %s, next_due = %s,"
                                  " active = true, updated_at = now() where id = %s",
                                  (interval_days, assigned_to, next_due, current["schedule_id"]))
                self.conn.execute("update wg.tank_cleaning set months = %s, rule_reference = %s, set_by = %s, set_at = now()"
                                  " where site_id = %s", (months, rule_reference, actor, site["id"]))
            else:
                made = MaintenanceRepo(self.conn).create(
                    actor, site_code=code, device_code=None, component="Tank cleaning & disinfection",
                    title=f"Tank Cleaning & Disinfection: {site['name']}"[:200], instructions=f"Rule applied: {rule_reference}",
                    interval_days=interval_days, next_due=next_due, assigned_to=assigned_to)
                self.conn.execute("insert into wg.tank_cleaning(site_id, schedule_id, months, rule_reference, set_by)"
                                  " values (%s,%s,%s,%s,%s)", (site["id"], made["id"], months, rule_reference, actor))
            self.conn.execute("insert into wg.audit_log(actor, action, entity, entity_id, detail) values (%s,'tank cleaning configured',"
                              "'site',%s,%s::jsonb)", (actor, code, json.dumps({"days": interval_days, "months": months,
                                                                                "rule": rule_reference})))
