"""Automation for water sources: seasonal scheduling, sensor readings, shortage suggestions and risk results.

It only uses verified or confirmed records and approved rules. Anything it cannot find is listed as missing;
nothing is estimated. Every result still needs approval by an officer."""

import logging
import re
from datetime import date, timedelta

from psycopg.types.json import Jsonb

from .seasonal import SYSTEM, SeasonalRepo, today
from .source_risk import SourceError, classify, compute_factors

log = logging.getLogger(__name__)
_SOURCE = ("id::text, scheme_id::text, site_id::text, name, source_type, location, priority, priority_ref, "
           "required_mld, required_ref, required_by, shortages_checked_on, shortages_checked_by")


def season_dates(c: dict, year: int) -> tuple[date, date, date]:
    def day(month, dom):  # 29 February falls back to the 28th
        try:
            return date(year, month, dom)
        except ValueError:
            return date(year, month, dom - 1)

    end = day(c["end_month"], c["end_day"])
    return day(c["start_month"], c["start_day"]), end, end + timedelta(days=c["due_days"])


class AutoRepo(SeasonalRepo):
    # ---- seasonal calendar -------------------------------------------------------------------------
    def calendar(self) -> list[dict]:
        return self._all("select id::text, scheme_id::text, season, start_month, start_day, end_month, end_day, due_days, "
                         "approval_reference, status, created_by, approved_by from wg.season_calendar "
                         "where status <> 'retired' order by scheme_id, season, created_at")

    def add_calendar(self, actor: str, b: dict) -> dict:
        if not self._one("select 1 from wg.scheme where id = %s", (b["scheme_id"],)):
            raise SourceError("Scheme not found")
        keys = ("scheme_id", "season", "start_month", "start_day", "end_month", "end_day", "due_days", "approval_reference")
        return self._write(actor, "source.calendar.add", None,
                           f"insert into wg.season_calendar({', '.join(keys)}, created_by) "
                           f"values ({', '.join(['%s'] * 9)}) returning id::text", (*(b[k] for k in keys), actor))

    def approve_calendar(self, actor: str, calendar_id: str) -> dict:
        row = self._one("select scheme_id, season, status, created_by from wg.season_calendar where id = %s for update",
                        (calendar_id,))
        self._check_decision(row, actor, "created_by", "Calendar entry")
        self.conn.execute("update wg.season_calendar set status = 'retired' where scheme_id = %s and season = %s "
                          "and status = 'approved'", (row["scheme_id"], row["season"]))
        return self._write(actor, "source.calendar.approve", calendar_id,
                           "update wg.season_calendar set status = 'approved', approved_by = %s, approved_at = now() "
                           "where id = %s returning id::text", (actor, calendar_id))

    def _schedule_from_calendar(self, src: dict) -> None:
        """This year's windows. A window that had already closed when the calendar was approved is not back-filled."""
        year = today().year
        for c in self._all("select *, (approved_at at time zone 'Asia/Kolkata')::date as approved_on "
                           "from wg.season_calendar where scheme_id = %s and status = 'approved'", (src["scheme_id"],)):
            start, end, due = season_dates(c, year)
            if end < c["approved_on"]:
                continue
            row = self._one("insert into wg.source_seasonal(source_id, season, year, window_start, window_end, due_date, "
                            "scheduled_by) values (%s,%s,%s,%s,%s,%s,%s) on conflict (source_id, season, year) "
                            "do nothing returning id::text", (src["id"], c["season"], year, start, end, due, SYSTEM))
            if row:
                self._audit("source.seasonal.schedule", src["id"])

    def _audit(self, action: str, source_id: str) -> None:
        self.conn.execute("insert into wg.audit_log(actor, action, entity, entity_id) values (%s,%s,'water_source',%s)",
                          (SYSTEM, action, source_id))

    def _submit_sensor_readings(self, source_id: str) -> None:
        """Once a window has closed, its last reliable sensor reading goes to review. A rejected one is not resent."""
        mapped = self.mapping(source_id)
        if not mapped:
            return
        for r in self._all("select id::text, window_start, window_end from wg.source_seasonal where source_id = %s "
                           "and status = 'scheduled' and window_end < %s", (source_id, today())):
            found = self.reading(mapped, r["window_start"], r["window_end"])
            if not found:
                continue
            self.conn.execute(
                "update wg.source_seasonal set status = 'submitted', data_source = 'sensor', tag_id = %s, level = %s, "
                "level_unit = %s, level_basis = %s, measured_at = %s, submitted_by = %s, observations = %s where id = %s",
                (mapped["tag_id"], found["value"], mapped["unit"], mapped["basis"], found["ts"], SYSTEM,
                 "Last reliable sensor reading in the window, recorded automatically", r["id"]))
            self._audit("source.seasonal.submit", source_id)

    # ---- risk evaluation ---------------------------------------------------------------------------
    def _src(self, source_id: str, lock: bool = False) -> dict:
        row = self._one(f"select {_SOURCE} from wg.water_source where id = %s{' for update' if lock else ''}", (source_id,))
        if row is None:
            raise LookupError("Source not found")
        return row

    def evaluate(self, src: dict) -> dict:
        """Today's result from the records on file. Reads only."""
        on, sid = today(), src["id"]
        rs = self._one("select id::text, title, approval_reference, inspection_valid_days, shortage_lookback_years, rules "
                       "from wg.source_risk_rule_set where scheme_id = %s and status = 'approved'", (src["scheme_id"],))
        valid_from = on - timedelta(days=rs["inspection_valid_days"]) if rs else None
        inspection = rs and self._one(
            "select inspected_on, inspector, condition, observations from wg.source_inspection where source_id = %s "
            "and status = 'verified' and inspected_on between %s and %s order by inspected_on desc, created_at desc limit 1",
            (sid, valid_from, on))
        shortages = self._all("select started_on, ended_on, reference from wg.source_shortage where source_id = %s "
                              "order by started_on", (sid,))
        pair = self._one(
            "select a.year, a.id::text as pre_id, b.id::text as post_id, "
            "coalesce(a.official_mld, a.availability_mld) as pre, coalesce(b.official_mld, b.availability_mld) as post, "
            "coalesce(a.official_ref, a.availability_ref) as pre_ref, coalesce(b.official_ref, b.availability_ref) as post_ref, "
            "case when a.availability_mld is null and a.official_mld is not null then a.decided_by end as pre_by, "
            "case when b.availability_mld is null and b.official_mld is not null then b.decided_by end as post_by "
            "from wg.source_seasonal a join wg.source_seasonal b on b.source_id = a.source_id and b.year = a.year "
            "and b.season = 'post_monsoon' and b.status = 'verified' where a.source_id = %s and a.season = 'pre_monsoon' "
            "and a.status = 'verified' and a.year >= %s and coalesce(a.official_mld, a.availability_mld) is not null "
            "and coalesce(b.official_mld, b.availability_mld) is not null order by a.year desc limit 1", (sid, on.year - 1))
        # "no shortage recorded" only counts as "no shortage" after someone has confirmed the register is complete
        checked = bool(rs and src["shortages_checked_on"] and src["shortages_checked_on"] >= valid_from)
        inputs = {"required_quantity": src["required_mld"], "shortage_history_checked": checked,
                  "lean_availability": pair and pair["pre"], "normal_availability": pair and pair["post"],
                  "availability_reference": pair and f"Verified seasonal results {pair['year']}: "
                  f"{pair['pre_ref'] or 'no reference'}; {pair['post_ref'] or 'no reference'}"}
        factors = compute_factors(inputs, shortages, inspection, on, rs["shortage_lookback_years"] if rs else None)
        level, reasons = classify(rs["rules"] if rs else None, factors)
        evidence = {
            "rule_set": rs and f"{rs['title']} ({rs['approval_reference']})",
            "inspection": inspection and f"{inspection['inspected_on']} by {inspection['inspector']}: {inspection['observations']}",
            "shortages": [f"{s['started_on']} to {s['ended_on'] or 'ongoing'} ({s['reference']})" for s in shortages],
            "availability_reference": inputs["availability_reference"],
            "seasonal": pair and f"{pair['year']}: pre-monsoon {pair['pre']} MLD, post-monsoon {pair['post']} MLD",
            # people who typed a figure nobody else has checked; they may not approve this result
            "entered_by": sorted({x for x in (src["required_by"] if src["required_mld"] else None,
                                              src["shortages_checked_by"] if checked else None,
                                              pair and pair["pre_by"], pair and pair["post_by"]) if x}),
        }
        fingerprint = repr((rs and rs["id"], level, inputs["required_quantity"], inputs["lean_availability"],
                            inputs["normal_availability"], checked, evidence["inspection"], evidence["shortages"]))
        return {"rule_set_id": rs and rs["id"], "level": level, "reasons": reasons, "factors": factors,
                "evidence": evidence, "inputs": {**inputs, "fingerprint": fingerprint},
                "missing": self._missing(src, rs, factors) if level == "insufficient" else []}

    def _missing(self, src: dict, rs: dict | None, factors: dict) -> list[dict]:
        """What is needed, and where to do it. `key` tells the screen which action to offer."""
        if not rs:
            return [{"key": "rules", "text": "Approve the DSS risk rules for this scheme"}]
        used = {r["factor"] for r in rs["rules"]}
        out = []
        if factors["field_condition"] is None:
            waiting = self._one("select 1 from wg.source_inspection where source_id = %s and status = 'pending'", (src["id"],))
            out.append({"key": "verify_inspection", "text": "Verify the waiting field inspection"} if waiting else
                       {"key": "inspection", "text": "Add a recent field inspection"})
        availability = [k for k in ("availability_pct", "seasonal_drop_pct") if k in used and factors[k] is None]
        if "availability_pct" in availability and not src["required_mld"]:
            out.append({"key": "requirement", "text": "Enter the daily water requirement (once per source)"})
        if availability and (src["required_mld"] or "seasonal_drop_pct" in availability
                             or factors["seasonal_drop_pct"] is None):
            out.append({"key": "seasonal", "text": "Verify pre- and post-monsoon results with availability in MLD"})
        if any(k in used and factors[k] is None for k in ("shortage_count", "shortage_days")):
            out.append({"key": "shortages", "text": "Confirm that the shortage records are complete"})
        if not out:
            out.append({"key": "rules", "text": "The approved rules do not cover these values; review the rules"})
        return out

    def _latest(self, source_id: str) -> dict | None:
        return self._one("select id::text, status, risk_level, inputs, assessed_by from wg.source_assessment "
                         "where source_id = %s order by created_at desc limit 1", (source_id,))

    def refresh(self, source_id: str) -> None:
        """Schedule, collect readings, and prepare a result for approval when the evidence has changed."""
        src = self._src(source_id, lock=True)
        self._schedule_from_calendar(src)
        self._submit_sensor_readings(source_id)
        e, last = self.evaluate(src), self._latest(source_id)
        if e["level"] != "insufficient" and (not last or last["inputs"].get("fingerprint") != e["inputs"]["fingerprint"]):
            self.conn.execute(
                "insert into wg.source_assessment(source_id, rule_set_id, assessed_on, inputs, factors, evidence, reasons, "
                "risk_level, assessed_by, created_at) values (%s,%s,%s,%s,%s,%s,%s,%s,%s,clock_timestamp())",
                (source_id, e["rule_set_id"], today(), Jsonb(e["inputs"]), Jsonb(e["factors"]), Jsonb(e["evidence"]),
                 Jsonb(e["reasons"]), e["level"], SYSTEM))
            self._audit("source.assess", source_id)
        self.conn.commit()

    def refresh_for(self, table: str, row_id: str) -> None:
        assert table in ("source_inspection", "source_seasonal")
        row = self._one(f"select source_id::text from wg.{table} where id = %s", (row_id,))
        if row:
            self.refresh(row["source_id"])

    def refresh_all(self) -> int:
        ids = [r["id"] for r in self._all("select id::text from wg.water_source")]
        done = 0
        for sid in ids:  # one bad source must not stop the others
            try:
                self.refresh(sid)
                done += 1
            except Exception:
                self.conn.rollback()
                log.exception("could not refresh water source %s", sid)
        return done

    def decide_assessment(self, actor: str, assessment_id: str, approve: bool, note: str | None) -> dict:
        row = self._one("select source_id::text, status, assessed_by, evidence from wg.source_assessment where id = %s",
                        (assessment_id,))
        if row and row["status"] == "pending" and row["assessed_by"] == SYSTEM and approve:
            if actor in row["evidence"].get("entered_by", []):
                raise SourceError("Another officer must approve this; you entered one of the figures it uses")
            latest = self._latest(row["source_id"])
            now = self.evaluate(self._src(row["source_id"]))
            if latest["id"] != assessment_id or latest["inputs"].get("fingerprint") != now["inputs"]["fingerprint"]:
                raise SourceError("The records have changed since this result was prepared; it cannot be approved")
        return super().decide_assessment(actor, assessment_id, approve, note)

    # ---- one-time facts and confirmed incidents ------------------------------------------------------
    def set_requirement(self, actor: str, source_id: str, mld: float, ref: str) -> dict:
        return self._write(actor, "source.requirement", source_id,
                           "update wg.water_source set required_mld = %s, required_ref = %s, required_by = %s "
                           "where id = %s returning id::text", (mld, ref, actor, source_id))

    def check_shortages(self, actor: str, source_id: str) -> dict:
        return self._write(actor, "source.shortage.check", source_id,
                           "update wg.water_source set shortages_checked_on = %s, shortages_checked_by = %s "
                           "where id = %s returning id::text", (today(), actor, source_id))

    def incident_candidates(self, src: dict) -> list[dict]:
        """Closed and approved supply incidents, with a confirmed cause, at the source's site. An officer decides
        whether each was caused by the source; none is counted automatically."""
        return self._all(
            "select i.id::text, i.ref, i.title, i.confirmed_cause, "
            "(i.created_at at time zone 'Asia/Kolkata')::date as started_on, "
            "(i.closed_at at time zone 'Asia/Kolkata')::date as ended_on from wg.incident i "
            "where i.site_id = %s and i.category = 'supply' and i.status = 'closed' and i.approved_by is not null "
            "and i.confirmed_cause is not null and not exists (select 1 from wg.source_shortage h "
            "where h.source_id = %s and h.incident_id = i.id) order by i.created_at desc", (src["site_id"], src["id"]))

    def shortage_from_incident(self, actor: str, source_id: str, b: dict) -> dict:
        found = {i["id"]: i for i in self.incident_candidates(self._src(source_id, lock=True))}.get(b["incident_id"])
        if not found:
            raise SourceError("This incident cannot be linked to this source")
        return self._write(actor, "source.shortage", source_id,
                           "insert into wg.source_shortage(source_id, started_on, ended_on, details, reference, "
                           "recorded_by, incident_id) values (%s,%s,%s,%s,%s,%s,%s) returning id::text",
                           (source_id, b["started_on"], b["ended_on"], found["confirmed_cause"], found["ref"], actor,
                            found["id"]))

    # ---- screens -------------------------------------------------------------------------------------
    def suggest_sensors(self, src: dict) -> list[dict]:
        """Eligible level sensors, best first: at the linked site, matching names, and actually sending data."""
        sensors = self.eligible_sensors(src["id"])
        if not sensors:
            return []
        facts = {r["id"]: r for r in self._all(
            "select t.id::text, d.site_id::text, (select o.ts from wg.observation o where o.tag_num = t.num "
            "and o.value is not null and o.quality & 73 = 0 order by o.ts desc limit 1) as last_at "
            "from wg.tag t join wg.device d on d.id = t.device_id where t.id = any(%s::uuid[])", ([s["id"] for s in sensors],))}
        words = {w for w in re.findall(r"[a-z0-9]{3,}", f"{src['name']} {src['location']}".lower())}
        for s in sensors:
            f = facts[s["id"]]
            same = f["site_id"] == src["site_id"]
            shared = sorted(words & set(re.findall(r"[a-z0-9]{3,}", s["label"].lower())))
            s["last_at"] = f["last_at"]
            s["why"] = [t for t, yes in (("At the linked site", same), (f"Name matches: {', '.join(shared)}", shared),
                                         ("Has readings", f["last_at"]), ("No readings yet", not f["last_at"])) if yes]
            s["score"] = 4 * same + 2 * bool(shared) + bool(f["last_at"])
        return sorted(sensors, key=lambda s: (-s["score"], s["label"]))

    def level_history(self, source_id: str) -> dict:
        m = self.mapping(source_id)
        if not m:
            return {"latest": None, "months": []}
        where = "from wg.observation where tag_num = %s and value is not null and quality & 73 = 0"
        return {"latest": self._one(f"select value, ts {where} order by ts desc limit 1", (m["num"],)),
                "months": self._all(
                    "select to_char(ts at time zone 'Asia/Kolkata', 'YYYY-MM') as month, min(value) as low, "
                    f"max(value) as high, count(*) as readings {where} and ts >= now() - interval '24 months' "
                    "group by 1 order by 1 desc", (m["num"],))}

    def workspace(self, source_id: str) -> dict:
        src = self._src(source_id)
        e = self.evaluate(src)
        last = self._latest(source_id)
        current = bool(last and last["inputs"].get("fingerprint") == e["inputs"]["fingerprint"])
        return {"source": src, "evaluation": e, "current_assessment_id": last["id"] if current else None,
                "sensor": self.mapping(source_id), "suggested_sensors": self.suggest_sensors(src),
                "history": self.level_history(source_id), "incidents": self.incident_candidates(src)}

    def list_with_actions(self) -> list[dict]:
        rows = self.list_sources()
        for r in rows:
            e = self.evaluate(self._src(r["id"]))
            waiting = self._one("select count(*) filter (where status = 'submitted') as review, count(*) filter "
                                "(where status in ('scheduled','rejected') and due_date < %s) as overdue "
                                "from wg.source_seasonal where source_id = %s", (today(), r["id"]))
            if r["status"] == "pending":
                r["next_action"] = "Approve the risk result"
            elif waiting["review"]:
                r["next_action"] = "Review seasonal reading"
            elif waiting["overdue"]:
                r["next_action"] = "Record overdue seasonal reading"
            else:
                r["next_action"] = e["missing"][0]["text"] if e["missing"] else None
            if r["status"] == "not_assessed" and e["level"] == "insufficient":
                r["reasons"] = e["reasons"]
        return rows


