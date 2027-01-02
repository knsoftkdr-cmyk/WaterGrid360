"""RSFP inspections and defects. Missing sensor data is reported as missing, never as safe. Nothing is controlled."""

from datetime import datetime, timedelta, timezone

from psycopg.types.json import Jsonb

from .incident_repo import IncidentRepo
from .maintenance import MaintenanceRepo, today_ist

RESULTS = ("normal", "defect", "not_inspected", "not_applicable")
STALE = timedelta(minutes=60)


class RsfpError(ValueError):
    pass


def indicator(open_defects: int, last: dict | None, next_due, today) -> tuple[str, str]:
    """Green only for an approved, complete inspection that is not overdue. Sensors never turn anything green."""
    if open_defects:
        return "red", f"{open_defects} open defect(s)"
    if next_due < today:
        return "orange", "Inspection overdue"
    if not last:
        return "grey", "Not inspected yet"
    if last["review_status"] == "submitted":
        return "orange", "Awaiting engineer review"
    if last["review_status"] != "approved":
        return "grey", "Last inspection was rejected"
    if last["not_inspected"]:
        return "grey", "Some points were not inspected"
    return "green", "Inspected, no open defects"


class RsfpRepo:
    def __init__(self, conn):
        self.conn = conn

    def _all(self, sql, args=()):
        return self.conn.execute(sql, args).fetchall()

    def _one(self, sql, args=()):
        return self.conn.execute(sql, args).fetchone()

    def _audit(self, actor, action, entity_id):
        self.conn.execute("insert into wg.audit_log(actor, action, entity, entity_id) values (%s,%s,'rsfp',%s)",
                          (actor, f"rsfp.{action}", str(entity_id)))

    def _sop(self, family) -> dict | None:
        return self._one("select id, title, version from wg.sop_document where family = %s and status = 'approved' "
                         "and effective_date <= %s", (family, today_ist()))

    def _item(self, item_id: str, lock: bool = False) -> dict:
        row = self._one("select i.*, s.code as site_code, d.code as device_code, d.name as device_name from wg.rsfp_item i "
                        "join wg.site s on s.id = i.site_id left join wg.device d on d.id = i.device_id where i.id = %s"
                        + (" for update of i" if lock else ""), (item_id,))
        if not row:
            raise LookupError("Inspection point not found")
        return row

    def readings(self, item: dict) -> list[dict]:
        where, args = "", None
        if item["filter_id"]:
            where = ("t.id in (select unnest(array[head_loss_tag, level_tag, inlet_turbidity_tag, outlet_turbidity_tag, "
                     "inlet_valve_tag, outlet_valve_tag]) from wg.filter_unit where id = %s)")
            args = item["filter_id"]
        elif item["device_id"]:
            where, args = "t.device_id = %s", item["device_id"]
        if not where:
            return []
        now = datetime.now(timezone.utc)
        rows = self._all(f"select t.name, t.unit, l.value::float8 as value, l.ts, l.quality from wg.tag t "
                         f"left join wg.tag_latest l on l.tag_id = t.id where {where} order by t.name limit 30", (args,))
        return [{"name": r["name"], "unit": r["unit"], "value": r["value"], "at": r["ts"] and r["ts"].isoformat(),
                 "status": "no data" if r["value"] is None else "unreliable" if (r["quality"] or 0) & 73
                 else "out of date" if now - r["ts"] > STALE else "current"} for r in rows]

    def form(self, item_id: str) -> dict:
        item = self._item(item_id)
        sop = self._sop(item["sop_family"])
        if not sop:
            raise RsfpError("There is no approved, effective SOP version for this equipment")
        tasks = self._all("select id::text, kind, text, frequency from wg.sop_task where sop_id = %s order by position", (sop["id"],))
        return {"item": item["name"], "asset": item["device_name"], "sop": f"{sop['title']} v{sop['version']}", "sop_id": str(sop["id"]),
                "tasks": tasks, "readings": self.readings(item)}

    def add_item(self, actor: str, site: str, b: dict) -> str:
        s = self._one("select id from wg.site where code = %s", (site,))
        if not s:
            raise LookupError("Site not found")
        if not self._sop(b["sop_family"]):
            raise RsfpError("Choose an approved, effective SOP")
        if self._one("select 1 from wg.rsfp_item where site_id = %s and lower(name) = lower(%s)", (s["id"], b["name"])):
            raise RsfpError("This equipment is already set up")
        device = b["device"] and self._one("select id from wg.device where code = %s and site_id = %s", (b["device"], s["id"]))
        if b["device"] and not device:
            raise RsfpError("That asset is not at this site")
        if b["filter_id"] and not self._one("select 1 from wg.filter_unit where id = %s and site_id = %s", (b["filter_id"], s["id"])):
            raise RsfpError("That filter is not at this site")
        schedule = b["schedule_id"]
        if schedule:
            if not self._one("select 1 from wg.maintenance_schedule where id = %s and site_id = %s and active", (schedule, s["id"])):
                raise RsfpError("Choose an active schedule of this site")
            if self._one("select 1 from wg.rsfp_item where schedule_id = %s", (schedule,)):
                raise RsfpError("That schedule is already used by another inspection point")
        else:
            if not (b["interval_days"] and b["next_due"]):
                raise RsfpError("Give the inspection frequency and first due date, or choose a schedule")
            made = MaintenanceRepo(self.conn).create(actor, site_code=site, device_code=b["device"], component="RSFP inspection",
                                                     title=f"Inspect {b['name']}", instructions=None, interval_days=b["interval_days"],
                                                     next_due=b["next_due"], assigned_to=None)
            schedule = made["id"]
        row = self._one("insert into wg.rsfp_item(site_id, name, category, device_id, filter_id, sop_family, schedule_id, created_by) "
                        "values (%s,%s,%s,%s,%s,%s,%s,%s) returning id::text as id",
                        (s["id"], b["name"], b["category"], device and device["id"], b["filter_id"], b["sop_family"], schedule, actor))
        self._audit(actor, "item", row["id"])
        return row["id"]

    def inspect(self, actor: str, item_id: str, sop_id: str, results: list[dict], may_assign: bool) -> dict:
        item = self._item(item_id, lock=True)
        sop = self._sop(item["sop_family"])
        if not sop or str(sop["id"]) != sop_id:
            raise RsfpError("The SOP changed; open the checklist again")
        tasks = self._all("select id::text, text from wg.sop_task where sop_id = %s order by position", (sop["id"],))
        given = {r["task_id"]: r for r in results}
        if set(given) != {t["id"] for t in tasks}:
            raise RsfpError("Choose a result for every checklist point")
        for r in given.values():
            if r["result"] == "defect" and (len(r["note"] or "") < 5 or not r["severity"]):
                raise RsfpError("Describe each defect and choose its severity")
        maintenance = MaintenanceRepo(self.conn)
        schedule = maintenance.get(str(item["schedule_id"]))
        if schedule["assigned_to"] and schedule["assigned_to"].lower() != actor.lower() and not may_assign:
            raise PermissionError("Only the assigned person or an engineer can record this inspection")
        counts = {k: sum(1 for r in given.values() if r["result"] == k) for k in RESULTS}
        record = maintenance.complete(str(item["schedule_id"]), actor, due_on=schedule["next_due"], performed_on=today_ist(),
                                      outcome="partial" if counts["not_inspected"] else "completed",
                                      notes="RSFP inspection: " + ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in counts.items()))
        rid = self._one("select id from wg.maintenance_record where ref = %s", (record["record_ref"],))["id"]
        inspection = self._one("insert into wg.rsfp_inspection(item_id, sop_id, record_id, operator, readings) values (%s,%s,%s,%s,%s) returning id",
                               (item_id, sop["id"], rid, actor, Jsonb(self.readings(item))))["id"]
        defects = []
        for n, t in enumerate(tasks, 1):
            r = given[t["id"]]
            defect = self._defect(actor, item, t["text"], r) if r["result"] == "defect" else None
            if defect:
                defects.append({"task_id": t["id"], "incident": defect["ref"], "existing": defect["existing"]})
            self.conn.execute("insert into wg.rsfp_finding values (%s,%s,%s,%s,%s,%s)",
                              (inspection, n, t["text"], r["result"], r["note"], defect and defect["id"]))
        self._audit(actor, "inspection", inspection)
        return {"record_ref": record["record_ref"], "defects": defects}

    def _defect(self, actor, item, text, r) -> dict:
        incidents = IncidentRepo(self.conn)
        old = self._one("select d.id, i.ref, i.status from wg.rsfp_defect d join wg.incident i on i.id = d.incident_id "
                        "where d.item_id = %s and lower(d.task_text) = lower(%s) and i.status <> 'closed'", (item["id"], text))
        if old:  # the same unresolved defect: add to it, never open a second incident
            if old["status"] != "pending_approval":
                incidents.add_evidence(old["ref"], actor, "note", f"Seen again at inspection: {r['note']}", None)
            return {"id": old["id"], "ref": old["ref"], "existing": True}
        engineers = [e["id"] for e in self.assignees()]
        assignee = r["assignee"] or (engineers[0] if engineers else None)
        if assignee and assignee not in engineers:
            raise RsfpError("Assign to an engineer authorised to verify repairs")
        made = incidents.create(title=f"{item['name']}: {text}"[:200], severity=r["severity"], category="equipment", actor=actor,
                                description=r["note"], site_code=item["site_code"], device_code=item["device_code"], assigned_to=assignee)
        row = self._one("insert into wg.rsfp_defect(item_id, task_text, severity, incident_id, raised_by) "
                        "select %s,%s,%s,id,%s from wg.incident where ref = %s returning id", (item["id"], text, r["severity"], actor, made["ref"]))
        return {"id": row["id"], "ref": made["ref"], "existing": False}

    def assignees(self) -> list[dict]:
        return self._all("select u.username as id, u.full_name as label from wg.app_user u join wg.role_permission p on p.role = u.role "
                         "and p.permission = 'incident.approve' where u.active and (u.tenant_id is null or u.tenant_id in "
                         "(select tenant_id from wg.scheme)) order by (u.role <> 'engineer'), u.full_name")

    def overview(self, site: str) -> dict:
        today = today_ist()
        items = self._all("select i.id::text, i.name, i.category, i.sop_family::text, d.name as asset, m.ref as schedule, m.next_due, m.interval_days "
                          "from wg.rsfp_item i join wg.site s on s.id = i.site_id join wg.maintenance_schedule m on m.id = i.schedule_id "
                          "left join wg.device d on d.id = i.device_id where s.code = %s order by i.name", (site,))
        history = self._all(
            "select n.id::text, n.item_id::text, i.name as item, n.operator, n.at, n.readings, r.ref as record, r.review_status, r.reviewed_by, "
            "r.review_note, o.title || ' v' || o.version as sop, "
            "(select count(*) from wg.rsfp_finding f where f.inspection_id = n.id and f.result = 'not_inspected') as not_inspected, "
            "(select jsonb_agg(jsonb_build_object('task', f.task_text, 'result', f.result, 'note', f.note, 'incident', x.ref) order by f.position) "
            " from wg.rsfp_finding f left join wg.rsfp_defect e on e.id = f.defect_id left join wg.incident x on x.id = e.incident_id "
            " where f.inspection_id = n.id) as findings "
            "from wg.rsfp_inspection n join wg.rsfp_item i on i.id = n.item_id join wg.site s on s.id = i.site_id "
            "join wg.maintenance_record r on r.id = n.record_id join wg.sop_document o on o.id = n.sop_id "
            "where s.code = %s order by n.at desc limit 200", (site,))
        defects = self._all(
            "select e.id::text, e.item_id::text, i.name as item, e.task_text, e.severity, e.raised_by, e.raised_at, x.ref as incident, "
            "x.status, x.assigned_to, "
            "(select count(*) from wg.spare_request q where q.incident_id = x.id and q.status = 'issued') as spares, "
            "(select count(*) from wg.incident_evidence v where v.incident_id = x.id) as evidence "
            "from wg.rsfp_defect e join wg.rsfp_item i on i.id = e.item_id join wg.site s on s.id = i.site_id "
            "join wg.incident x on x.id = e.incident_id where s.code = %s order by (x.status = 'closed'), e.raised_at desc", (site,))
        due = 0
        for it in items:
            last = next((h for h in history if h["item_id"] == it["id"]), None)
            open_count = sum(1 for d in defects if d["item_id"] == it["id"] and d["status"] != "closed")
            it["colour"], it["status"] = indicator(open_count, last, it["next_due"], today)
            waiting = bool(last and last["review_status"] == "submitted")
            due += it["next_due"] <= today + timedelta(days=7) and not waiting
        return {"items": items, "history": history, "defects": defects,
                "summary": {"completed": sum(1 for h in history if h["review_status"] == "approved"), "pending": due,
                            "open": sum(1 for d in defects if d["status"] != "closed"), "resolved": sum(1 for d in defects if d["status"] == "closed")}}

    def options(self, site: str) -> dict:
        return {"sops": self._all("select family::text as id, title || ' v' || version as label from wg.sop_document where status = 'approved' order by title"),
                "devices": self._all("select d.code as id, d.name as label from wg.device d join wg.site s on s.id = d.site_id where s.code = %s order by d.name", (site,)),
                "filters": self._all("select f.id::text, f.name as label from wg.filter_unit f join wg.site s on s.id = f.site_id where s.code = %s order by f.name", (site,)),
                "schedules": self._all("select m.id::text, m.ref || ' ' || m.title || ' (every ' || m.interval_days || ' days)' as label from wg.maintenance_schedule m "
                                       "join wg.site s on s.id = m.site_id where s.code = %s and m.active and not exists "
                                       "(select 1 from wg.rsfp_item i where i.schedule_id = m.id) order by m.ref", (site,)),
                "assignees": self.assignees()}


def is_rsfp_schedule(conn, schedule_id: str) -> bool:
    return bool(conn.execute("select 1 from wg.rsfp_item where schedule_id::text = %s", (schedule_id,)).fetchone())
