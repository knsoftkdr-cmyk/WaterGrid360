"""Incident closure verification (task 84): did the readings come back to normal after the fix?

When a fix is waiting for approval, the alert rule or data-quality issue behind the incident is checked again, using
only readings taken AFTER the fix was sent for approval. The answer is one of:
* normal      the reading is back within the rule's clear level and stayed there for the rule's hold time;
* not_normal  the reading is still past the limit;
* no_data     there are no usable readings after the fix yet, so nothing can be said;
* not_linked  the incident was raised by hand: there is no rule to check, the engineer decides.
For not_normal and no_data the approver can still close it, but must write why (incident_flow.plan).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from .alerts import BAD_BITS, UNITS
from .analytics import AnalyticsRepo

IST = timezone(timedelta(hours=5, minutes=30))


def _t(ts: datetime) -> str:
    return ts.astimezone(IST).strftime("%d %b %Y %H:%M IST")


def judge(points: list[tuple[datetime, float | None]], fix_at: datetime, as_of: datetime | None, op: str,
          threshold: float, clear_at: float | None, hold: timedelta) -> tuple[str, float | None]:
    """points are change-only readings in time order (each value holds until the next); None is a bad reading.
    The value in force when the fix was sent counts from fix_at onwards."""
    if as_of is None or as_of <= fix_at:
        return "no_data", None

    def recovered(v: float) -> bool:
        limit = threshold if clear_at is None else clear_at
        return v >= limit if op == "below" else v <= limit

    before = [p for p in points if p[0] <= fix_at]
    after = [p for p in points if fix_at < p[0] <= as_of]
    window = ([(fix_at, before[-1][1])] if before else []) + after
    if not window or window[-1][1] is None:
        return "no_data", None
    last = window[-1][1]
    if not recovered(last):
        return "not_normal", last
    since = as_of
    for ts, v in reversed(window):
        if v is None or not recovered(v):
            break
        since = ts
    # back within the limit, but not yet for long enough to be sure
    return ("normal" if as_of - since >= hold else "no_data"), last


class ClosureCheck:
    def __init__(self, conn, mode: str = "export"):
        self.conn = conn
        self.mode = mode

    def run(self, incident_id, fix_at: datetime | None = None) -> dict:
        inc = self.conn.execute(
            "select i.id, i.quality_issue_id, i.alert_id, (select max(e.at) from wg.incident_event e "
            " where e.incident_id = i.id and e.action = 'submit') submitted from wg.incident i where i.id = %s",
            (incident_id,)).fetchone()
        fix_at = fix_at or inc["submitted"]
        if inc["alert_id"] is None and inc["quality_issue_id"] is None:
            return self._out("not_linked", "This incident was raised by hand, so there is no alert rule to check. "
                             "Confirm the readings yourself.", fix_at)
        if fix_at is None:
            return self._out("no_data", "The fix has not been sent for approval yet.", None)
        return self._alert(inc["alert_id"], fix_at) if inc["alert_id"] else self._quality(inc["quality_issue_id"], fix_at)

    @staticmethod
    def _out(status: str, message: str, fix_at, value=None, data_until=None) -> dict:
        return {"status": status, "message": message, "fix_at": fix_at, "value": value, "data_until": data_until}

    def _device_end(self, device_id) -> datetime | None:
        """Newest reading of any tag of the device: how far its data goes."""
        return self.conn.execute(
            "select max(x.ts) ts from wg.tag t cross join lateral (select o.ts from wg.observation o "
            "where o.tag_num = t.num order by o.ts desc limit 1) x where t.device_id = %s", (device_id,)).fetchone()["ts"]

    def _alert(self, alert_id, fix_at: datetime) -> dict:
        a = self.conn.execute(
            "select r.kind, r.name rule, r.quantity, r.threshold, r.clear_at, r.hold_minutes, t.num, t.name tag, t.unit,"
            " t.device_id, s.code site_code, s.name site from wg.alert a join wg.alert_rule r on r.code = a.rule_code "
            "left join wg.tag t on t.id = a.tag_id left join wg.site s on s.id = a.site_id where a.id = %s",
            (alert_id,)).fetchone()
        if a["kind"] in ("power_no_flow", "energy_per_m3"):
            return self._daily(a, fix_at)
        if a["num"] is None:
            return self._out("no_data", "The tag behind this alert no longer exists.", fix_at)
        op, limit, clear = (("above", 0.5, None) if a["kind"] == "state_on" else
                            (a["kind"], a["threshold"], a["clear_at"]))
        end = self._device_end(a["device_id"])
        points = [(p["ts"], p["value"]) for p in self.conn.execute(
            "select ts, value from ((select o.ts, case when o.quality & %s = 0 then o.value end as value "
            " from wg.observation o where o.tag_num = %s and o.ts <= %s order by o.ts desc limit 1) "
            "union all select o.ts, case when o.quality & %s = 0 then o.value end from wg.observation o "
            " where o.tag_num = %s and o.ts > %s) x order by ts",
            (BAD_BITS, a["num"], fix_at, BAD_BITS, a["num"], fix_at)).fetchall()]
        hold = timedelta(minutes=a["hold_minutes"])
        status, value = judge(points, fix_at, end, op, limit, clear, hold)
        name = f"{a['site']}: {a['tag']}"
        if status == "no_data" and (end is None or end <= fix_at):
            msg = (f"{name}: no readings after the fix ({_t(fix_at)}). "
                   + (f"Data ends {_t(end)}." if end else "The device has no data."))
        elif status == "no_data" and value is not None:
            msg = f"{name}: back within the limit, but not yet for {a['hold_minutes']} minutes."
        elif status == "no_data":
            msg = f"{name}: the readings after the fix are faulty, so they cannot be used."
        else:
            unit = a["unit"] or UNITS.get(a["quantity"] or "", "")
            shown = ("on" if value > 0.5 else "off") if a["kind"] == "state_on" else f"{value:g} {unit}".strip()
            goal = "must be off" if a["kind"] == "state_on" else \
                f"must be {'at least' if op == 'below' else 'at most'} {limit if clear is None else clear:g} {unit}".strip()
            msg = f"{name} is {shown} at {_t(end)} ({goal})."
        return self._out(status, msg, fix_at, value, end)

    def _daily(self, a: dict, fix_at: datetime) -> dict:
        ops = AnalyticsRepo(self.conn).operations(1, self.mode)
        day = ops["window"]["last_day"]
        st = next((s for s in ops["stations"] if s["site_code"] == a["site_code"]), None)
        end = datetime.fromisoformat(ops["window"]["data_end"])
        if day <= fix_at.astimezone(IST).date().isoformat():
            return self._out("no_data", f"{a['site']}: this rule needs one full day of readings after the fix "
                             f"({_t(fix_at)}). The last full day is {day}.", fix_at, None, end)
        status, value, msg = judge_day(a["kind"], a["threshold"], st["days"][-1] if st and st["has_real_data"] else None)
        return self._out(status, f"{a['site']}, {day}: {msg}", fix_at, value, end)

    def _quality(self, issue_id, fix_at: datetime) -> dict:
        q = self.conn.execute(
            "select r.name rule, i.ended_at, i.last_evaluated_at, coalesce(t.device_id, i.device_id) device_id "
            "from wg.quality_issue i join wg.quality_rule r on r.code = i.rule_code "
            "left join wg.tag t on t.id = i.tag_id where i.id = %s", (issue_id,)).fetchone()
        end = self._device_end(q["device_id"])
        if end is None or end <= fix_at or q["last_evaluated_at"] <= fix_at:
            return self._out("no_data", f"Data quality ({q['rule']}): not checked on readings taken after the fix "
                             f"({_t(fix_at)}).", fix_at, None, end)
        if q["ended_at"] is None or q["ended_at"] > fix_at:
            return self._out("not_normal", f"Data quality ({q['rule']}): the problem was still present after the fix.",
                             fix_at, None, end)
        return self._out("normal", f"Data quality ({q['rule']}): the problem ended {_t(q['ended_at'])}.", fix_at, None, end)


def judge_day(kind: str, threshold: float, day: dict | None) -> tuple[str, float | None, str]:
    """The daily rules on the last full day after the fix."""
    energy = ((day or {}).get("energy_kwh") or {}).get("value")
    volume = ((day or {}).get("volume_m3") or {}).get("value")
    ratio = ((day or {}).get("kwh_per_m3") or {}).get("value")
    if kind == "power_no_flow":
        if energy is None or volume is None:
            return "no_data", None, "energy or flow readings are missing."
        if volume > 0:
            return "normal", volume, f"flow measured again, {volume:.1f} m\u00b3 with {energy:.1f} kWh."
        if energy >= threshold:
            return "not_normal", volume, f"used {energy:.1f} kWh but the flow meter still read 0 m\u00b3."
        return "no_data", None, f"the station hardly ran ({energy:.1f} kWh), so the flow meter could not be checked."
    if ratio is None:
        return "no_data", None, "energy per m\u00b3 could not be calculated."
    return ("not_normal" if ratio > threshold else "normal"), ratio, f"{ratio:.2f} kWh/m\u00b3 (limit {threshold:g})."
