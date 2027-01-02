"""Contractors, warranties and AMCs on top of preventive maintenance. A covered asset of an AMC is one maintenance
schedule, so due work, reminders, overdue notices, service records and approval come from the existing module."""

from __future__ import annotations

import csv
import io
import json
from datetime import date, datetime, timedelta

from .maintenance import MaintenanceRepo, today_ist

EXPIRY_NOTICE_DAYS = 30
CONTRACTOR_COLUMNS = ["name", "contact_person", "phone", "email"]
CONTRACT_COLUMNS = ["contractor", "kind", "number", "start_date", "end_date", "defect_liability_end", "frequency_days",
                    "amount", "sla_days", "sla_terms", "responsibilities", "asset_codes", "officer"]


class ContractError(ValueError):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def first_due(start: date, frequency: int, today: date) -> date:
    """One interval after the start, or the next date in that series: visits from before the record was entered are
    not invented as missed."""
    due = start + timedelta(days=frequency)
    if due < today:
        due += timedelta(days=frequency * -(-(today - due).days // frequency))
    return due


def performance(visits: list[dict], schedules: list[dict], today: date) -> dict:
    """visits: review_status, outcome, due_on, performed_on, sla_days. schedules: active, next_due, sla_days, waiting.
    Only approved, completed visits count as success; a missed round counts against the SLA."""
    done = [v for v in visits if v["review_status"] == "approved" and v["outcome"] == "completed"]
    on_time = sum((v["performed_on"] - v["due_on"]).days <= v["sla_days"] for v in done)
    open_rounds = [s for s in schedules if s["active"] and not s["waiting"]]
    overdue = sum(s["next_due"] < today for s in open_rounds)
    breached = sum((today - s["next_due"]).days > s["sla_days"] for s in open_rounds)
    total = len(done) + breached
    return {"completed": len(done), "pending": sum(s["active"] for s in schedules) - overdue, "overdue": overdue,
            "sla_percent": round(100 * on_time / total) if total else None, "measured": total}


def read_table(data: bytes, filename: str, columns: list[str]) -> list[dict]:
    try:
        if filename.lower().endswith(".xlsx"):
            from openpyxl import load_workbook

            rows = list(load_workbook(io.BytesIO(data), read_only=True, data_only=True).active.iter_rows(values_only=True))
        elif filename.lower().endswith(".csv"):
            rows = list(csv.reader(io.StringIO(data.decode("utf-8-sig"))))
        else:
            raise ContractError("Upload the template as .xlsx or .csv")
    except ContractError:
        raise
    except Exception as exc:
        raise ContractError("The file cannot be read") from exc
    head = [str(h or "").strip().lower() for h in (rows[0] if rows else [])]
    missing = [c for c in columns[:3] if c not in head]
    if missing:
        raise ContractError(f"Missing column(s): {', '.join(missing)}. Use the template.")

    def cell(v) -> str:
        if isinstance(v, datetime):
            v = v.date()
        return "" if v is None else str(v).strip()

    body = [{h: cell(v) for h, v in zip(head, r) if h in columns} for r in rows[1:]]
    body = [r for r in body if any(r.values())]
    if not 0 < len(body) <= 500:
        raise ContractError("Give 1 to 500 rows")
    return body


def tick(conn) -> int:
    """Daily: stop rounds that fall after a contract's end, and tell officers about contracts ending soon."""
    today = today_ist()
    conn.execute(
        "update wg.maintenance_schedule m set active = false from wg.contract_asset a join wg.contract c on c.id = a.contract_id"
        " where a.schedule_id = m.id and m.active and m.next_due > c.end_date"
        " and not exists (select 1 from wg.contract n where n.renews = c.id)")
    return len(conn.execute(
        "insert into wg.notification(username, kind, title, dedupe_key)"
        " select u.username, 'upcoming', upper(c.kind) || ' ' || c.ref || ' with ' || k.name || ' expires on ' || c.end_date,"
        " 'contract-expiry:' || c.id from wg.contract c join wg.contractor k on k.id = c.contractor_id"
        " join wg.app_user u on u.username = c.officer and u.active"
        " where c.end_date between %s and %s and not exists (select 1 from wg.contract n where n.renews = c.id)"
        " on conflict (username, dedupe_key) do nothing returning id",
        (today, today + timedelta(days=EXPIRY_NOTICE_DAYS))).fetchall())


class ContractRepo:
    def __init__(self, conn):
        self.conn = conn

    def _all(self, sql, args=()):
        return self.conn.execute(sql, args).fetchall()

    def _one(self, sql, args=()):
        return self.conn.execute(sql, args).fetchone()

    def _audit(self, actor, action, entity_id, detail=None):
        self.conn.execute("insert into wg.audit_log(actor, action, entity, entity_id, detail) values (%s,%s,'contract',%s,%s::jsonb)",
                          (actor, action, str(entity_id), json.dumps(detail or {}, default=str)))

    def save_contractor(self, actor: str, contractor_id: str | None, b: dict) -> str:
        with self.conn.transaction():
            scheme = self._one("select scheme_id from wg.site order by code limit 1")
            if not scheme:
                raise ContractError("No scheme is registered")
            if self._one("select 1 from wg.contractor where scheme_id = %s and lower(name) = lower(%s) and id::text <> %s",
                         (scheme["scheme_id"], b["name"], contractor_id or "")):
                raise ContractError("A contractor with this name is already recorded", 409)
            values = (b["name"], b["contact_person"], b["phone"], b["email"], b["active"])
            if contractor_id:
                row = self._one("update wg.contractor set name=%s, contact_person=%s, phone=%s, email=%s, active=%s"
                                " where id::text = %s returning id::text as id", (*values, contractor_id))
                if not row:
                    raise ContractError("Contractor not found", 404)
            else:
                row = self._one("insert into wg.contractor(name, contact_person, phone, email, active, scheme_id, created_by)"
                                " values (%s,%s,%s,%s,%s,%s,%s) returning id::text as id", (*values, scheme["scheme_id"], actor))
            self._audit(actor, "contractor saved", row["id"], {"name": b["name"], "active": b["active"]})
        return row["id"]

    def save_contract(self, actor: str, b: dict, renews: str | None = None) -> str:
        """A new contract or a renewal. Renewal keeps each asset's schedule, so no schedule is duplicated."""
        today = today_ist()
        with self.conn.transaction():
            who = self._one("select id, scheme_id, name, active from wg.contractor where id::text = %s for update",
                            (b["contractor_id"],))
            if not who or not who["active"]:
                raise ContractError("Choose an active contractor")
            if b["end_date"] < b["start_date"]:
                raise ContractError("The end date is before the start date")
            amc = b["kind"] == "amc"
            if amc and not b["frequency_days"]:
                raise ContractError("An AMC needs a service frequency")
            devices = self._all("select d.id, d.code, s.code as site from wg.device d join wg.site s on s.id = d.site_id"
                                " where d.code = any(%s) and s.scheme_id = %s", (b["assets"], who["scheme_id"]))
            if not b["assets"] or len(devices) != len(set(b["assets"])):
                raise ContractError("Choose covered assets of this scheme")
            old = None
            if renews:
                old = self._one("select * from wg.contract where id::text = %s for update", (renews,))
                if not old:
                    raise ContractError("Contract not found", 404)
                if b["start_date"] <= old["end_date"]:
                    raise ContractError("A renewal must start after the old contract ends")
                if self._one("select 1 from wg.contract where renews = %s", (old["id"],)):
                    raise ContractError("This contract is already renewed", 409)
            if self._one("select 1 from wg.contract where scheme_id = %s and contractor_id = %s and lower(number) = lower(%s)",
                         (who["scheme_id"], who["id"], b["number"])):
                raise ContractError("This contract number is already recorded for this contractor", 409)
            if amc:
                clash = self._one(
                    "select c.ref, d.code from wg.contract c join wg.contract_asset a on a.contract_id = c.id"
                    " join wg.device d on d.id = a.device_id where c.kind = 'amc' and d.code = any(%s)"
                    " and c.start_date <= %s and c.end_date >= %s", (b["assets"], b["end_date"], b["start_date"]))
                if clash:
                    raise ContractError(f"{clash['code']} is already under AMC {clash['ref']} for that period", 409)
            row = self._one(
                "insert into wg.contract(scheme_id, contractor_id, kind, number, start_date, end_date, dlp_end,"
                " responsibilities, frequency_days, amount, sla_days, sla_terms, officer, renews, created_by)"
                " values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) returning id, ref",
                (who["scheme_id"], who["id"], b["kind"], b["number"], b["start_date"], b["end_date"], b["dlp_end"],
                 b["responsibilities"], b["frequency_days"] if amc else None, b["amount"], b["sla_days"], b["sla_terms"],
                 b["officer"], old and old["id"], actor))
            maintenance = MaintenanceRepo(self.conn)
            title = f"AMC service: {who['name']} ({b['number']})"[:200]
            for d in devices:
                schedule = None
                if amc:
                    previous = old and self._one("select schedule_id from wg.contract_asset where contract_id = %s and device_id = %s",
                                                 (old["id"], d["id"]))
                    due = b["first_service"] or first_due(b["start_date"], b["frequency_days"], today)
                    if due > b["end_date"]:
                        raise ContractError("No service date falls within the contract period")
                    if previous and previous["schedule_id"]:
                        schedule = previous["schedule_id"]
                        self.conn.execute("update wg.maintenance_schedule set title = %s, interval_days = %s, assigned_to = %s,"
                                          " active = true, next_due = greatest(next_due, %s) where id = %s",
                                          (title, b["frequency_days"], b["officer"], due, schedule))
                    else:
                        schedule = maintenance.create(actor, site_code=d["site"], device_code=d["code"], component=None,
                                                      title=title, instructions=b["responsibilities"],
                                                      interval_days=b["frequency_days"], next_due=due,
                                                      assigned_to=b["officer"])["id"]
                self.conn.execute("insert into wg.contract_asset(contract_id, device_id, schedule_id) values (%s,%s,%s)",
                                  (row["id"], d["id"], schedule))
            self._audit(actor, "contract renewed" if renews else "contract added", row["id"], {"ref": row["ref"]})
        return str(row["id"])

    def add_document(self, actor: str, contract_id: str, filename: str, media: str, data: bytes) -> None:
        with self.conn.transaction():
            if not self._one("select 1 from wg.contract where id::text = %s", (contract_id,)):
                raise ContractError("Contract not found", 404)
            self.conn.execute("insert into wg.contract_document(contract_id, filename, media_type, data, uploaded_by)"
                              " values (%s,%s,%s,%s,%s)", (contract_id, filename, media, data, actor))
            self._audit(actor, "contract document added", contract_id, {"file": filename})

    def visit(self, actor: str, contract_id: str, schedule_id: str, b: dict) -> str:
        """Submits the existing maintenance record (engineer approval follows) and adds the contractor details."""
        with self.conn.transaction():
            link = self._one("select c.id, a.schedule_id from wg.contract c join wg.contract_asset a on a.contract_id = c.id"
                             " where c.id::text = %s and a.schedule_id::text = %s", (contract_id, schedule_id))
            if not link:
                raise ContractError("That service schedule does not belong to this contract", 404)
            if b["visit_at"].date() > today_ist():
                raise ContractError("The visit date is in the future")
            spares = sorted(set(b["spare_refs"]))
            if spares:
                usable = self._all("select ref from wg.spare_request where ref = any(%s) and status = 'issued'", (spares,))
                taken = self._one("select 1 from wg.contract_visit v join wg.maintenance_record r on r.id = v.record_id"
                                  " where v.spare_refs && %s::text[] and r.review_status in ('submitted', 'approved')", (spares,))
                if len(usable) != len(spares) or taken:
                    raise ContractError("A spare request is not issued, or is already recorded on another visit")
            maintenance = MaintenanceRepo(self.conn)
            current = maintenance.get(schedule_id)
            done = maintenance.complete(schedule_id, actor, due_on=current["next_due"], performed_on=b["visit_at"].date(),
                                        outcome=b["outcome"], notes=b["work"])
            record = self._one("select id, ref from wg.maintenance_record where ref = %s", (done["pending_ref"],))
            self.conn.execute("insert into wg.contract_visit(record_id, contract_id, schedule_id, technician, visit_at,"
                              " spare_refs, created_by) values (%s,%s,%s,%s,%s,%s,%s)",
                              (record["id"], link["id"], link["schedule_id"], b["technician"], b["visit_at"], spares,
                               actor))
            self._audit(actor, "service visit submitted", contract_id, {"record": record["ref"]})
        return record["ref"]

    def overview(self) -> dict:
        today = today_ist()
        contractors = self._all("select id::text, name, contact_person, phone, email, active from wg.contractor order by name")
        contracts = self._all(
            "select c.id::text, c.ref, c.kind, c.number, c.contractor_id::text, k.name as contractor, c.start_date, c.end_date,"
            " c.dlp_end, c.responsibilities, c.frequency_days, c.amount::float as amount, c.sla_days, c.sla_terms, c.officer,"
            " c.renews::text, exists (select 1 from wg.contract n where n.renews = c.id) as renewed"
            " from wg.contract c join wg.contractor k on k.id = c.contractor_id order by c.end_date desc")
        assets = self._all(
            "select a.contract_id::text, d.code, d.name, a.schedule_id::text, m.ref as schedule, m.next_due, m.active,"
            " exists (select 1 from wg.maintenance_record r where r.schedule_id = m.id and r.due_on = m.next_due"
            "   and r.review_status = 'submitted') as waiting from wg.contract_asset a join wg.device d on d.id = a.device_id"
            " left join wg.maintenance_schedule m on m.id = a.schedule_id order by d.name")
        visits = self._all(
            "select r.ref, v.contract_id::text, v.schedule_id::text, c.contractor_id::text, k.name as contractor, c.ref as contract,"
            " v.technician, v.visit_at, d.name as asset, r.notes as work, r.outcome, r.review_status, r.due_on, r.performed_on,"
            " r.performed_by, c.sla_days, v.spare_refs, array(select json_build_object('id', f.id, 'filename', f.filename)"
            "   from wg.maintenance_file f where f.record_id = r.id) as files from wg.contract_visit v"
            " join wg.maintenance_record r on r.id = v.record_id join wg.contract c on c.id = v.contract_id"
            " join wg.contractor k on k.id = c.contractor_id join wg.maintenance_schedule m on m.id = v.schedule_id"
            " left join wg.device d on d.id = m.device_id order by v.visit_at desc limit 500")
        docs = self._all("select id::text, contract_id::text, filename, uploaded_by, uploaded_at from wg.contract_document"
                         " order by uploaded_at desc")
        for c in contracts:
            c["assets"] = [a for a in assets if a["contract_id"] == c["id"]]
            c["documents"] = [d for d in docs if d["contract_id"] == c["id"]]
            c["state"] = ("upcoming" if c["start_date"] > today else "expired" if c["end_date"] < today
                          else "expiring" if (c["end_date"] - today).days <= EXPIRY_NOTICE_DAYS else "active")
        sla = {c["id"]: c["sla_days"] for c in contracts}

        def rounds(ids: set) -> list[dict]:
            return list({a["schedule_id"]: {**a, "sla_days": sla[a["contract_id"]]} for a in assets
                         if a["contract_id"] in ids and a["schedule_id"] and not next(
                             c for c in contracts if c["id"] == a["contract_id"])["renewed"]}.values())

        for k in contractors:
            ids = {c["id"] for c in contracts if c["contractor_id"] == k["id"]}
            k["performance"] = performance([v for v in visits if v["contractor_id"] == k["id"]], rounds(ids), today)
        live = rounds({c["id"] for c in contracts})
        return {"contractors": contractors, "contracts": contracts, "visits": visits, "summary": {
            "active": sum(c["state"] in ("active", "expiring") and not c["renewed"] for c in contracts),
            "upcoming": sum(s["active"] and not s["waiting"] and 0 <= (s["next_due"] - today).days <= 7 for s in live),
            "overdue": sum(s["active"] and not s["waiting"] and s["next_due"] < today for s in live),
            "expiring": sum(c["state"] == "expiring" and not c["renewed"] for c in contracts)}}

    def options(self) -> dict:
        return {"devices": self._all("select d.code, d.name, s.name as site from wg.device d join wg.site s on s.id = d.site_id order by d.name"),
                "officers": self._all("select username, full_name from wg.app_user where active and role <> 'viewer' order by full_name"),
                "spares": self._all("select q.ref, p.name, q.quantity::float8 as quantity from wg.spare_request q join wg.spare_part p"
                                    " on p.id = q.part_id where q.status = 'issued' and not exists (select 1 from wg.contract_visit v"
                                    " join wg.maintenance_record r on r.id = v.record_id where q.ref = any(v.spare_refs)"
                                    " and r.review_status in ('submitted', 'approved')) order by q.ref desc limit 100")}

    def check_import(self, kind: str, rows: list[dict]) -> list[dict]:
        contractors = {r["name"].lower(): r["id"] for r in self._all("select id::text, name from wg.contractor")}
        numbers = {(r["contractor_id"], r["number"].lower()) for r in self._all("select contractor_id::text, number from wg.contract")}
        officers = {r["username"].lower() for r in self.options()["officers"]}
        devices = {r["code"] for r in self._all("select code from wg.device")}
        seen, out = set(), []
        for raw in rows:
            r, errors = {k: str(v or "").strip() for k, v in raw.items()}, []
            if kind == "contractors":
                name = r.get("name", "").lower()
                if len(name) < 2 or len(r.get("contact_person", "")) < 2:
                    errors.append("name and contact_person are required")
                digits = r.get("phone", "")
                if not 7 <= len(digits) <= 20 or any(ch not in "0123456789+() -" for ch in digits):
                    errors.append("phone is not valid")
                if name in contractors or name in seen:
                    errors.append("duplicate contractor")
                seen.add(name)
            else:
                who = contractors.get(r.get("contractor", "").lower())
                if not who:
                    errors.append("contractor is not recorded")
                if r.get("kind", "").lower() not in ("amc", "warranty"):
                    errors.append("kind must be amc or warranty")
                for column in ("start_date", "end_date", "defect_liability_end"):
                    if r.get(column) or column != "defect_liability_end":
                        try:
                            date.fromisoformat(r.get(column, ""))
                        except ValueError:
                            errors.append(f"{column} must be YYYY-MM-DD")
                for column, needed in (("frequency_days", r.get("kind", "").lower() == "amc"), ("sla_days", False)):
                    if (needed or r.get(column)) and not r.get(column, "").isdigit():
                        errors.append(f"{column} must be a whole number")
                if r.get("amount") and not r["amount"].replace(".", "", 1).isdigit():
                    errors.append("amount must be a number")
                codes = [x.strip() for x in r.get("asset_codes", "").split(";") if x.strip()]
                if not codes or set(codes) - devices:
                    errors.append("asset_codes must list registered device codes, separated by ;")
                if r.get("officer", "").lower() not in officers:
                    errors.append("officer must be an active username")
                key = (who, r.get("number", "").lower())
                if not key[1] or key in numbers or key in seen:
                    errors.append("number is missing or duplicate")
                seen.add(key)
            out.append({**r, "errors": errors})
        return out

    def commit_import(self, actor: str, kind: str, rows: list[dict]) -> int:
        with self.conn.transaction():
            checked = self.check_import(kind, rows)
            bad = sum(bool(r["errors"]) for r in checked)
            if bad:
                raise ContractError(f"{bad} row(s) have problems. Nothing was saved")
            ids = {r["name"].lower(): r["id"] for r in self._all("select id::text, name from wg.contractor")}
            officers = {r["username"].lower(): r["username"] for r in self.options()["officers"]}
            for r in checked:
                if kind == "contractors":
                    self.save_contractor(actor, None, {**{c: r.get(c) or None for c in CONTRACTOR_COLUMNS}, "active": True})
                else:
                    self.save_contract(actor, {
                        "contractor_id": ids[r["contractor"].lower()], "kind": r["kind"].lower(), "number": r["number"],
                        "start_date": date.fromisoformat(r["start_date"]), "end_date": date.fromisoformat(r["end_date"]),
                        "dlp_end": date.fromisoformat(r["defect_liability_end"]) if r.get("defect_liability_end") else None,
                        "responsibilities": r.get("responsibilities") or None, "first_service": None,
                        "frequency_days": int(r["frequency_days"]) if r.get("frequency_days") else None,
                        "amount": float(r["amount"]) if r.get("amount") else None, "sla_days": int(r.get("sla_days") or 0),
                        "sla_terms": r.get("sla_terms") or None, "officer": officers[r["officer"].lower()],
                        "assets": [x.strip() for x in r["asset_codes"].split(";") if x.strip()]})
        return len(checked)
