"""Alerts (MON-02/03/05): watch readings against rules and raise, update and clear alerts.

* Only good, real readings count: out-of-range, spike and sample readings are ignored (they belong to data quality).
* Hysteresis: a condition must hold for `hold_minutes` before an alert is raised, and the reading must come back past
  `clear_at` for the same time before it clears. This stops one alarm turning into many.
* One active alert per rule and tag (or rule and station): a repeat while active only updates it.
* A rule may open an incident automatically. If an incident from an earlier alert of the same kind is still open,
  the new alert is linked to it instead of opening another one.
* Read-only: nothing here acts on pumps or valves.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from psycopg.types.json import Jsonb

from .analytics import AnalyticsRepo
from .incident_repo import IncidentRepo

BAD_BITS = 1 | 8 | 64
LOOKBACK = timedelta(hours=48)
SYSTEM = "system"
INCIDENT_SEVERITY = {"info": "low", "warning": "medium", "critical": "high"}
INCIDENT_CATEGORY = {"chlorine": "water_quality", "turbidity": "water_quality", "ph": "water_quality",
                     "level": "supply", "state": "equipment", "power_no_flow": "equipment", "energy_per_m3": "energy"}
UNITS = {"chlorine": "mg/L", "turbidity": "NTU", "ph": "", "level": "m"}


@dataclass
class Condition:
    active: bool
    started: datetime | None = None   # when the active condition began
    value: float | None = None        # latest reading
    worst: float | None = None        # furthest past the threshold while active
    cleared: datetime | None = None   # when the last active spell ended (if it ended in the window)


def evaluate(points: list[tuple[datetime, float | None]], as_of: datetime, op: str, threshold: float,
             clear_at: float | None, hold: timedelta) -> Condition:
    """Run the raise/clear state machine over change-only readings (each value holds until the next one).

    A value of None is a bad reading (out of range, spike, sample): the condition is unknown from then on, so
    nothing new is raised and an active alert is neither cleared nor confirmed until good readings return.
    """
    if not points:
        return Condition(False)
    below = op == "below"

    def breach(v: float) -> bool:
        return v < threshold if below else v > threshold

    def recovered(v: float) -> bool:
        if clear_at is None:
            return not breach(v)
        return v >= clear_at if below else v <= clear_at

    active, cand, rec = False, None, None
    started = worst = cleared = cand_worst = None
    for i, (ts, v) in enumerate(points):
        end = points[i + 1][0] if i + 1 < len(points) else as_of
        if v is None:
            cand = rec = None
            continue
        if not active:
            if breach(v):
                cand_worst = v if cand is None else (min(cand_worst, v) if below else max(cand_worst, v))
                cand = cand or ts
            else:
                cand = None
            if cand is not None and end - cand >= hold:
                active, started, worst, rec = True, cand, cand_worst, None
        if active:
            if breach(v):
                worst = min(worst, v) if below else max(worst, v)
            if recovered(v):
                rec = rec or ts
                if end - rec >= hold:
                    active, cleared, cand = False, rec, None
            else:
                rec = None
    last = next((v for _, v in reversed(points) if v is not None), None)
    return Condition(active, started if active else None, last, worst, cleared)


class AlertEngine:
    def __init__(self, conn, mode: str = "export", as_of: datetime | None = None):
        self.conn = conn
        self.mode = mode
        self.as_of = as_of or (conn.execute("select max(ts) t from wg.observation").fetchone()["t"]
                               if mode == "export" else conn.execute("select now() t").fetchone()["t"])
        self.counts = {"raised": 0, "updated": 0, "cleared": 0, "incidents": 0}
        self.raised: list = []

    # ---------------------------------------------------------------- run
    def run(self) -> dict:
        rules = self.conn.execute("select * from wg.alert_rule where enabled order by code").fetchall()
        seen: set[str] = set()
        daily = None
        for rule in rules:
            if rule["kind"] in ("below", "above", "state_on"):
                for fp in self._threshold_rule(rule):
                    seen.add(fp)
            else:
                if daily is None:
                    daily = AnalyticsRepo(self.conn).operations(1, self.mode)
                for fp in self._daily_rule(rule, daily):
                    seen.add(fp)
        # alerts whose rule was disabled or whose tag no longer matches: clear them
        with self.conn.transaction():
            for a in self.conn.execute(
                    "select id, fingerprint from wg.alert where status <> 'cleared'").fetchall():
                if a["fingerprint"] not in seen:
                    self._clear(a["id"], None, "rule no longer applies")
        self.conn.commit()
        self._notify()
        return {"as_of": self.as_of.isoformat(), **self.counts}

    # ---------------------------------------------------------------- rule kinds
    def _threshold_rule(self, rule) -> list[str]:
        where, args = ["true"], []
        if rule["quantity"]:
            where.append("t.quantity = %s")
            args.append(rule["quantity"])
        if rule["site_types"]:
            where.append("s.site_type = any(%s)")
            args.append(rule["site_types"])
        if rule["tag_pattern"]:
            where.append("t.code ilike %s")
            args.append(rule["tag_pattern"])
        if rule.get("device_code"):
            where.append("d.vendor_device_id = %s")
            args.append(rule["device_code"])
        tags = self.conn.execute(
            "select t.id, t.num, t.code, t.name, t.unit, d.id device_id, s.id site_id, s.name site_name "
            "from wg.tag t join wg.device d on d.id = t.device_id join wg.site s on s.id = d.site_id "
            f"where {' and '.join(where)} order by s.name, t.code", args).fetchall()
        if rule["kind"] == "state_on":
            op, threshold, clear_at = "above", 0.5, None
        else:
            op, threshold, clear_at = rule["kind"], rule["threshold"], rule["clear_at"]
        hold = timedelta(minutes=rule["hold_minutes"])
        out = []
        start = self.as_of - LOOKBACK
        nums = [t["num"] for t in tags]
        points: dict[int, list] = {n: [] for n in nums}
        for p in self.conn.execute(
                # bad readings come through as None so they end a stale good value (see evaluate)
                "select b.tag_num, b.ts, b.value from unnest(%s::int[]) n(num) cross join lateral ("
                "  select o.tag_num, o.ts, case when o.quality & %s = 0 then o.value end as value"
                "  from wg.observation o where o.tag_num = n.num and o.ts < %s order by o.ts desc limit 1) b "
                "union all select tag_num, ts, case when quality & %s = 0 then value end from wg.observation "
                "where tag_num = any(%s) and ts >= %s and ts <= %s order by 2",
                (nums, BAD_BITS, start, BAD_BITS, nums, start, self.as_of)):
            points[p["tag_num"]].append((p["ts"], p["value"]))
        for t in tags:
            cond = evaluate(points[t["num"]], self.as_of, op, threshold, clear_at, hold)
            fp = f"{rule['code']}:{t['id']}"
            out.append(fp)
            unit = t["unit"] or UNITS.get(rule["quantity"] or "", "")
            if rule["kind"] == "state_on":
                msg = f"{t['site_name']}: {t['name']} is on"
            else:
                word = "below" if op == "below" else "above"
                msg = (f"{t['site_name']}: {t['name']} {_fmt(cond.worst)} {unit} {word} the limit "
                       f"{_fmt(threshold)} {unit} for {rule['hold_minutes']}+ min").replace("  ", " ")
            self._apply(rule, fp, cond, msg, tag_id=t["id"], site_id=t["site_id"], device_id=t["device_id"],
                        detail={"tag": t["code"], "threshold": threshold, "clear_at": clear_at, "unit": unit})
        return out

    def _daily_rule(self, rule, ops: dict) -> list[str]:
        day = ops["window"]["last_day"]
        day_start = datetime.fromisoformat(f"{day}T00:00:00+05:30")
        sites = {r["code"]: r["id"] for r in self.conn.execute("select id, code from wg.site")}
        out = []
        for st in ops["stations"]:
            if not st["has_real_data"]:
                continue
            d = st["days"][-1]
            energy = (d["energy_kwh"] or {}).get("value")
            volume = (d["volume_m3"] or {}).get("value")
            ratio = d["kwh_per_m3"]["value"]
            if rule["kind"] == "power_no_flow":
                hit = energy is not None and energy >= rule["threshold"] and volume == 0
                value = energy
                msg = (f"{st['site_name']}: used {_fmt(energy)} kWh on {day} but the flow meter read 0 m³. "
                       "Check the flow meter or a closed valve.")
            else:
                hit = ratio is not None and ratio > rule["threshold"]
                value = ratio
                msg = (f"{st['site_name']}: {_fmt(ratio, 2)} kWh/m³ on {day}, above the limit "
                       f"{_fmt(rule['threshold'], 2)}.")
            cond = Condition(hit, day_start if hit else None, value, value,
                             None if hit else day_start)
            fp = f"{rule['code']}:{st['site_code']}"
            out.append(fp)
            self._apply(rule, fp, cond, msg, site_id=sites.get(st["site_code"]),
                        detail={"day": day, "energy_kwh": energy, "volume_m3": volume, "kwh_per_m3": ratio,
                                "threshold": rule["threshold"]})
        return out

    # ---------------------------------------------------------------- storage
    def _apply(self, rule, fp: str, cond: Condition, msg: str, *, tag_id=None, site_id=None, device_id=None,
               detail: dict) -> None:
        with self.conn.transaction():
            open_ = self.conn.execute(
                "select id, incident_id from wg.alert where fingerprint = %s and status <> 'cleared'", (fp,)).fetchone()
            if cond.active:
                if open_:
                    self.conn.execute(
                        "update wg.alert set value = %s, worst_value = %s, message = %s, severity = %s, detail = %s,"
                        " last_evaluated_at = now() where id = %s",
                        (cond.value, cond.worst, msg, rule["severity"], Jsonb(detail), open_["id"]))
                    self.counts["updated"] += 1
                    alert_id, incident_id = open_["id"], open_["incident_id"]
                else:
                    alert_id = self.conn.execute(
                        "insert into wg.alert(rule_code, fingerprint, tag_id, site_id, device_id, severity, message,"
                        " value, worst_value, started_at, detail) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) returning id",
                        (rule["code"], fp, tag_id, site_id, device_id, rule["severity"], msg, cond.value, cond.worst,
                         cond.started, Jsonb(detail))).fetchone()["id"]
                    self._event(alert_id, SYSTEM, "raised", msg)
                    self.counts["raised"] += 1
                    self.raised.append((rule, msg))
                    incident_id = None
                if rule["auto_incident"] and incident_id is None:
                    self._auto_incident(rule, alert_id, fp, msg, site_id, device_id)
            elif open_:
                self._clear(open_["id"], cond.cleared, "reading back within the limit")

    def _clear(self, alert_id, when, why: str) -> None:
        row = self.conn.execute(
            "update wg.alert set status = 'cleared', cleared_at = coalesce(%s, %s), last_evaluated_at = now() "
            "where id = %s returning incident_id", (when, self.as_of, alert_id)).fetchone()
        self._event(alert_id, SYSTEM, "cleared", why)
        if row and row["incident_id"]:
            self.conn.execute(
                "insert into wg.incident_event(incident_id, actor, action, note) "
                "select id, %s, 'alert cleared', %s from wg.incident where id = %s and status <> 'closed'",
                (SYSTEM, f"The alert that opened this incident has cleared ({why}). Close it once the cause is "
                         "confirmed.", row["incident_id"]))
        self.counts["cleared"] += 1

    def _auto_incident(self, rule, alert_id, fp: str, msg: str, site_id, device_id) -> None:
        # An earlier alert of the same kind may still have an open incident: link to it, do not open another.
        prior = self.conn.execute(
            "select i.id, i.ref from wg.alert a join wg.incident i on i.id = a.incident_id "
            "where a.fingerprint = %s and i.status <> 'closed' order by i.created_at desc limit 1", (fp,)).fetchone()
        if prior:
            incident_id = prior["id"]
            self.conn.execute(
                "insert into wg.incident_event(incident_id, actor, action, note) values (%s, %s, 'alert raised again', %s)",
                (incident_id, SYSTEM, msg))
        else:
            assignee = None
            if rule["assign_to"]:
                ok = self.conn.execute(
                    "select 1 from wg.app_user where lower(username) = lower(%s) and active", (rule["assign_to"],)).fetchone()
                assignee = rule["assign_to"] if ok else None
            site = self.conn.execute("select code from wg.site where id = %s", (site_id,)).fetchone() if site_id else None
            device = self.conn.execute("select code from wg.device where id = %s", (device_id,)).fetchone() if device_id else None
            inc = IncidentRepo(self.conn).create(
                title=f"{rule['name']}: {msg.split(':')[0]}"[:200], severity=INCIDENT_SEVERITY[rule["severity"]],
                category=INCIDENT_CATEGORY.get(rule["quantity"] or rule["kind"], "other"), actor=SYSTEM,
                description=f"Opened automatically by alert rule {rule['code']}.\n{msg}",
                site_code=site["code"] if site else None, device_code=device["code"] if device else None,
                assigned_to=assignee)
            incident_id = inc["id"]
            self.conn.execute("update wg.incident set alert_id = %s where id = %s", (alert_id, incident_id))
            self.counts["incidents"] += 1
        self.conn.execute("update wg.alert set incident_id = %s where id = %s", (incident_id, alert_id))
        self._event(alert_id, SYSTEM, "incident linked", None)
    def _notify(self) -> None:
        """E-mail the admins about newly raised warning or critical alerts. Never stops the alert check."""
        pending = [r for r in self.raised if r[0]["severity"] in ("warning", "critical")]
        self.raised = []
        if not pending:
            return
        try:
            from . import mailer
            if not mailer.configured():
                return
            emails = [r["email"] for r in self.conn.execute(
                "select email from wg.app_user where active and role = 'admin' and coalesce(email, '') <> ''").fetchall()]
            self.conn.commit()
            for rule, msg in pending:
                for to in emails:
                    mailer.send(to, f"WaterGrid alert: {rule['name']}",
                                f"{rule['severity'].upper()}: {rule['name']}\n\n{msg}\n\n"
                                "Open the Alerts page in WaterGrid 360 for details.")
        except Exception:
            import logging
            logging.getLogger("watergrid.alerts").exception("alert e-mail failed")
    def _event(self, alert_id, actor: str, action: str, note: str | None) -> None:
        self.conn.execute("insert into wg.alert_event(alert_id, actor, action, note) values (%s, %s, %s, %s)",
                          (alert_id, actor, action, note))


def _fmt(v: float | None, digits: int = 2) -> str:
    if v is None:
        return "—"
    return f"{v:,.{digits}f}".rstrip("0").rstrip(".")


# ================================================================== API storage
VERDICT = ("(select e.action from wg.alert_event e where e.alert_id = a.id "
           "and e.action in ('marked real', 'marked false alarm') order by e.at desc, e.id desc limit 1)")

ALERT_SELECT = """
    select a.id, a.rule_code, r.name rule_name, a.severity, a.status, a.message, a.value, a.worst_value,
           a.started_at, a.raised_at, a.cleared_at, a.acknowledged_by, a.acknowledged_at, a.detail,
           a.last_evaluated_at, s.code site_code, s.name site_name, d.code device_code, t.code tag_code,
           i.id incident_id, i.ref incident_ref, i.status incident_status,
           i.escalation_level incident_level, i.acknowledged_at incident_acknowledged_at,
           """ + VERDICT + """ verdict
    from wg.alert a join wg.alert_rule r on r.code = a.rule_code
    left join wg.site s on s.id = a.site_id left join wg.device d on d.id = a.device_id
    left join wg.tag t on t.id = a.tag_id left join wg.incident i on i.id = a.incident_id
"""
ORDER = (" order by case a.status when 'active' then 0 when 'acknowledged' then 1 else 2 end,"
         " case a.severity when 'critical' then 0 when 'warning' then 1 else 2 end, a.raised_at desc")
RULE_FIELDS = ("threshold", "clear_at", "hold_minutes", "severity", "auto_incident", "assign_to", "enabled")


class AlertRepo:
    def __init__(self, conn):
        self.conn = conn

    def summary(self) -> dict:
        rows = self.conn.execute(
            "select status, severity, count(*) n from wg.alert where status <> 'cleared' group by 1, 2").fetchall()
        last = self.conn.execute("select max(last_evaluated_at) t from wg.alert").fetchone()["t"]
        return {"rows": rows, "last_run": last}

    def list(self, status: str | None, limit: int = 300) -> list[dict]:
        where, args = "", []
        if status == "open":
            where = " where a.status <> 'cleared'"
        elif status:
            where, args = " where a.status = %s", [status]
        return self.conn.execute(ALERT_SELECT + where + ORDER + " limit %s", (*args, limit)).fetchall()

    def get(self, alert_id: str) -> dict | None:
        row = self.conn.execute(ALERT_SELECT + " where a.id::text = %s", (alert_id,)).fetchone()
        if row:
            row["events"] = self.conn.execute(
                "select at, actor, action, note from wg.alert_event where alert_id = %s order by at, id",
                (row["id"],)).fetchall()
        return row

    def acknowledge(self, alert_id: str, actor: str, note: str | None) -> dict | None:
        with self.conn.transaction():
            row = self.conn.execute(
                "update wg.alert set status = 'acknowledged', acknowledged_by = %s, acknowledged_at = now() "
                "where id::text = %s and status = 'active' returning id", (actor, alert_id)).fetchone()
            if row is None:
                if self.conn.execute("select 1 from wg.alert where id::text = %s", (alert_id,)).fetchone() is None:
                    return None
                raise ValueError("Only an active alert can be acknowledged")
            self.conn.execute("insert into wg.alert_event(alert_id, actor, action, note) values (%s, %s, 'acknowledged', %s)",
                              (row["id"], actor, note))
            self._audit(actor, "acknowledge", str(row["id"]), {"note": note})
        return self.get(alert_id)

    def verdict(self, alert_id: str, actor: str, false_alarm: bool) -> dict | None:
        """Task 55: record what a person found. The latest mark counts; nothing else changes."""
        with self.conn.transaction():
            row = self.conn.execute("select id from wg.alert where id::text = %s", (alert_id,)).fetchone()
            if row is None:
                return None
            action = "marked false alarm" if false_alarm else "marked real"
            self.conn.execute("insert into wg.alert_event(alert_id, actor, action, note) values (%s, %s, %s, null)",
                              (row["id"], actor, action))
            self._audit(actor, action, str(row["id"]), {})
        return self.get(alert_id)

    def open_incident(self, alert_id: str, actor: str) -> dict | None:
        a = self.conn.execute(
            "select a.id, a.incident_id, a.severity, a.message, a.rule_code, r.name, r.kind, r.quantity, "
            "s.code site_code, d.code device_code from wg.alert a join wg.alert_rule r on r.code = a.rule_code "
            "left join wg.site s on s.id = a.site_id left join wg.device d on d.id = a.device_id "
            "where a.id::text = %s", (alert_id,)).fetchone()
        if a is None:
            return None
        if a["incident_id"]:
            open_ = self.conn.execute("select ref from wg.incident where id = %s and status <> 'closed'",
                                      (a["incident_id"],)).fetchone()
            if open_:
                raise ValueError(f"This alert already has an open incident ({open_['ref']})")
        with self.conn.transaction():
            inc = IncidentRepo(self.conn).create(
                title=f"{a['name']}: {a['message'].split(':')[0]}"[:200], severity=INCIDENT_SEVERITY[a["severity"]],
                category=INCIDENT_CATEGORY.get(a["quantity"] or a["kind"], "other"), actor=actor,
                description=f"From alert {a['rule_code']}.\n{a['message']}", site_code=a["site_code"],
                device_code=a["device_code"])
            self.conn.execute("update wg.incident set alert_id = %s where id = %s", (a["id"], inc["id"]))
            self.conn.execute("update wg.alert set incident_id = %s where id = %s", (inc["id"], a["id"]))
            self.conn.execute("insert into wg.alert_event(alert_id, actor, action, note) values (%s, %s, %s, null)",
                              (a["id"], actor, f"incident {inc['ref']} opened"))
        return self.get(alert_id)

    def rules(self) -> list[dict]:
        return self.conn.execute(
            "select r.*, (select count(*) from wg.alert a where a.rule_code = r.code and a.status <> 'cleared') open_alerts, "
            f"(select count(*) from wg.alert a where a.rule_code = r.code and {VERDICT} = 'marked false alarm') false_alarms "
            "from wg.alert_rule r order by case r.severity when 'critical' then 0 when 'warning' then 1 else 2 end, r.name"
        ).fetchall()

    def update_rule(self, code: str, changes: dict, actor: str) -> dict | None:
        changes = {k: v for k, v in changes.items() if k in RULE_FIELDS}
        with self.conn.transaction():
            rule = self.conn.execute("select * from wg.alert_rule where code = %s for update", (code,)).fetchone()
            if rule is None:
                return None
            merged = {**rule, **changes}
            if merged["kind"] in ("below", "above") and merged["clear_at"] is not None:
                wrong = (merged["clear_at"] < merged["threshold"]) if merged["kind"] == "below" \
                    else (merged["clear_at"] > merged["threshold"])
                if wrong:
                    side = "at or above" if merged["kind"] == "below" else "at or below"
                    raise ValueError(f"The clear level must be {side} the alert limit")
            if changes.get("assign_to"):
                ok = self.conn.execute("select 1 from wg.app_user where lower(username) = lower(%s) and active",
                                       (changes["assign_to"],)).fetchone()
                if not ok:
                    raise ValueError(f"No active user {changes['assign_to']}")
            if changes:
                sets = ", ".join(f"{k} = %s" for k in changes)
                self.conn.execute(f"update wg.alert_rule set {sets}, updated_by = %s, updated_at = now() where code = %s",
                                  (*changes.values(), actor, code))
                before = {k: rule[k] for k in changes}
                self._audit(actor, "update rule", code, {"before": before, "after": changes}, entity="alert_rule")
        return self.conn.execute("select * from wg.alert_rule where code = %s", (code,)).fetchone()

    def _audit(self, actor, action, entity_id, detail, entity="alert") -> None:
        self.conn.execute("insert into wg.audit_log(actor, action, entity, entity_id, detail) values (%s,%s,%s,%s,%s)",
                          (actor, action, entity, entity_id, Jsonb(detail)))
