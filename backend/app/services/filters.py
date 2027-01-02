"""RSFP filters: read mapped sensors, record checks and backwashes, raise review incidents. Never controls anything."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from .incident_repo import IncidentRepo

SIGNALS = ("inlet_valve", "outlet_valve", "level", "head_loss", "inlet_turbidity", "outlet_turbidity")
BAD_BITS = 1 | 8 | 64  # out of range, sudden step, sample data
STALE = timedelta(hours=24)
AROUND = timedelta(hours=1)  # turbidity is taken from within this time before and after a backwash


class FilterError(ValueError):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def due_at(last_end: datetime | None, hours: int | None) -> datetime | None:
    return last_end + timedelta(hours=hours) if last_end and hours else None


def state(head: dict | None, limit: float | None, due: datetime | None, waiting: bool, any_data: bool,
          now: datetime) -> str:
    """One status per filter. A missing or stale reading never counts as normal."""
    if waiting:
        return "awaiting"
    if due and due < now:
        return "overdue"
    fresh = head is not None and now - head["at"] <= STALE
    if fresh and limit is not None and head["value"] > limit:
        return "review"
    return "normal" if fresh or (any_data and due) else "no_data"


class FilterRepo:
    def __init__(self, conn):
        self.conn = conn

    def _all(self, sql, args=()):
        return self.conn.execute(sql, args).fetchall()

    def _one(self, sql, args=()):
        return self.conn.execute(sql, args).fetchone()

    def _audit(self, actor, action, entity_id, detail=None):
        self.conn.execute("insert into wg.audit_log(actor, action, entity, entity_id, detail) values (%s,%s,'filter',%s,%s::jsonb)",
                          (actor, action, str(entity_id), json.dumps(detail or {}, default=str)))

    def _reading(self, tag_id, after: datetime | None = None, before: datetime | None = None, first: bool = False) -> dict | None:
        if not tag_id:
            return None
        return self._one(
            "select o.value::float as value, o.ts as at, t.unit from wg.tag t join wg.observation o on o.tag_num = t.num"
            " where t.id = %s and o.value is not null and o.quality & %s = 0"
            " and (%s::timestamptz is null or o.ts >= %s) and (%s::timestamptz is null or o.ts <= %s)"
            f" order by o.ts {'asc' if first else 'desc'} limit 1", (tag_id, BAD_BITS, after, after, before, before))

    def _filter(self, filter_id: str, lock: bool = False) -> dict:
        f = self._one("select f.*, s.code as site from wg.filter_unit f join wg.site s on s.id = f.site_id where f.id::text = %s"
                      + (" for update of f" if lock else ""), (filter_id,))
        if not f:
            raise FilterError("Filter not found", 404)
        return f

    def _sop(self, sop_id) -> dict | None:
        """The newest approved version of the SOP the filter was set up with."""
        return self._one("select n.id, n.title, n.version from wg.sop_document o join wg.sop_document n on n.family = o.family"
                         " and n.status = 'approved' where o.id = %s order by n.version desc limit 1", (sop_id,))

    def save_filter(self, actor: str, filter_id: str | None, b: dict) -> str:
        with self.conn.transaction():
            site = self._one("select id from wg.site where code = %s", (b["site"],))
            sop = self._one("select id from wg.sop_document where id::text = %s and status = 'approved'", (b["sop_id"],))
            if not site or not sop:
                raise FilterError("Choose a site and an approved SOP")
            tags = []
            for name in SIGNALS:
                code = b.get(name)
                row = self._one("select t.id from wg.tag t join wg.device d on d.id = t.device_id where t.id::text = %s"
                                " and d.site_id = %s", (code, site["id"])) if code else None
                if code and not row:
                    raise FilterError(f"The sensor chosen for {name.replace('_', ' ')} is not at this site")
                tags.append(row["id"] if row else None)
            if self._one("select 1 from wg.filter_unit where site_id = %s and lower(name) = lower(%s) and id::text <> %s",
                         (site["id"], b["name"], filter_id or "")):
                raise FilterError("A filter with this name already exists at the site", 409)
            values = (site["id"], b["name"], sop["id"], b["limit_source"], b["head_loss_limit"], b["backwash_hours"], *tags, actor)
            columns = "site_id, name, sop_id, limit_source, head_loss_limit, backwash_hours, " + ", ".join(
                f"{s}_tag" for s in SIGNALS) + ", updated_by"
            marks = ", ".join(["%s"] * len(values))
            if filter_id:
                row = self._one(f"update wg.filter_unit set ({columns}) = ({marks}), updated_at = now() where id::text = %s"
                                " returning id::text as id", (*values, filter_id))
                if not row:
                    raise FilterError("Filter not found", 404)
            else:
                row = self._one(f"insert into wg.filter_unit({columns}) values ({marks}) returning id::text as id", values)
            self._audit(actor, "filter saved", row["id"], {k: b[k] for k in ("name", "head_loss_limit", "backwash_hours", "limit_source")})
        return row["id"]

    def check(self, actor: str, filter_id: str, b: dict) -> None:
        with self.conn.transaction():
            f = self._filter(filter_id)
            sop = self._sop(f["sop_id"])
            if not sop:
                raise FilterError("This filter has no approved SOP", 409)
            tasks = {str(r["id"]) for r in self._all("select id from wg.sop_task where sop_id = %s", (sop["id"],))}
            if set(b["done_tasks"]) != tasks:
                raise FilterError("Tick every checklist item of the approved SOP")
            self.conn.execute(
                "insert into wg.filter_check(filter_id, sop_id, operator, shift, sand_bed, media, observations, done_tasks)"
                " values (%s,%s,%s,%s,%s,%s,%s,%s::uuid[])",
                (f["id"], sop["id"], actor, b["shift"], b["sand_bed"], b["media"], b["observations"], sorted(tasks)))
            self._audit(actor, "filter checklist", f["id"], {"sop_version": sop["version"]})

    def backwash(self, actor: str, filter_id: str, started: datetime, ended: datetime, observations: str,
                 evidence: tuple[str, bytes] | None) -> str:
        now = datetime.now(timezone.utc)
        if not started < ended <= now + timedelta(minutes=5) or ended - started > timedelta(hours=12):
            raise FilterError("Check the times: the end must follow the start, not be in the future, within 12 hours")
        with self.conn.transaction():
            f = self._filter(filter_id, lock=True)
            sop = self._sop(f["sop_id"])
            if not sop:
                raise FilterError("This filter has no approved SOP", 409)
            if self._one("select 1 from wg.filter_backwash where filter_id = %s and status <> 'rejected'"
                         " and started_at < %s and ended_at > %s", (f["id"], ended, started)):
                raise FilterError("A backwash is already recorded for this time", 409)
            row = self._one("insert into wg.filter_backwash(filter_id, sop_id, started_at, ended_at, observations, evidence,"
                            " evidence_type, recorded_by) values (%s,%s,%s,%s,%s,%s,%s,%s) returning ref",
                            (f["id"], sop["id"], started, ended, observations, evidence and evidence[1],
                             evidence and evidence[0], actor))
            self._audit(actor, "backwash recorded", f["id"], {"ref": row["ref"]})
        return row["ref"]

    def review(self, actor: str, ref: str, approve: bool, note: str | None) -> None:
        with self.conn.transaction():
            b = self._one("select * from wg.filter_backwash where ref = %s for update", (ref,))
            if not b:
                raise FilterError("Record not found", 404)
            if b["status"] != "submitted":
                raise FilterError("This record was already reviewed", 409)
            if b["recorded_by"].lower() == actor.lower():
                raise FilterError("Another officer must review your own record", 403)
            if not approve and not note:
                raise FilterError("Say why it is rejected")
            self.conn.execute("update wg.filter_backwash set status = %s, reviewed_by = %s, reviewed_at = now(), review_note = %s"
                              " where id = %s", ("approved" if approve else "rejected", actor, note, b["id"]))
            self._audit(actor, "backwash approved" if approve else "backwash rejected", b["filter_id"], {"ref": ref})

    def _status(self, f: dict, now: datetime) -> dict:
        readings = {s: self._reading(f[f"{s}_tag"]) for s in SIGNALS}
        last = self._one("select max(ended_at) as at from wg.filter_backwash where filter_id = %s and status = 'approved'", (f["id"],))["at"]
        waiting = bool(self._one("select 1 from wg.filter_backwash where filter_id = %s and status = 'submitted'", (f["id"],)))
        due = due_at(last, f["backwash_hours"])
        limit = float(f["head_loss_limit"]) if f["head_loss_limit"] is not None else None
        return {"readings": {s: ({**r, "stale": now - r["at"] > STALE} if r else None) for s, r in readings.items()},
                "mapped": {s: bool(f[f"{s}_tag"]) for s in SIGNALS}, "last_backwash": last, "due_at": due,
                "state": state(readings["head_loss"], limit, due, waiting, any(readings.values()), now)}

    def overview(self, site: str) -> dict:
        now = datetime.now(timezone.utc)
        out = []
        for f in self._all("select f.*, s.code as site from wg.filter_unit f join wg.site s on s.id = f.site_id"
                           " where s.code = %s order by f.name", (site,)):
            sop = self._sop(f["sop_id"])
            history = self._all("select ref, started_at, ended_at, observations, status, recorded_by, reviewed_by, review_note,"
                                " evidence is not null as has_evidence from wg.filter_backwash where filter_id = %s"
                                " order by started_at desc limit 30", (f["id"],))
            for h in history:
                h["minutes"] = round((h["ended_at"] - h["started_at"]).total_seconds() / 60)
                for name in ("inlet_turbidity", "outlet_turbidity"):
                    h[f"{name}_before"] = self._reading(f[f"{name}_tag"], h["started_at"] - AROUND, h["started_at"])
                    h[f"{name}_after"] = self._reading(f[f"{name}_tag"], h["ended_at"], h["ended_at"] + AROUND, first=True)
            out.append({
                "id": str(f["id"]), "name": f["name"], "head_loss_limit": f["head_loss_limit"] and float(f["head_loss_limit"]),
                "backwash_hours": f["backwash_hours"], "limit_source": f["limit_source"], "sop_id": str(f["sop_id"]),
                "signals": {s: str(f[f"{s}_tag"]) if f[f"{s}_tag"] else "" for s in SIGNALS},
                "sop": sop and {"title": sop["title"], "version": sop["version"]},
                "tasks": self._all("select id::text, text, kind from wg.sop_task where sop_id = %s order by position", (sop["id"],)) if sop else [],
                "checks": self._all("select operator, shift, sand_bed, media, observations, at from wg.filter_check"
                                    " where filter_id = %s order by at desc limit 5", (f["id"],)),
                "incidents": self._all("select i.ref, i.title from wg.filter_alarm a join wg.incident i on i.id = a.incident_id"
                                       " where a.filter_id = %s and i.status <> 'closed'", (f["id"],)),
                "history": history, **self._status(f, now)})
        return {"filters": out, "options": {
            "sops": self._all("select id::text, title || ' (v' || version || ')' as label from wg.sop_document where status = 'approved' order by title"),
            "tags": self._all("select t.id::text, d.name || ': ' || t.name || coalesce(' [' || t.unit || ']', '') as label from wg.tag t"
                              " join wg.device d on d.id = t.device_id join wg.site s on s.id = d.site_id where s.code = %s order by 2", (site,))}}

    def trend(self, filter_id: str, hours: int) -> list[dict]:
        f = self._filter(filter_id)
        since = datetime.now(timezone.utc) - timedelta(hours=hours)
        points: dict = {}
        for name in ("head_loss", "inlet_turbidity", "outlet_turbidity"):
            if not f[f"{name}_tag"]:
                continue
            for r in self._all(
                    "select date_trunc('hour', o.ts) as at, avg(o.value)::float as value from wg.tag t join wg.observation o"
                    " on o.tag_num = t.num where t.id = %s and o.ts >= %s and o.value is not null and o.quality & %s = 0"
                    " group by 1", (f[f"{name}_tag"], since, BAD_BITS)):
                points.setdefault(r["at"], {"at": r["at"]})[name] = round(r["value"], 3)
        return [points[k] for k in sorted(points)]


def tick(conn) -> int:
    """Raise one review incident per filter and reason while none is open. Safe to run repeatedly."""
    now = datetime.now(timezone.utc)
    repo, made = FilterRepo(conn), 0
    for f in repo._all("select f.*, s.code as site from wg.filter_unit f join wg.site s on s.id = f.site_id"):
        status = repo._status(f, now)
        head, limit = status["readings"]["head_loss"], f["head_loss_limit"]
        reasons = {}
        if head and not head["stale"] and limit is not None and head["value"] > float(limit):
            reasons["head_loss"] = f"head loss {head['value']:g} {head['unit'] or ''} above the SOP limit {float(limit):g}"
        if status["due_at"] and status["due_at"] < now:
            reasons["due"] = f"backwash due since {status['due_at']:%Y-%m-%d %H:%M} UTC"
        for reason, detail in reasons.items():
            with conn.transaction():
                conn.execute("select pg_advisory_xact_lock(hashtext(%s))", (f"filter:{f['id']}:{reason}",))
                # a recorded backwash waiting for approval already answers the task
                if repo._one("select 1 from wg.filter_alarm a join wg.incident i on i.id = a.incident_id where a.filter_id = %s"
                             " and a.reason = %s and i.status <> 'closed'", (f["id"], reason)) or repo._one(
                             "select 1 from wg.filter_backwash where filter_id = %s and status = 'submitted'", (f["id"],)):
                    continue
                incident = IncidentRepo(conn).create(
                    title=f"{f['name']}: backwash review needed", severity="medium", category="equipment", actor="scheduler",
                    description=f"{detail}. Source of limit: {f['limit_source']}. Review on site; nothing is operated automatically.",
                    site_code=f["site"])
                conn.execute("insert into wg.filter_alarm(filter_id, reason, incident_id) values (%s,%s,%s)",
                             (f["id"], reason, incident["id"]))
                made += 1
    return made
