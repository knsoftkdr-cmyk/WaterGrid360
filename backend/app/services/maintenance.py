"""Preventive maintenance (WG-030): schedules, completion records and asset history.
Every change also goes to wg.audit_log. Dates are calendar dates in IST."""
import logging
from datetime import date, datetime, timedelta, timezone

from psycopg.types.json import Jsonb

from ..config import get_settings
from . import mailer

log = logging.getLogger("watergrid.maintenance")

DUE_SOON_DAYS = 7
MAX_FILES = 10
SLA_KINDS = ('sla_warning', 'sla_overdue', 'escalated')
INCIDENT_KINDS = ('incident_new', 'escalated', 'equipment_request', 'equipment_decision')
IST = timezone(timedelta(hours=5, minutes=30))


class MaintenanceError(ValueError):
    pass


class InvalidAssignee(MaintenanceError):
    pass


def today_ist() -> date:
    return datetime.now(IST).date()


def due_state(next_due: date, active: bool, today: date) -> str:
    if not active:
        return "paused"
    if next_due < today:
        return "overdue"
    return "due_soon" if next_due <= today + timedelta(days=DUE_SOON_DAYS) else "scheduled"


SELECT = """
    select m.id, m.ref, m.component, m.title, m.instructions, m.interval_days, m.next_due, m.last_done_on,
           m.assigned_to, m.active, m.priority, s.code as site_code, s.name as site_name,
           d.code as device_code, d.name as device_name,
           (select w.ref from wg.work_order w where w.maintenance_schedule_id = m.id and w.status = 'open'
            order by w.cycle_due desc limit 1) as work_order_ref,
           (select r.ref from wg.maintenance_record r where r.schedule_id = m.id and r.due_on = m.next_due
            and r.review_status = 'submitted') as pending_ref
    from wg.maintenance_schedule m
    join wg.site s on s.id = m.site_id
    left join wg.device d on d.id = m.device_id
"""

# Finished field work from incidents is part of an asset's history; it is read, not copied.
HISTORY = """
    (
        select 'maintenance' as source, r.ref, m.ref as schedule_ref, null::text as incident_ref,
               r.title, r.component, r.due_on, r.performed_on, r.performed_by, r.outcome, r.notes,
               r.recorded_at, r.site_id, r.device_id, r.review_status, r.reviewed_by, r.review_note,
               (select coalesce(json_agg(json_build_object('id', f.id, 'filename', f.filename) order by f.created_at), '[]')
                from wg.maintenance_file f where f.record_id = r.id) as files
        from wg.maintenance_record r left join wg.maintenance_schedule m on m.id = r.schedule_id
        union all
        select 'work_order', w.ref, null, i.ref, w.task, null, null,
               (w.done_at at time zone 'Asia/Kolkata')::date, w.done_by, 'completed', w.done_note,
               w.done_at, i.site_id, i.device_id, 'approved', null, null, '[]'::json
        from wg.work_order w join wg.incident i on i.id = w.incident_id
        where w.status = 'done'
    ) h
    join wg.site s on s.id = h.site_id
    left join wg.device d on d.id = h.device_id
"""


def run_due(conn, schedule_id=None) -> dict:
    """Raise work orders for rounds that are due and notify owners. Safe to run repeatedly."""
    today = today_ist()
    one = " and m.id = %s" if schedule_id else ""
    extra = [schedule_id] if schedule_id else []
    pending = ("not exists (select 1 from wg.maintenance_record r where r.schedule_id = m.id"
               " and r.due_on = m.next_due and r.review_status = 'submitted')")
    with conn.transaction():
        made = conn.execute(
            "insert into wg.work_order(maintenance_schedule_id, cycle_due, task, assigned_to, due_at, created_by)"
            " select m.id, m.next_due, m.title, m.assigned_to,"
            " (m.next_due + time '23:59') at time zone 'Asia/Kolkata', 'scheduler'"
            f" from wg.maintenance_schedule m where m.active and m.next_due <= %s and {pending}{one}"
            " on conflict (maintenance_schedule_id, cycle_due) where status <> 'cancelled' do nothing"
            " returning ref, maintenance_schedule_id", [today, *extra]).fetchall()
        for w in made:
            conn.execute("insert into wg.audit_log(actor, action, entity, entity_id, detail)"
                         " values ('scheduler', 'work order raised', 'maintenance', %s, %s)",
                         (str(w["maintenance_schedule_id"]), Jsonb({"work_order": w["ref"]})))
        kind = "case when m.next_due > %s then 'upcoming' when m.next_due = %s then 'due' else 'overdue' end"
        told = conn.execute(
            "insert into wg.notification(username, kind, title, schedule_id, dedupe_key)"
            f" select u.username, {kind},"
            f" m.ref || ' ' || replace({kind}, 'upcoming', 'due soon') || ': ' || m.title || ' (' || m.next_due || ')',"
            f" m.id, {kind} || ':' || m.id || ':' || m.next_due"
            " from wg.maintenance_schedule m join wg.app_user u on u.username = m.assigned_to and u.active"
            f" where m.active and m.next_due <= %s and {pending}{one}"
            " on conflict (username, dedupe_key) do nothing returning id",
            [today] * 6 + [today + timedelta(days=DUE_SOON_DAYS), *extra]).fetchall()
    reminded = 0
    if schedule_id is None:
        from .chlorination import notify as chlorination_notify

        with conn.transaction():
            reminded = chlorination_notify(conn)
        from .filters import tick as filter_tick

        filter_tick(conn)
        from .contracts import tick as contract_tick

        with conn.transaction():
            reminded += contract_tick(conn)
    return {"work_orders": len(made), "notifications": len(told) + reminded}


def _link(n: dict) -> str:
    """The page an e-mailed notification points to."""
    if n["kind"] in INCIDENT_KINDS and n.get("incident_ref"):
        return f"/incidents/{n['incident_ref']}"
    if n["kind"] in ("test_due", "test_overdue"):
        return f"/wtp?tab={'field' if n['title'].startswith('Field') else 'lab'}"
    return f"/incidents?view={'sla' if n['kind'] in SLA_KINDS else 'maintenance'}"


def send_emails(conn) -> int:
    """E-mail recent unsent notifications. A failure is logged and retried on the next run."""
    if not mailer.configured():
        return 0
    sent = 0
    with conn.transaction():
        rows = conn.execute(
            "select n.id, n.kind, n.title, u.email,"
            " (select i.ref from wg.incident i where i.id = n.incident_id) as incident_ref"
            " from wg.notification n join wg.app_user u on u.username = n.username"
            " where n.emailed_at is null and n.read_at is null and u.active and coalesce(u.email, '') <> ''"
            " and n.created_at > now() - interval '3 days' order by n.id limit 50"
            " for update of n skip locked").fetchall()
        for n in rows:
            try:
                mailer.send(n["email"], f"WaterGrid 360: {n['title']}"[:200].replace("\n", " ").replace("\r", " "),
                            f"{n['title']}\n\n{get_settings().app_url}{_link(n)}")
            except Exception:  # one bad address must not stop the rest
                log.exception("maintenance e-mail %s failed", n["id"])
                continue
            conn.execute("update wg.notification set emailed_at = now() where id = %s", (n["id"],))
            sent += 1
    return sent


class MaintenanceRepo:
    def __init__(self, conn):
        self.conn = conn

    def _audit(self, actor: str, action: str, entity_id, detail: dict) -> None:
        self.conn.execute(
            "insert into wg.audit_log(actor, action, entity, entity_id, detail) "
            "values (%s, %s, 'maintenance', %s, %s)", (actor, action, str(entity_id), Jsonb(detail)))

    def _asset(self, site_code: str | None, device_code: str | None) -> tuple:
        """(site_id, device_id). A device fixes its site."""
        if device_code:
            d = self.conn.execute(
                "select d.id, d.site_id, s.code site_code from wg.device d join wg.site s on s.id = d.site_id "
                "where d.code = %s", (device_code,)).fetchone()
            if d is None:
                raise LookupError(f"Unknown device {device_code}")
            if site_code and site_code != d["site_code"]:
                raise MaintenanceError("That device is not at the chosen site")
            return d["site_id"], d["id"]
        s = self.conn.execute("select id from wg.site where code = %s", (site_code,)).fetchone()
        if s is None:
            raise LookupError(f"Unknown site {site_code}" if site_code else "Choose a site or a device")
        return s["id"], None

    def _assignee(self, username: str | None, site_id) -> str | None:
        """An active field user of the site's tenant, or a state-level user."""
        if not username:
            return None
        row = self.conn.execute(
            "select u.username from wg.app_user u where lower(u.username) = lower(%s) and u.active"
            " and u.role <> 'viewer' and (u.tenant_id is null or u.tenant_id = (select c.tenant_id from wg.site s"
            " join wg.scheme c on c.id = s.scheme_id where s.id = %s))", (username, site_id)).fetchone()
        if row is None:
            raise InvalidAssignee(f"'{username}' cannot be given field work at this site")
        return row["username"]

    def schedules(self, site: str | None = None, device: str | None = None) -> list[dict]:
        where, args = [], []
        if site:
            where.append("s.code = %s")
            args.append(site)
        if device:
            where.append("d.code = %s")
            args.append(device)
        sql = SELECT + (" where " + " and ".join(where) if where else "") + " order by m.active desc, m.next_due, m.ref"
        today = today_ist()
        rows = self.conn.execute(sql, args).fetchall()
        for r in rows:
            r["state"] = due_state(r["next_due"], r["active"], today)
        return rows

    def get(self, schedule_id: str, lock: bool = False) -> dict | None:
        sql = SELECT + " where m.id::text = %s or m.ref = %s" + (" for update of m" if lock else "")
        row = self.conn.execute(sql, (schedule_id, schedule_id)).fetchone()
        if row:
            row["state"] = due_state(row["next_due"], row["active"], today_ist())
        return row

    def history(self, site: str | None = None, device: str | None = None, review: str | None = None,
                limit: int = 200) -> list[dict]:
        where, args = [], []
        if site:
            where.append("s.code = %s")
            args.append(site)
        if device:
            where.append("d.code = %s")
            args.append(device)
        if review:
            where.append("h.review_status = %s")
            args.append(review)
        sql = ("select h.review_status, h.reviewed_by, h.review_note, h.files, h.source, h.ref, h.schedule_ref, h.incident_ref, h.title, h.component, h.due_on,"
               " h.performed_on, h.performed_by, h.outcome, h.notes, s.code site_code, s.name site_name,"
               " d.code device_code, d.name device_name from " + HISTORY
               + (" where " + " and ".join(where) if where else "")
               + " order by h.performed_on desc, h.recorded_at desc limit %s")
        return self.conn.execute(sql, [*args, limit]).fetchall()

    def create(self, actor: str, *, site_code, device_code, component, title, instructions, interval_days,
               next_due, assigned_to, priority="medium") -> dict:
        with self.conn.transaction():
            site_id, device_id = self._asset(site_code, device_code)
            assigned_to = self._assignee(assigned_to, site_id)
            row = self.conn.execute(
                "insert into wg.maintenance_schedule(site_id, device_id, component, title, instructions,"
                " interval_days, next_due, assigned_to, created_by, priority) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
                " returning id, ref",
                (site_id, device_id, component, title, instructions, interval_days, next_due, assigned_to,
                 actor, priority)).fetchone()
            self._audit(actor, "schedule created", row["id"],
                        {"ref": row["ref"], "title": title, "interval_days": interval_days, "next_due": str(next_due)})
            run_due(self.conn, row["id"])
        return self.get(str(row["id"]))

    def update(self, schedule_id: str, actor: str, changes: dict) -> dict | None:
        allowed = ("component", "title", "instructions", "interval_days", "next_due", "assigned_to", "active", "priority")
        sets = {k: v for k, v in changes.items() if k in allowed}
        with self.conn.transaction():
            cur = self.get(schedule_id, lock=True)
            if cur is None:
                return None
            if "assigned_to" in sets:
                site_id = self.conn.execute("select site_id from wg.maintenance_schedule where id = %s",
                                            (cur["id"],)).fetchone()["site_id"]
                sets["assigned_to"] = self._assignee(sets["assigned_to"], site_id)
            if sets:
                cols = ", ".join(f"{k} = %s" for k in sets)
                self.conn.execute(f"update wg.maintenance_schedule set {cols}, updated_at = now() where id = %s",
                                  [*sets.values(), cur["id"]])
                self._audit(actor, "schedule changed", cur["id"], {
                    "ref": cur["ref"], "changes": {k: [str(cur[k]), str(v)] for k, v in sets.items()}})
                self._sync_work_order(actor, cur["id"])
        return self.get(str(cur["id"]))

    def _insert_record(self, actor, schedule_id, site_id, device_id, component, title, due_on,
                       performed_on, outcome, notes) -> dict:
        if performed_on > today_ist():
            raise MaintenanceError("The work date cannot be in the future")
        if len(notes) < 10:
            raise MaintenanceError("Write what was done or found (at least 10 characters)")
        return self.conn.execute(
            "insert into wg.maintenance_record(schedule_id, site_id, device_id, component, title, due_on,"
            " performed_on, performed_by, outcome, notes) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) returning id, ref",
            (schedule_id, site_id, device_id, component, title, due_on, performed_on, actor, outcome,
             notes)).fetchone()

    def complete(self, schedule_id: str, actor: str, *, due_on: date, performed_on: date, outcome: str,
                 notes: str) -> dict | None:
        """Submit work for review. Nothing moves on until an engineer approves it."""
        with self.conn.transaction():
            cur = self.get(schedule_id, lock=True)
            if cur is None:
                return None
            if not cur["active"]:
                raise MaintenanceError("This schedule is paused")
            if due_on != cur["next_due"]:
                raise MaintenanceError("This schedule changed since you opened it. Reload and check the history")
            if cur["pending_ref"]:
                raise MaintenanceError(f"{cur['pending_ref']} is already awaiting review for this round")
            ids = self.conn.execute("select site_id, device_id from wg.maintenance_schedule where id = %s",
                                    (cur["id"],)).fetchone()
            rec = self._insert_record(actor, cur["id"], ids["site_id"], ids["device_id"], cur["component"],
                                      cur["title"], due_on, performed_on, outcome, notes)
            self._ask_reviewers(actor, ids["site_id"], cur["id"], rec, cur["title"])
            self._audit(actor, "maintenance submitted", cur["id"], {"ref": cur["ref"], "record": rec["ref"]})
        return {**self.get(str(cur["id"])), "record_ref": rec["ref"]}

    def record_unscheduled(self, actor: str, *, site_code, device_code, component, title, performed_on,
                           outcome, notes) -> str:
        with self.conn.transaction():
            site_id, device_id = self._asset(site_code, device_code)
            rec = self._insert_record(actor, None, site_id, device_id, component, title, None, performed_on,
                                      outcome, notes)
            self._ask_reviewers(actor, site_id, None, rec, title)
            self._audit(actor, "unscheduled maintenance", rec["ref"], {"record": rec["ref"], "title": title})
        return rec["ref"]

    def _ask_reviewers(self, actor: str, site_id, schedule_id, rec: dict, title: str) -> None:
        self.conn.execute(
            "insert into wg.notification(username, kind, title, schedule_id, record_id, dedupe_key)"
            " select u.username, 'submitted', %s, %s, %s, %s from wg.app_user u"
            " join wg.role_permission p on p.role = u.role and p.permission = 'incident.approve'"
            " where u.active and u.username <> %s and (u.tenant_id is null or u.tenant_id ="
            "   (select c.tenant_id from wg.site s join wg.scheme c on c.id = s.scheme_id where s.id = %s))"
            " on conflict do nothing",
            (f"{rec['ref']} awaits your review: {title}", schedule_id, rec["id"], f"submitted:{rec['id']}",
             actor, site_id))

    def _sync_work_order(self, actor: str, schedule_id) -> None:
        """Keep the open work order in step with its schedule, then raise one if a round is now due."""
        m = self.conn.execute("select next_due, active, assigned_to from wg.maintenance_schedule where id = %s",
                              (schedule_id,)).fetchone()
        self.conn.execute(
            "update wg.work_order set status = 'cancelled', done_by = %s, done_at = now(),"
            " done_note = 'Schedule paused or moved' where maintenance_schedule_id = %s and status = 'open'"
            " and (not %s or cycle_due <> %s)", (actor, schedule_id, m["active"], m["next_due"]))
        self.conn.execute("update wg.work_order set assigned_to = %s where maintenance_schedule_id = %s"
                          " and status = 'open'", (m["assigned_to"], schedule_id))
        run_due(self.conn, schedule_id)

    def record(self, ref: str, lock: bool = False) -> dict | None:
        return self.conn.execute(
            "select id, ref, schedule_id, site_id, title, due_on, performed_on, performed_by, outcome, notes,"
            " review_status from wg.maintenance_record where ref = %s" + (" for update" if lock else ""),
            (ref,)).fetchone()

    def review(self, ref: str, actor: str, approve: bool, note: str | None) -> dict | None:
        with self.conn.transaction():
            peek = self.record(ref)
            if peek is None:
                return None
            # Lock the schedule before the record, the same order as a submission.
            m = self.get(str(peek["schedule_id"]), lock=True) if peek["schedule_id"] else None
            rec = self.record(ref, lock=True)
            if rec["review_status"] != "submitted":
                raise MaintenanceError(f"{ref} is already {rec['review_status']}")
            if rec["performed_by"].lower() == actor.lower():
                raise MaintenanceError("A second person must review work you submitted")
            if not approve and len(note or "") < 5:
                raise MaintenanceError("Say what needs correcting")
            status = "approved" if approve else "returned"
            self.conn.execute(
                "update wg.maintenance_record set review_status = %s, reviewed_by = %s, reviewed_at = now(),"
                " review_note = %s where id = %s", (status, actor, note, rec["id"]))
            # Only approved, finished work for the current round moves the schedule on.
            if (approve and m and rec["outcome"] == "completed" and rec["due_on"] == m["next_due"]
                    and (m["last_done_on"] is None or rec["performed_on"] > m["last_done_on"])):
                self.conn.execute(
                    "update wg.maintenance_schedule set last_done_on = %s, next_due = %s, updated_at = now() "
                    "where id = %s", (rec["performed_on"],
                                      rec["performed_on"] + timedelta(days=m["interval_days"]), m["id"]))
                self.conn.execute(
                    "update wg.work_order set status = 'done', done_by = %s, done_at = now(), done_note = %s"
                    " where maintenance_schedule_id = %s and cycle_due = %s and status = 'open'",
                    (rec["performed_by"], rec["notes"], m["id"], rec["due_on"]))
                self.conn.execute(
                    "update wg.notification set read_at = now() where schedule_id = %s and read_at is null"
                    " and kind in ('upcoming', 'due', 'overdue')", (m["id"],))
            self.conn.execute("update wg.notification set read_at = now() where record_id = %s"
                              " and kind = 'submitted' and read_at is null", (rec["id"],))
            self.conn.execute(
                "insert into wg.notification(username, kind, title, schedule_id, record_id, dedupe_key)"
                " values (%s, %s, %s, %s, %s, %s) on conflict do nothing",
                (rec["performed_by"], status, f"{ref} {status}: {rec['title']}" + (f" ({note})" if note else ""),
                 rec["schedule_id"], rec["id"], f"{status}:{rec['id']}"))
            self._audit(actor, f"maintenance {status}", rec["schedule_id"] or ref, {"record": ref, "note": note})
            if m:
                run_due(self.conn, m["id"])
        return {"ref": ref, "review_status": status}

    def add_file(self, record_id, actor: str, file: dict) -> None:
        with self.conn.transaction():
            n = self.conn.execute("select count(*) n from wg.maintenance_file where record_id = %s",
                                  (record_id,)).fetchone()["n"]
            if n >= MAX_FILES:
                raise MaintenanceError(f"A record can hold {MAX_FILES} files")
            self.conn.execute(
                "insert into wg.maintenance_file(record_id, filename, content_type, size_bytes, sha256, data,"
                " uploaded_by, scan_status) values (%s,%s,%s,%s,%s,%s,%s,%s)",
                (record_id, file["filename"], file["content_type"], len(file["data"]), file["sha256"],
                 file["data"], actor, file.get("scan_status")))
            self._audit(actor, "file added", record_id, {"file": file["filename"], "sha256": file["sha256"]})

    def file(self, file_id: str) -> dict | None:
        return self.conn.execute("select filename, content_type, data from wg.maintenance_file"
                                 " where id::text = %s", (file_id,)).fetchone()

    def notifications(self, username: str) -> list[dict]:
        return self.conn.execute(
            "select id, kind, title, created_at from wg.notification where username = %s and read_at is null"
            " order by created_at desc, id desc limit 100", (username,)).fetchall()

    def mark_read(self, username: str) -> None:
        self.conn.execute("update wg.notification set read_at = now() where username = %s and read_at is null",
                          (username,))
