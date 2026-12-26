"""WG-032 SLA and escalation engine.

Deadlines are computed from wg.sla_policy and the existing incidents, work orders and maintenance schedules, so no task
data is copied. Statuses: on_track, due_soon (inside the warning window), overdue (deadline passed, short grace),
breached (past the grace, escalated to the engineer), met (finished in time). A finished task that was late is breached.
Maintenance tasks start at 00:00 IST on their due date. Work orders use their own due date when one was set.
Incidents escalate through the three-level hierarchy in services/escalation.py; a response means an acknowledgement.
"""
import logging
from datetime import datetime, timedelta, timezone

from psycopg.types.json import Jsonb

from .escalation import EscalationRepo
from .maintenance import IST

log = logging.getLogger("watergrid.sla")
KINDS = ("incident", "work_order", "maintenance", "complaint")
LEVELS = ("low", "medium", "high", "critical")
ORDER = {"breached": 0, "overdue": 1, "due_soon": 2, "on_track": 3, "met": 4}


class SlaError(ValueError):
    pass


# One row per tracked task, shaped the same for all three kinds. %(since)s limits how far back finished tasks go.
ITEMS = """
select x.*, s.name as site_name, s.code as site_code,
       (select max(e.level) from wg.sla_escalation e where e.item_kind = x.kind and e.item_id = x.item_id
          and e.cycle = coalesce((select n.escalation_cycle from wg.incident n
                                  where n.id = x.item_id and x.kind = 'incident'), 0)) as escalation_level
from (
    select 'incident' as kind, i.id as item_id, i.ref, i.title, i.severity as level, i.assigned_to, i.site_id,
           i.created_at as started_at,
           i.created_at + make_interval(mins => p.response_minutes) as response_due,
           coalesce(i.acknowledged_at, i.closed_at) as responded_at,
           i.created_at + make_interval(mins => p.resolution_minutes) as resolution_due,
           i.closed_at as resolved_at, i.id as incident_id, null::uuid as schedule_id,
           null::uuid as complaint_id, null::uuid as tenant_id,
           p.warn_minutes, p.escalate_after_minutes, p.escalate_admin_after_minutes
    from wg.incident i join wg.sla_policy p on p.kind = 'incident' and p.level = i.severity
    where i.status <> 'closed' or i.closed_at >= %(since)s
  union all
    select 'work_order', w.id, w.ref, w.task, i.severity, w.assigned_to, i.site_id, w.created_at,
           null::timestamptz, null::timestamptz,
           coalesce(w.due_at, w.created_at + make_interval(mins => p.resolution_minutes)),
           case when w.status = 'done' then w.done_at end, i.id, null::uuid, null::uuid, null::uuid,
           p.warn_minutes, p.escalate_after_minutes, p.escalate_admin_after_minutes
    from wg.work_order w join wg.incident i on i.id = w.incident_id
    join wg.sla_policy p on p.kind = 'work_order' and p.level = i.severity
    where w.maintenance_schedule_id is null and (w.status = 'open' or (w.status = 'done' and w.done_at >= %(since)s))
  union all
    select 'maintenance', m.id, m.ref, m.title, m.priority, m.assigned_to, m.site_id,
           m.next_due::timestamp at time zone 'Asia/Kolkata', null::timestamptz, null::timestamptz,
           (m.next_due::timestamp at time zone 'Asia/Kolkata') + make_interval(mins => p.resolution_minutes),
           null::timestamptz, null::uuid, m.id, null::uuid, null::uuid,
           p.warn_minutes, p.escalate_after_minutes, p.escalate_admin_after_minutes
    from wg.maintenance_schedule m join wg.sla_policy p on p.kind = 'maintenance' and p.level = m.priority
    where m.active and m.next_due <= (now() at time zone 'Asia/Kolkata')::date
      and not exists (select 1 from wg.maintenance_record r where r.schedule_id = m.id and r.due_on = m.next_due
                      and r.review_status = 'submitted')
  union all
    select 'maintenance', r.id, r.ref, r.title, m.priority, r.performed_by, r.site_id,
           r.due_on::timestamp at time zone 'Asia/Kolkata', null::timestamptz, null::timestamptz,
           (r.due_on::timestamp at time zone 'Asia/Kolkata') + make_interval(mins => p.resolution_minutes),
           r.recorded_at, null::uuid, m.id, null::uuid, null::uuid,
           p.warn_minutes, p.escalate_after_minutes, p.escalate_admin_after_minutes
    from wg.maintenance_record r join wg.maintenance_schedule m on m.id = r.schedule_id
    join wg.sla_policy p on p.kind = 'maintenance' and p.level = m.priority
    where r.due_on is not null and r.outcome = 'completed' and r.review_status in ('submitted', 'approved')
      and r.recorded_at >= %(since)s
  union all
    select 'complaint', c.id, c.ref, left(initcap(replace(c.category, '_', ' ')) || ' - ' || c.village, 200), c.priority,
           c.assigned_to, c.site_id, c.created_at,
           c.created_at + make_interval(mins => p.response_minutes), c.first_response_at,
           c.created_at + make_interval(mins => p.resolution_minutes),
           c.resolved_at, c.incident_id, null::uuid, c.id, c.tenant_id,
           p.warn_minutes, p.escalate_after_minutes, p.escalate_admin_after_minutes
    from wg.complaint c join wg.sla_policy p on p.kind = 'complaint' and p.level = c.priority
    where c.anonymised_at is null and (c.status in ('new', 'assigned', 'in_progress') or c.resolved_at >= %(since)s)
) x left join wg.site s on s.id = x.site_id
"""


def evaluate(it: dict, now: datetime) -> dict:
    """Adds status, the deadline that matters now, and when each escalation step falls due."""
    warn = timedelta(minutes=it["warn_minutes"])
    grace = timedelta(minutes=it["escalate_after_minutes"])
    admin = timedelta(minutes=it["escalate_admin_after_minutes"])
    out = {**it, "deadline_kind": None, "deadline_at": None, "escalate_1_at": None, "escalate_2_at": None}
    if it["resolved_at"] is not None:
        late = it["resolved_at"] > it["resolution_due"] or bool(
            it["response_due"] and it["responded_at"] and it["responded_at"] > it["response_due"])
        return {**out, "status": "breached" if late else "met"}
    unanswered = it["response_due"] is not None and it["responded_at"] is None
    missed, kind = None, None
    if unanswered and now >= it["response_due"]:
        missed, kind = it["response_due"], "response"
    if now >= it["resolution_due"] and (missed is None or it["resolution_due"] < missed):
        missed, kind = it["resolution_due"], "resolution"
    if missed is not None:
        out.update(deadline_kind=kind, deadline_at=missed, escalate_1_at=missed + grace,
                   escalate_2_at=missed + grace + admin)
        return {**out, "status": "breached" if now >= missed + grace else "overdue"}
    kind, due = ("response", it["response_due"]) if unanswered else ("resolution", it["resolution_due"])
    out.update(deadline_kind=kind, deadline_at=due)
    return {**out, "status": "due_soon" if due - now <= warn else "on_track"}


def _fmt(dt: datetime) -> str:
    return dt.astimezone(IST).strftime("%d %b %H:%M")


class SlaRepo:
    def __init__(self, conn):
        self.conn = conn

    def _audit(self, actor: str, action: str, entity_id, detail: dict) -> None:
        self.conn.execute("insert into wg.audit_log(actor, action, entity, entity_id, detail) values (%s, %s, 'sla', %s, %s)",
                          (actor, action, str(entity_id), Jsonb(detail)))

    # ----- policies
    def policies(self) -> list[dict]:
        return self.conn.execute(
            "select kind, level, response_minutes, resolution_minutes, warn_minutes, escalate_after_minutes,"
            " escalate_admin_after_minutes, updated_by, updated_at from wg.sla_policy order by"
            " array_position(array['incident','work_order','maintenance','complaint'], kind),"
            " array_position(array['critical','high','medium','low'], level)").fetchall()

    def set_policy(self, kind: str, level: str, actor: str, v: dict) -> dict | None:
        cur = self.conn.execute("select * from wg.sla_policy where kind = %s and level = %s", (kind, level)).fetchone()
        if cur is None:
            return None
        if (kind in ("incident", "complaint")) != (v["response_minutes"] is not None):
            raise SlaError("Only incidents and complaints have a response deadline")
        if v["response_minutes"] is not None and v["response_minutes"] > v["resolution_minutes"]:
            raise SlaError("The response deadline cannot be later than the resolution deadline")
        if v["warn_minutes"] >= v["resolution_minutes"]:
            raise SlaError("The warning must come before the resolution deadline")
        with self.conn.transaction():
            self.conn.execute(
                "update wg.sla_policy set response_minutes = %s, resolution_minutes = %s, warn_minutes = %s,"
                " escalate_after_minutes = %s, escalate_admin_after_minutes = %s, updated_by = %s, updated_at = now()"
                " where kind = %s and level = %s",
                (v["response_minutes"], v["resolution_minutes"], v["warn_minutes"], v["escalate_after_minutes"],
                 v["escalate_admin_after_minutes"], actor, kind, level))
            self._audit(actor, "policy changed", f"{kind}:{level}", {
                "from": {k: cur[k] for k in v}, "to": v})
        return next(p for p in self.policies() if p["kind"] == kind and p["level"] == level)

    # ----- tracking
    def items(self, since: datetime | None = None, now: datetime | None = None) -> list[dict]:
        now = now or datetime.now(timezone.utc)
        rows = self.conn.execute(ITEMS, {"since": since or now}).fetchall()
        return [evaluate(r, now) for r in rows]

    def open_items(self, kind: str | None = None, status: str | None = None, mine: str | None = None) -> list[dict]:
        out = [i for i in self.items() if i["resolved_at"] is None]
        if kind:
            out = [i for i in out if i["kind"] == kind]
        if status:
            out = [i for i in out if i["status"] == status]
        if mine:
            out = [i for i in out if (i["assigned_to"] or "").lower() == mine.lower()]
        return sorted(out, key=lambda i: (ORDER[i["status"]], i["deadline_at"] or i["resolution_due"]))

    def summary(self, days: int) -> dict:
        now = datetime.now(timezone.utc)
        items = self.items(since=now - timedelta(days=days), now=now)
        counts = {k: 0 for k in ("on_track", "due_soon", "overdue", "breached")}
        by_kind = {k: {"met": 0, "late": 0, "open_late": 0, "open": 0} for k in KINDS}
        for i in items:
            row, st = by_kind[i["kind"]], i["status"]
            if i["resolved_at"] is None:
                counts[st] += 1
                row["open"] += 1
                row["open_late"] += st in ("overdue", "breached")
            else:
                row["met" if st == "met" else "late"] += 1
        for row in by_kind.values():
            judged = row["met"] + row["late"] + row["open_late"]
            row["compliance_pct"] = round(100 * row["met"] / judged, 1) if judged else None
        met = sum(r["met"] for r in by_kind.values())
        judged = met + sum(r["late"] + r["open_late"] for r in by_kind.values())
        return {"days": days, "counts": counts, "by_kind": by_kind,
                "compliance_pct": round(100 * met / judged, 1) if judged else None}

    def escalations(self, limit: int = 100) -> list[dict]:
        return self.conn.execute(
            "select e.id, e.item_kind, e.item_ref, e.title, e.level, e.reason, e.notified, e.created_at,"
            " e.level_name, e.escalated_by, e.owner, e.note,"
            " s.name as site_name from wg.sla_escalation e left join wg.site s on s.id = e.site_id"
            " order by e.created_at desc, e.id desc limit %s", (limit,)).fetchall()

    # ----- the scheduler's work
    def _tenant_of(self, site_id):
        if site_id is None:
            return None
        row = self.conn.execute("select c.tenant_id from wg.site s join wg.scheme c on c.id = s.scheme_id"
                                " where s.id = %s", (site_id,)).fetchone()
        return row["tenant_id"] if row else None

    def _responsible(self, it: dict) -> str | None:
        if it["kind"] == "complaint":
            sql = ("select (select e.actor from wg.complaint_event e where e.complaint_id = c.id"
                   " and e.action in ('assigned', 'reassigned') order by e.at desc limit 1) u from wg.complaint c where c.id = %s")
        elif it["kind"] == "work_order":
            sql = "select created_by u from wg.work_order where id = %s"
        else:
            sql = "select created_by u from wg.maintenance_schedule where id = %s"
        row = self.conn.execute(sql, (it["item_id"] if it["kind"] != "maintenance" else it["schedule_id"],)).fetchone()
        return row["u"] if row else None

    def _recipients(self, it: dict, level: int) -> list[str]:
        tenant = it.get("tenant_id") or self._tenant_of(it["site_id"])
        base = ("select u.username from wg.app_user u where u.active and lower(u.username) <> lower(coalesce(%s, ''))"
                " and (u.tenant_id is null or u.tenant_id = %s)")
        names = lambda role: [r["username"] for r in self.conn.execute(  # noqa: E731
            base + " and u.role = %s order by u.username", (it["assigned_to"], tenant, role)).fetchall()]
        if level == 1:
            who = self._responsible(it)
            if who:
                row = self.conn.execute(base + " and lower(u.username) = lower(%s) and u.role in ('engineer', 'admin')",
                                        (it["assigned_to"], tenant, who)).fetchone()
                if row:
                    return [row["username"]]
            return names("engineer") or names("admin")
        return names("admin") or names("engineer")

    def _notify(self, username: str, kind: str, title: str, it: dict, key: str) -> None:
        self.conn.execute(
            "insert into wg.notification(username, kind, title, schedule_id, incident_id, complaint_id, dedupe_key)"
            " select u.username, %s, %s, %s, %s, %s, %s from wg.app_user u where lower(u.username) = lower(%s) and u.active"
            " on conflict (username, dedupe_key) do nothing",
            (kind, title, it["schedule_id"], it["incident_id"] if it["kind"] in ("incident", "work_order") else None,
             it["complaint_id"], key, username))

    def _escalate(self, it: dict, level: int) -> bool:
        who = self._recipients(it, level)
        with self.conn.transaction():
            row = self.conn.execute(
                "insert into wg.sla_escalation(item_kind, item_id, item_ref, title, level, reason, site_id, notified)"
                " values (%s,%s,%s,%s,%s,%s,%s,%s) on conflict (item_kind, item_id, level, cycle) do nothing returning id",
                (it["kind"], it["item_id"], it["ref"], it["title"][:200], level, it["deadline_kind"], it["site_id"],
                 who)).fetchone()
            if row is None:
                return False   # another run already escalated this step
            text = (f"Escalated (level {level}): {it['ref']} {it['title']} missed its {it['deadline_kind']} deadline"
                    f" of {_fmt(it['deadline_at'])}" + (f"; assigned to {it['assigned_to']}" if it["assigned_to"] else "; unassigned"))
            for name in who:
                self._notify(name, "escalated", text, it, f"escalated:{it['kind']}:{it['item_id']}:{level}")
            self._audit("scheduler", f"escalated level {level}", it["item_id"],
                        {"ref": it["ref"], "kind": it["kind"], "reason": it["deadline_kind"], "to": who})
            if it["kind"] == "complaint":
                self.conn.execute(
                    "insert into wg.complaint_event(complaint_id, actor, action, note) values (%s, 'scheduler', %s, %s)",
                    (it["complaint_id"], f"sla escalated, level {level}",
                     f"{it['deadline_kind']} deadline missed. Told: {', '.join(who) or 'nobody available'}"))
            elif it["incident_id"] and it["kind"] == "work_order":
                self.conn.execute(
                    "insert into wg.incident_event(incident_id, actor, action, note) values (%s, 'scheduler', %s, %s)",
                    (it["incident_id"], f"sla escalated, level {level}",
                     f"{it['ref']}: {it['deadline_kind']} deadline missed. Told: {', '.join(who) or 'nobody available'}"))
        return True

    def run(self) -> dict:
        """Warn, flag and escalate once each. Safe to run as often as you like, and from several servers."""
        now = datetime.now(timezone.utc)
        done = {"warnings": 0, "overdue": 0, "escalations": 0}
        # An incident whose fix is waiting for approval is resolved as far as timers go.
        waiting = {r["id"] for r in self.conn.execute("select id from wg.incident where status = 'pending_approval'")}
        for it in self.items(now=now):
            if it["resolved_at"] is not None or (it["kind"] == "incident" and it["item_id"] in waiting):
                continue
            tag = f"{it['kind']}:{it['item_id']}:{it['deadline_kind']}"
            with self.conn.transaction():
                if it["status"] == "due_soon" and it["assigned_to"]:
                    self._notify(it["assigned_to"], "sla_warning",
                                 f"Due soon: {it['ref']} {it['title']} needs a {it['deadline_kind']} by {_fmt(it['deadline_at'])}",
                                 it, f"sla_warning:{tag}")
                    done["warnings"] += 1
                if it["status"] in ("overdue", "breached") and it["assigned_to"]:
                    self._notify(it["assigned_to"], "sla_overdue",
                                 f"Overdue: {it['ref']} {it['title']} missed its {it['deadline_kind']} deadline of {_fmt(it['deadline_at'])}",
                                 it, f"sla_overdue:{tag}")
                    done["overdue"] += 1
            if it["status"] == "breached" and it["kind"] != "incident":
                done["escalations"] += self._escalate(it, 1)
                if now >= it["escalate_2_at"]:
                    done["escalations"] += self._escalate(it, 2)
        done["escalations"] += EscalationRepo(self.conn).run(now)
        return done
