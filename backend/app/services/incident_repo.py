"""Storage for incidents, their timeline and evidence. Every change also goes to wg.audit_log."""

import hashlib
from datetime import datetime, timezone

from psycopg.types.json import Jsonb

from .escalation import EscalationRepo, is_equipment_control
from .incident_flow import SEVERITY_FROM_QUALITY, WorkflowError, plan
from .nonconformance import closure_blockers, summary

SELECT = """
    select i.id, i.ref, i.title, i.description, i.category, i.severity, i.status,
           i.reported_by, i.assigned_to, i.due_at, i.resolution, i.resolved_by, i.approved_by,
           i.created_at, i.updated_at, i.closed_at, i.quality_issue_id,
           -- read through jsonb so this also works on a database without migration 0041
           to_jsonb(i)->>'confirmed_cause' as confirmed_cause, to_jsonb(i)->>'ai_verdict' as ai_verdict,
           jsonb_exists(to_jsonb(i), 'confirmed_cause') as cause_field,
           i.escalation_level, i.acknowledged_by, i.acknowledged_at,
           s.code as site_code, s.name as site_name, d.code as device_code, d.name as device_name,
           (select count(*) from wg.incident_evidence e where e.incident_id = i.id) as evidence_count
    from wg.incident i
    left join wg.site s on s.id = i.site_id
    left join wg.device d on d.id = i.device_id
"""
ORDER = (" order by case i.status when 'closed' then 1 else 0 end,"
         " case i.severity when 'critical' then 0 when 'high' then 1 when 'medium' then 2 else 3 end,"
         " i.updated_at desc")


class IncidentRepo:
    def __init__(self, conn):
        self.conn = conn

    def _audit(self, actor: str, action: str, incident_id, detail: dict) -> None:
        self.conn.execute(
            "insert into wg.audit_log(actor, action, entity, entity_id, detail) values (%s, %s, 'incident', %s, %s)",
            (actor, action, str(incident_id), Jsonb(detail)),
        )

    def _event(self, incident_id, actor, action, from_status, to_status, note) -> None:
        self.conn.execute(
            "insert into wg.incident_event(incident_id, actor, action, from_status, to_status, note) "
            "values (%s, %s, %s, %s, %s, %s)",
            (incident_id, actor, action, from_status, to_status, note),
        )

    def summary(self) -> dict:
        rows = self.conn.execute("select status, severity, count(*) n from wg.incident group by 1, 2").fetchall()
        return {"rows": rows}

    def list(self, status: str | None = None, site: str | None = None, assigned_to: str | None = None) -> list[dict]:
        where, args = [], []
        if status == "active":
            where.append("i.status <> 'closed'")
        elif status:
            where.append("i.status = %s")
            args.append(status)
        if site:
            where.append("s.code = %s")
            args.append(site)
        if assigned_to:
            where.append("lower(i.assigned_to) = lower(%s)")
            args.append(assigned_to)
        sql = SELECT + (" where " + " and ".join(where) if where else "") + ORDER
        return self.conn.execute(sql, args).fetchall()

    def get(self, incident_id: str) -> dict | None:
        row = self.conn.execute(SELECT + " where i.id::text = %s or i.ref = %s", (incident_id, incident_id)).fetchone()
        if row is None:
            return None
        row["events"] = self.conn.execute(
            "select at, actor, action, from_status, to_status, note from wg.incident_event "
            "where incident_id = %s order by at, id", (row["id"],)
        ).fetchall()
        row["evidence"] = self.conn.execute(
            "select e.id, e.at, e.actor, e.kind, e.description, e.url, f.filename, f.content_type, f.size_bytes "
            "from wg.incident_evidence e left join wg.evidence_file f on f.evidence_id = e.id "
            "where e.incident_id = %s order by e.at, e.id",
            (row["id"],),
        ).fetchall()
        row["check"] = self._check(row)
        row["water_quality"] = summary(self.conn, row["id"])
        row["similar"] = self._similar(row)
        row["work_orders"] = self.conn.execute(
            "select id, ref, task, assigned_to, due_at, status, created_by, created_at, done_by, done_at, done_note,"
            " equipment_control, approval_status, approved_by, approved_at, approval_note "
            "from wg.work_order where incident_id = %s order by created_at, ref", (row["id"],)).fetchall()
        escalation = EscalationRepo(self.conn)
        row["escalation"] = escalation.state(row["id"])
        row["escalations"] = escalation.history(row["id"])
        return row

    def _similar(self, row: dict):
        """Task 67: verified knowledge = closed incidents approved by a second person, same site or same type."""
        return self.conn.execute(
            """select i.ref, i.title, i.resolution, i.approved_by, i.closed_at, s.name as site_name,
                      coalesce(s.code = %(site)s::text, false) as same_site, i.category = %(cat)s::text as same_type,
                      (select count(*) from wg.incident_evidence e where e.incident_id = i.id) as evidence_count
               from wg.incident i left join wg.site s on s.id = i.site_id
               where i.id <> %(id)s and i.status = 'closed' and i.approved_by is not null
                 and (s.code = %(site)s::text or i.category = %(cat)s::text)
               order by coalesce(s.code = %(site)s::text, false) desc, (i.category = %(cat)s::text) desc,
                        i.closed_at desc
               limit 5""",
            {"id": row["id"], "site": row["site_code"], "cat": row["category"]}).fetchall()

    def _check(self, row: dict) -> dict:
        """Task 51: read-only comparison of an incident's evidence with the stored data."""
        files = self.conn.execute(
            "select f.filename, f.sha256, f.data from wg.evidence_file f "
            "join wg.incident_evidence e on e.id = f.evidence_id where e.incident_id = %s", (row["id"],)
        ).fetchall()
        changed = [f["filename"] for f in files
                   if hashlib.sha256(bytes(f["data"])).hexdigest() != (f["sha256"] or "").strip().lower()]
        alert = reading = None
        if row["quality_issue_id"]:
            alert = self.conn.execute(
                "select t.num, t.name, t.unit, i.started_at from wg.quality_issue i "
                "left join wg.tag t on t.id = i.tag_id where i.id = %s", (row["quality_issue_id"],)).fetchone()
        if alert is None:
            alert = self.conn.execute(
                "select t.num, t.name, t.unit, a.started_at from wg.alert a "
                "left join wg.tag t on t.id = a.tag_id where a.incident_id = %s order by a.started_at limit 1",
                (row["id"],)).fetchone()
        if alert and alert["num"] is not None:
            r = self.conn.execute(
                "select ts, value from wg.observation where tag_num = %s and ts <= %s order by ts desc limit 1",
                (alert["num"], alert["started_at"])).fetchone()
            if r:
                reading = {"tag": alert["name"], "unit": alert["unit"], "value": r["value"], "ts": r["ts"].isoformat()}
        return {"files": len(files), "changed": changed, "linked": alert is not None,
                "single_tag": bool(alert and alert["num"] is not None), "reading": reading}

    def create(self, *, title: str, severity: str, category: str, actor: str, description: str | None = None,
               site_code: str | None = None, device_code: str | None = None, quality_issue_id: str | None = None,
               assigned_to: str | None = None, due_at=None) -> dict:
        with self.conn.transaction():
            site_id = device_id = None
            if quality_issue_id:
                q = self.conn.execute(
                    "select i.id, i.severity, r.name rule_name, t.name tag_name, coalesce(t.device_id, i.device_id) device_id,"
                    " d.site_id, s.name site_name, d.code device_code, s.code site_code "
                    "from wg.quality_issue i join wg.quality_rule r on r.code = i.rule_code "
                    "left join wg.tag t on t.id = i.tag_id "
                    "left join wg.device d on d.id = coalesce(t.device_id, i.device_id) "
                    "left join wg.site s on s.id = d.site_id where i.id::text = %s", (quality_issue_id,)
                ).fetchone()
                if q is None:
                    raise LookupError("Data quality issue not found")
                taken = self.conn.execute(
                    "select ref from wg.incident where quality_issue_id = %s and status <> 'closed'", (q["id"],)
                ).fetchone()
                if taken:
                    raise WorkflowError(f"This issue already has an open incident ({taken['ref']})")
                site_id, device_id = q["site_id"], q["device_id"]
            if device_code:
                d = self.conn.execute("select id, site_id from wg.device where code = %s", (device_code,)).fetchone()
                if d is None:
                    raise LookupError(f"Unknown device {device_code}")
                device_id, site_id = d["id"], d["site_id"]
            if site_code and not site_id:
                s = self.conn.execute("select id from wg.site where code = %s", (site_code,)).fetchone()
                if s is None:
                    raise LookupError(f"Unknown site {site_code}")
                site_id = s["id"]
            status = "assigned" if assigned_to else "open"
            row = self.conn.execute(
                "insert into wg.incident(title, description, category, severity, status, site_id, device_id,"
                " quality_issue_id, reported_by, assigned_to, due_at) "
                "values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) returning id, ref",
                (title, description, category, severity, status, site_id, device_id, quality_issue_id,
                 actor, assigned_to, due_at),
            ).fetchone()
            self._event(row["id"], actor, "create", None, "open", description)
            if assigned_to:
                self._event(row["id"], actor, f"assign → {assigned_to}", "open", "assigned", None)
            if quality_issue_id:
                self.conn.execute(
                    "update wg.quality_issue set status = case when status = 'open' then 'acknowledged' else status end,"
                    " updated_at = now() where id = %s", (quality_issue_id,))
                self.conn.execute(
                    "insert into wg.quality_issue_event(issue_id, actor, action, note) values (%s, %s, %s, %s)",
                    (quality_issue_id, actor, f"incident {row['ref']} opened", None))
            self._audit(actor, "create", row["id"], {"ref": row["ref"], "title": title, "severity": severity})
            EscalationRepo(self.conn).start(row["id"])
        return self.get(str(row["id"]))

    def act(self, incident_id: str, action: str, actor: str, *, note: str | None = None,
            assigned_to: str | None = None, resolution: str | None = None, confirmed_cause: str | None = None,
            ai_verdict: str | None = None, mode: str = "export") -> dict | None:
        with self.conn.transaction():
            cur = self.conn.execute(
                "select i.id, i.ref, i.title, i.status, i.resolved_by, i.quality_issue_id, i.assigned_to,"
                " i.acknowledged_by,"
                " jsonb_exists(to_jsonb(i), 'confirmed_cause') cause_field,"
                " (select count(*) from wg.incident_evidence e where e.incident_id = i.id) evidence_count,"
                " (select count(*) from wg.work_order w where w.incident_id = i.id and w.status = 'open') open_work_orders "
                "from wg.incident i where i.id::text = %s or i.ref = %s for update", (incident_id, incident_id)
            ).fetchone()
            if cur is None:
                return None
            check = None
            if action == "approve" and cur["status"] == "pending_approval":
                from .closure_check import ClosureCheck  # alerts imports this module
                check = ClosureCheck(self.conn, mode).run(cur["id"])
            if action == "approve" and cur["status"] == "pending_approval":
                missing = closure_blockers(self.conn, cur["id"])
                if missing:
                    raise WorkflowError(f"Cannot close yet. Still needed: {'; '.join(missing)}")
            step = plan(action, cur["status"], actor,
                        assigned_to=cur["assigned_to"] if action == "acknowledge" else assigned_to,
                        note=note, resolution=resolution, acknowledged_by=cur["acknowledged_by"],
                        evidence_count=cur["evidence_count"], resolved_by=cur["resolved_by"],
                        open_work_orders=cur["open_work_orders"], telemetry=check and check["status"],
                        confirmed_cause=confirmed_cause, ai_verdict=ai_verdict, cause_required=cur["cause_field"])
            sets = dict(step.sets, status=step.to_status)
            cols = ", ".join(f"{k} = %s" for k in sets)
            closed = "" if step.to_status == cur["status"] else (
                ", closed_at = now()" if step.to_status == "closed" else ", closed_at = null")
            self.conn.execute(f"update wg.incident set {cols}, updated_at = now(){closed} where id = %s",
                              [*sets.values(), cur["id"]])
            if check:
                self._event(cur["id"], "system", f"readings check: {check['status'].replace('_', ' ')}", cur["status"],
                            cur["status"], check["message"])
            self._escalation_after(cur, action, actor, step.to_status, assigned_to)
            label = f"assign → {assigned_to}" if action == "assign" else action
            self._event(cur["id"], actor, label, cur["status"], step.to_status,
                        "\n".join(x for x in (resolution, confirmed_cause and f"Confirmed cause: {confirmed_cause}") if x)
                        if action == "submit" else note)
            if action == "approve" and cur["quality_issue_id"]:
                self.conn.execute("update wg.quality_issue set status = 'resolved', updated_at = now() where id = %s",
                                  (cur["quality_issue_id"],))
                self.conn.execute(
                    "insert into wg.quality_issue_event(issue_id, actor, action, note) values (%s, %s, %s, %s)",
                    (cur["quality_issue_id"], actor, f"resolved via {cur['ref']}", None))
            self._audit(actor, action, cur["id"], {"ref": cur["ref"], "from": cur["status"], "to": step.to_status,
                                                    "note": note, "assigned_to": assigned_to,
                                                    **({"readings_check": check["status"]} if check else {})})
        return self.get(str(cur["id"]))

    def _escalation_after(self, cur: dict, action: str, actor: str, to_status: str, assigned_to: str | None) -> None:
        """Keep the acknowledgement and the escalation timers in step with the workflow action just taken."""
        escalation = EscalationRepo(self.conn)
        self_assigned = action == "assign" and (assigned_to or "").lower() == actor.lower()
        if action in ("acknowledge", "start", "submit") or self_assigned:
            self.conn.execute("update wg.incident set acknowledged_by = %s, acknowledged_at = now()"
                              " where id = %s and acknowledged_at is null", (actor, cur["id"]))
        if action == "assign" and not self_assigned and assigned_to != cur["assigned_to"]:
            escalation.notify([assigned_to], "incident_new", f"Assigned to you: {cur['ref']} {cur['title']}", cur["id"],
                              f"assigned:incident:{cur['id']}:{datetime.now(timezone.utc).isoformat()}")
        if to_status in ("pending_approval", "closed") and to_status != cur["status"]:
            escalation.stop(cur["id"])
        elif action == "reject":
            self.conn.execute("update wg.incident set level_since = now() where id = %s", (cur["id"],))
        elif action == "reopen":
            self.conn.execute("update wg.incident set escalation_cycle = escalation_cycle + 1, acknowledged_by = null,"
                              " acknowledged_at = null where id = %s", (cur["id"],))
            escalation.start(cur["id"])

    def add_evidence(self, incident_id: str, actor: str, kind: str, description: str, url: str | None,
                     file: dict | None = None) -> dict | None:
        with self.conn.transaction():
            cur = self.conn.execute(
                "select id, ref, status from wg.incident where id::text = %s or ref = %s for update",
                (incident_id, incident_id)).fetchone()
            if cur is None:
                return None
            if cur["status"] in ("closed", "pending_approval"):
                raise WorkflowError("Evidence can only be added while the incident is being worked on")
            ev = self.conn.execute(
                "insert into wg.incident_evidence(incident_id, actor, kind, description, url) values (%s, %s, %s, %s, %s)"
                " returning id", (cur["id"], actor, kind, description, url)).fetchone()
            if file:
                self.conn.execute(
                    "insert into wg.evidence_file(evidence_id, filename, content_type, size_bytes, sha256, scan_status, data) "
                    "values (%s, %s, %s, %s, %s, %s, %s)",
                    (ev["id"], file["filename"], file["content_type"], len(file["data"]), file["sha256"],
                     file.get("scan_status"), file["data"]))
            self._event(cur["id"], actor, f"evidence ({kind})", cur["status"], cur["status"], description)
            self._audit(actor, "evidence", cur["id"], {"ref": cur["ref"], "kind": kind,
                                                       **({"file": file["filename"], "sha256": file["sha256"]} if file else {})})
        return self.get(str(cur["id"]))

    def evidence_file(self, evidence_id: int) -> dict | None:
        return self.conn.execute(
            "select f.filename, f.content_type, f.sha256, f.data from wg.evidence_file f "
            "join wg.incident_evidence e on e.id = f.evidence_id join wg.incident i on i.id = e.incident_id "
            "where f.evidence_id = %s",
            (evidence_id,)).fetchone()

    # ---- work orders: field tasks inside an incident ------------------------------------------------
    def add_work_order(self, incident_id: str, actor: str, task: str, assigned_to: str | None, due_at,
                       equipment_control: bool = False) -> dict | None:
        with self.conn.transaction():
            cur = self.conn.execute(
                "select id, ref, status from wg.incident where id::text = %s or ref = %s for update",
                (incident_id, incident_id)).fetchone()
            if cur is None:
                return None
            if cur["status"] in ("closed", "pending_approval"):
                raise WorkflowError("Work orders can only be added while the incident is being worked on")
            equipment = equipment_control or is_equipment_control(task)
            wo = self.conn.execute(
                "insert into wg.work_order(incident_id, task, assigned_to, due_at, created_by, equipment_control,"
                " approval_status) values (%s, %s, %s, %s, %s, %s, %s) returning id, ref",
                (cur["id"], task, assigned_to, due_at, actor, equipment, "pending" if equipment else None)).fetchone()
            if equipment:
                escalation = EscalationRepo(self.conn)
                escalation.notify(escalation.approvers(cur["id"], actor), "equipment_request",
                                  f"Approval needed: {wo['ref']} on {cur['ref']} asks to operate equipment: {task}",
                                  cur["id"], f"equipment:{wo['id']}")
            who = f" → {assigned_to}" if assigned_to else ""
            self._event(cur["id"], actor, f"work order {wo['ref']}{who}", cur["status"], cur["status"], task)
            self._audit(actor, "work order", cur["id"], {"ref": cur["ref"], "work_order": wo["ref"], "task": task,
                                                         "assigned_to": assigned_to, "equipment_control": equipment})
        return self.get(str(cur["id"]))

    def work_order(self, wo_id: str) -> dict | None:
        return self.conn.execute(
            "select w.*, i.ref incident_ref, i.status incident_status, i.assigned_to incident_owner "
            "from wg.work_order w join wg.incident i on i.id = w.incident_id where w.id::text = %s or w.ref = %s",
            (wo_id, wo_id)).fetchone()

    def decide_equipment(self, wo_id: str, actor: str, approve: bool, note: str | None) -> dict | None:
        """A second, authorised person allows or refuses work that operates equipment. A refusal cancels it."""
        with self.conn.transaction():
            wo = self.conn.execute(
                "select w.id, w.ref, w.status, w.incident_id, w.created_by, w.assigned_to, w.equipment_control,"
                " w.approval_status, i.status incident_status, i.ref incident_ref from wg.work_order w "
                "join wg.incident i on i.id = w.incident_id where w.id::text = %s or w.ref = %s for update",
                (wo_id, wo_id)).fetchone()
            if wo is None:
                return None
            if not wo["equipment_control"]:
                raise WorkflowError(f"{wo['ref']} does not need approval")
            if wo["approval_status"] != "pending" or wo["status"] != "open":
                raise WorkflowError(f"{wo['ref']} has already been decided or closed")
            if wo["incident_status"] in ("closed", "pending_approval"):
                raise WorkflowError("The incident is not being worked on")
            if wo["created_by"].lower() == actor.lower():
                raise WorkflowError("The person who asked for this cannot approve or refuse it")
            if not approve and len((note or "").strip()) < 5:
                raise WorkflowError("Give the reason for refusing")
            word = "approved" if approve else "rejected"
            self.conn.execute(
                "update wg.work_order set approval_status = %s, approved_by = %s, approved_at = now(),"
                " approval_note = %s where id = %s", (word, actor, note, wo["id"]))
            if not approve:
                self.conn.execute("update wg.work_order set status = 'cancelled', done_by = %s, done_at = now(),"
                                  " done_note = %s where id = %s", (actor, note, wo["id"]))
            self.conn.execute("update wg.notification set read_at = now() where dedupe_key = %s and read_at is null",
                              (f"equipment:{wo['id']}",))
            EscalationRepo(self.conn).notify(
                [u for u in {wo["created_by"], wo["assigned_to"]} if u], "equipment_decision",
                f"{wo['ref']} on {wo['incident_ref']}: equipment action {word} by {actor}",
                wo["incident_id"], f"equipment_decision:{wo['id']}")
            self._event(wo["incident_id"], actor, f"equipment action {wo['ref']} {word}", wo["incident_status"],
                        wo["incident_status"], note)
            self._audit(actor, f"equipment {word}", wo["incident_id"], {"work_order": wo["ref"], "note": note})
        return self.get(str(wo["incident_id"]))

    def finish_work_order(self, wo_id: str, actor: str, status: str, note: str | None) -> dict | None:
        with self.conn.transaction():
            wo = self.conn.execute(
                "select w.id, w.ref, w.status, w.incident_id, w.equipment_control, w.approval_status,"
                " i.status incident_status from wg.work_order w "
                "join wg.incident i on i.id = w.incident_id where w.id::text = %s or w.ref = %s for update",
                (wo_id, wo_id)).fetchone()
            if wo is None:
                return None
            if wo["status"] != "open":
                raise WorkflowError(f"{wo['ref']} is already {wo['status']}")
            if wo["incident_status"] in ("closed", "pending_approval"):
                raise WorkflowError("The incident is not being worked on")
            if status == "done" and wo.get("equipment_control") and wo.get("approval_status") != "approved":
                raise WorkflowError(f"{wo['ref']} operates equipment: an authorised person must approve it first")
            # The record must say what happened in the field, so a work order cannot be ticked off blank.
            if status == "done" and len((note or "").strip()) < 10:
                raise WorkflowError("Write what was done (at least 10 characters) before marking the work order done")
            if status == "cancelled" and len((note or "").strip()) < 5:
                raise WorkflowError("Give the reason for cancelling the work order")
            self.conn.execute(
                "update wg.work_order set status = %s, done_by = %s, done_at = now(), done_note = %s where id = %s",
                (status, actor, note, wo["id"]))
            # a cancelled equipment request no longer needs anyone's approval
            self.conn.execute("update wg.notification set read_at = now() where dedupe_key = %s and read_at is null",
                              (f"equipment:{wo['id']}",))
            word = "done" if status == "done" else "cancelled"
            self._event(wo["incident_id"], actor, f"work order {wo['ref']} {word}", wo["incident_status"],
                        wo["incident_status"], note)
            self._audit(actor, f"work order {word}", wo["incident_id"], {"work_order": wo["ref"], "note": note})
        return self.get(str(wo["incident_id"]))


__all__ = ["IncidentRepo", "SEVERITY_FROM_QUALITY", "WorkflowError"]
