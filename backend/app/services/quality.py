"""Data-quality engine (DATA-04) — evaluates stored telemetry and maintains wg.quality_issue.

Status vocabulary and reason codes follow "Telemetry Quality and Calibration Rules":
GOOD, SUSPECT, BAD, MISSING, UNKNOWN; an absent reading is never treated as zero.

Evaluation time ("as of") defaults to the newest stored reading, so a historical export is judged
against its own end time rather than the wall clock.
"""

import json
import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta

ENGINE_VERSION = "quality/1"

# observation.quality bits
Q_OUT_OF_RANGE = 1
Q_RATE_SPIKE = 8

CAL_DEPENDENT = ("flow_rate", "level", "pressure", "ph", "turbidity", "chlorine")
VARYING = ("level", "pressure", "ph", "turbidity", "chlorine", "flow_rate")
SPIKE_QUANTITIES = ("level", "pressure", "ph", "turbidity", "chlorine")


# ---------------------------------------------------------------- single-reading classification
@dataclass(frozen=True)
class Reading:
    status: str                       # GOOD | SUSPECT | BAD | MISSING | UNKNOWN
    reasons: tuple[str, ...] = field(default_factory=tuple)


def classify_reading(sample_present: bool, raw: str | None, range_min: float | None = None,
                     range_max: float | None = None) -> Reading:
    """Classify one expected sample. Zero, null, invalid and absent stay distinct."""
    if not sample_present:
        return Reading("MISSING", ("COMM_LOSS",))
    if raw is None or raw.strip().upper() in ("", "N/A", "NA", "NULL", "-"):
        return Reading("BAD", ("NULL_VALUE",))
    try:
        value = float(raw.strip().split()[0])
    except (ValueError, IndexError):
        return Reading("BAD", ("INVALID_PAYLOAD",))
    if not math.isfinite(value):
        return Reading("BAD", ("NON_FINITE",))
    if (range_min is not None and value < range_min) or (range_max is not None and value > range_max):
        return Reading("BAD", ("OUT_OF_RANGE",))
    return Reading("GOOD")


# ---------------------------------------------------------------- engine
class QualityEngine:
    def __init__(self, conn, as_of: datetime | None = None):
        self.conn = conn
        self.as_of = as_of or conn.execute("select max(ts) as t from wg.observation").fetchone()["t"]
        self.run_started = conn.execute("select now() as t").fetchone()["t"]
        self.rules = {r["code"]: r for r in conn.execute("select * from wg.quality_rule where enabled")}
        self.counts: dict[str, int] = {}

    # -- helpers
    def _param(self, rule: str, key: str, default: float) -> float:
        return ((self.rules.get(rule) or {}).get("params") or {}).get(key, default)

    def _issue(self, rule: str, fingerprint: str, started, ended, detail: dict, tag_id=None, device_id=None,
               severity: str | None = None) -> None:
        if rule not in self.rules:      # switched off
            return
        sev = severity or self.rules[rule]["severity"]
        row = self.conn.execute(
            """
            insert into wg.quality_issue(tag_id, device_id, rule_code, severity, started_at, ended_at, detail,
                                         fingerprint, last_evaluated_at)
            values (%s, %s, %s, %s, %s, %s, %s, %s, now())
            on conflict (fingerprint) do update set
                ended_at = excluded.ended_at, detail = excluded.detail, severity = excluded.severity,
                last_evaluated_at = now(), updated_at = now(),
                status = case when wg.quality_issue.status = 'resolved' and wg.quality_issue.assigned_to is null
                              then 'open' else wg.quality_issue.status end
            returning id, (xmax = 0) as inserted
            """,
            (tag_id, device_id, rule, sev, started, ended, json.dumps(detail, default=str), fingerprint),
        ).fetchone()
        if row["inserted"]:
            self.conn.execute(
                "insert into wg.quality_issue_event(issue_id, actor, action, note) values (%s, %s, 'detected', %s)",
                (row["id"], ENGINE_VERSION, f"as of {self.as_of:%Y-%m-%d %H:%M} UTC"),
            )
        self.counts[rule] = self.counts.get(rule, 0) + 1

    # -- checks
    def out_of_range(self) -> None:
        self.conn.execute(
            f"update wg.observation o set quality = (o.quality | {Q_OUT_OF_RANGE}) from wg.tag t "
            "where t.num = o.tag_num and t.kind = 'instant' and "
            "((t.range_max is not null and o.value > t.range_max) or (t.range_min is not null and o.value < t.range_min)) "
            f"and (o.quality & {Q_OUT_OF_RANGE}) = 0"
        )
        for r in self.conn.execute(
            """
            select t.id, t.code, t.range_min, t.range_max, t.unit, count(*) n, min(o.ts) st, max(o.ts) en,
                   min(o.value) vmin, max(o.value) vmax
            from wg.observation o join wg.tag t on t.num = o.tag_num
            where (o.quality & %s) <> 0 group by t.id
            """,
            (Q_OUT_OF_RANGE,),
        ).fetchall():
            self._issue("OUT_OF_RANGE", f"OUT_OF_RANGE|{r['id']}", r["st"], r["en"], {
                "stored_rows": r["n"], "min_seen": r["vmin"], "max_seen": r["vmax"],
                "expected": [r["range_min"], r["range_max"]], "unit": r["unit"],
            }, tag_id=r["id"])

    def rate_spike(self) -> None:
        frac = self._param("RATE_SPIKE", "fraction_of_span", 0.5)
        rows = self.conn.execute(
            """
            with x as (
                select t.id, t.num, t.range_min, t.range_max, o.ts, o.value,
                       lag(o.value) over (partition by o.tag_num order by o.ts) pv
                from wg.observation o join wg.tag t on t.num = o.tag_num
                where t.quantity = any(%s) and t.range_max is not null and t.range_min is not null
            )
            select id, num, count(*) n, min(ts) st, max(ts) en, max(abs(value - pv)) biggest
            from x where pv is not null and abs(value - pv) > %s * (range_max - range_min)
            group by id, num
            """,
            (list(SPIKE_QUANTITIES), frac),
        ).fetchall()
        for r in rows:
            self._issue("RATE_SPIKE", f"RATE_SPIKE|{r['id']}", r["st"], r["en"],
                        {"jumps": r["n"], "biggest_jump": r["biggest"]}, tag_id=r["id"])

    def flatline(self) -> None:
        hours = self._param("FLATLINE", "min_hours", 12)
        rows = self.conn.execute(
            """
            with x as (
                select o.tag_num, o.ts, o.value,
                       lag(o.value) over (partition by o.tag_num order by o.ts) pv
                from wg.observation o join wg.tag t on t.num = o.tag_num
                where t.quantity = any(%s) and t.kind = 'instant'
            ), g as (
                select *, sum(case when pv is distinct from value then 1 else 0 end)
                          over (partition by tag_num order by ts) grp from x
            ), runs as (
                select tag_num, grp, min(ts) st, max(ts) en, min(value) v from g group by tag_num, grp
            )
            select t.id, t.quantity, r.st, r.en, r.v, extract(epoch from r.en - r.st) / 3600 h
            from runs r join wg.tag t on t.num = r.tag_num
            where r.en - r.st >= make_interval(secs => %s * 3600)
              and not (t.quantity = 'flow_rate' and r.v = 0)   -- idle line at zero flow is normal
            order by t.id, h desc
            """,
            (list(VARYING), hours),
        ).fetchall()
        by_tag: dict = {}
        for r in rows:
            by_tag.setdefault(r["id"], []).append(r)
        for tag_id, runs in by_tag.items():
            top = runs[0]
            self._issue("FLATLINE", f"FLATLINE|{tag_id}", top["st"], top["en"], {
                "stuck_value": top["v"], "longest_hours": round(top["h"], 1), "runs": len(runs),
                "total_hours": round(sum(r["h"] for r in runs), 1),
            }, tag_id=tag_id)

    def missing(self) -> None:
        """Gaps between stored rows. Storage keeps a heartbeat every 15 min, so a longer gap is missing data."""
        min_gap = self._param("MISSING", "min_gap_minutes", 30)
        self.conn.execute("delete from wg.tag_quality_summary")
        rows = self.conn.execute(
            """
            with x as (
                select o.tag_num, o.ts, lead(o.ts) over (partition by o.tag_num order by o.ts) nx
                from wg.observation o join wg.tag t on t.num = o.tag_num
                where t.kind not in ('hourly_total', 'daily_total')
            ), s as (
                select tag_num, min(ts) first_ts, max(ts) last_ts,
                       count(*) filter (where nx - ts > make_interval(secs => %s * 60)) gaps,
                       coalesce(sum(extract(epoch from nx - ts) - 30) filter (where nx - ts > interval '16 minutes'), 0) missing_s,
                       max(nx - ts) longest
                from x group by tag_num
            )
            select t.id, s.* from s join wg.tag t on t.num = s.tag_num
            """,
            (min_gap,),
        ).fetchall()
        for r in rows:
            r["missing_s"] = float(r["missing_s"])
            window = max((self.as_of - r["first_ts"]).total_seconds(), 1)
            trailing = max((self.as_of - r["last_ts"]).total_seconds() - 30, 0)
            completeness = max(0.0, 100 * (1 - (r["missing_s"] + trailing) / window))
            self.conn.execute(
                "insert into wg.tag_quality_summary(tag_id, as_of, first_ts, last_ts, gaps, missing_hours, completeness) "
                "values (%s, %s, %s, %s, %s, %s, %s)",
                (r["id"], self.as_of, r["first_ts"], r["last_ts"], r["gaps"],
                 round((r["missing_s"] + trailing) / 3600, 2), round(completeness, 2)),
            )
            if r["gaps"]:
                self._issue("MISSING", f"MISSING|{r['id']}", r["first_ts"], r["last_ts"], {
                    "gaps": r["gaps"], "missing_hours": round(r["missing_s"] / 3600, 1),
                    "longest_gap_hours": round(r["longest"].total_seconds() / 3600, 1),
                    "completeness_pct": round(completeness, 1),
                }, tag_id=r["id"])

    def counter_reset(self) -> None:
        rows = self.conn.execute(
            """
            with x as (
                select t.id, t.kind, o.ts, o.value,
                       lag(o.value) over (partition by o.tag_num order by o.ts) pv,
                       (o.ts at time zone 'Asia/Kolkata') local_ts
                from wg.observation o join wg.tag t on t.num = o.tag_num
                where t.kind in ('counter', 'daily_counter', 'monthly_counter')
            )
            select id, count(*) n, min(ts) st, max(ts) en, max(pv - value) biggest_drop
            from x
            where pv is not null and value < pv - 0.001
              and not (kind = 'daily_counter' and (local_ts::time >= '23:30' or local_ts::time <= '00:30'))
              and not (kind = 'monthly_counter' and extract(day from local_ts) = 1 and local_ts::time <= '00:30')
            group by id
            """
        ).fetchall()
        for r in rows:
            self._issue("COUNTER_RESET", f"COUNTER_RESET|{r['id']}", r["st"], r["en"],
                        {"decreases": r["n"], "biggest_drop": r["biggest_drop"]}, tag_id=r["id"])

    def comm_loss(self) -> None:
        silence = timedelta(minutes=self._param("COMM_LOSS", "max_silence_minutes", 60))
        for d in self.conn.execute(
            """
            select d.id, d.code, d.name, max(tl.ts) last_ts
            from wg.device d left join wg.tag t on t.device_id = d.id left join wg.tag_latest tl on tl.tag_id = t.id
            group by d.id
            """
        ).fetchall():
            if d["last_ts"] is None:
                self._issue("COMM_LOSS", f"COMM_LOSS|{d['id']}", self.as_of, None,
                            {"last_reading": None, "note": "no readings in any imported file"}, device_id=d["id"])
            elif self.as_of - d["last_ts"] > silence:
                self._issue("COMM_LOSS", f"COMM_LOSS|{d['id']}", d["last_ts"], None, {
                    "last_reading": d["last_ts"], "silent_hours": round((self.as_of - d["last_ts"]).total_seconds() / 3600, 1),
                }, device_id=d["id"])

    def calibration(self) -> None:
        for d in self.conn.execute(
            """
            select d.id, d.calibration_interval_days,
                   (select c.valid_from from wg.calibration c where c.device_id = d.id and c.state = 'approved'
                      and c.valid_from <= %s::date and (c.valid_to is null or c.valid_to > %s::date) limit 1) approved_from,
                   (select max(c.valid_from) from wg.calibration c where c.device_id = d.id) last_known
            from wg.device d
            where exists (select 1 from wg.tag t where t.device_id = d.id and t.quantity = any(%s))
            """,
            (self.as_of, self.as_of, list(CAL_DEPENDENT)),
        ).fetchall():
            if d["approved_from"]:
                continue
            if d["last_known"] and d["last_known"] + timedelta(days=d["calibration_interval_days"]) < self.as_of.date():
                self._issue("CAL_EXPIRED", f"CAL|{d['id']}", self.as_of, None, {
                    "last_known_calibration": d["last_known"], "interval_days": d["calibration_interval_days"],
                }, device_id=d["id"])
            else:
                self._issue("CAL_UNKNOWN", f"CAL|{d['id']}", self.as_of, None, {
                    "last_known_calibration": d["last_known"],
                    "note": "Mirrant date only; no approved certificate" if d["last_known"] else "no calibration record",
                }, device_id=d["id"])

    def rejected_rows(self) -> None:
        for r in self.conn.execute(
            """
            select b.id batch_id, b.file_name, b.tag_id, r.reason_code, count(*) n,
                   min(r.raw) sample, count(*) filter (where r.status = 'open') open_n
            from wg.rejected_row r join wg.import_batch b on b.id = r.batch_id
            group by b.id, r.reason_code
            """
        ).fetchall():
            if not r["open_n"]:
                continue
            self._issue(r["reason_code"], f"{r['reason_code']}|{r['batch_id']}", self.as_of, None, {
                "file": r["file_name"], "rows": r["n"], "open_rows": r["open_n"], "sample": r["sample"],
                "batch_id": r["batch_id"],
            }, tag_id=r["tag_id"])

    def duplicates(self) -> None:
        """Files where the same time appears more than once. Conflicting values raise the severity."""
        for b in self.conn.execute(
            "select id, file_name, tag_id, rows_duplicate, rows_conflict, first_ts, last_ts from wg.import_batch "
            "where rows_duplicate > 0 and status = 'done'"
        ).fetchall():
            self._issue("DUPLICATE_ROW", f"DUPLICATE_ROW|{b['id']}", b["first_ts"] or self.as_of, b["last_ts"], {
                "file": b["file_name"], "repeated_rows": b["rows_duplicate"], "different_values": b["rows_conflict"],
                "kept": "the last row of each time",
            }, tag_id=b["tag_id"], severity="warning" if b["rows_conflict"] else None)

    def cross_sensor(self) -> None:
        """Pump running with no flow, or flow with all pumps stopped, for >= min_minutes."""
        min_minutes = self._param("CROSS_SENSOR_MISMATCH", "min_minutes", 30)
        devices = self.conn.execute(
            """
            select d.id, array_agg(t.num) filter (where t.code ~ '^P\\d_STATUS$') pumps,
                   array_agg(t.num) filter (where t.code ~ '^FM\\d_FLOW_RATE$') flows
            from wg.device d join wg.tag t on t.device_id = d.id
            join wg.tag_latest tl on tl.tag_id = t.id
            group by d.id
            """
        ).fetchall()
        for d in devices:
            if not d["pumps"] or not d["flows"]:
                continue
            series = {}
            for num in d["pumps"] + d["flows"]:
                series[num] = self.conn.execute(
                    "select ts, value from wg.observation where tag_num = %s order by ts", (num,)
                ).fetchall()
            start = max(s[0]["ts"] for s in series.values() if s)
            end = min(s[-1]["ts"] for s in series.values() if s)
            if end <= start:
                continue
            idx = {k: 0 for k in series}

            def value_at(num, t):
                s, i = series[num], idx[num]
                while i + 1 < len(s) and s[i + 1]["ts"] <= t:
                    i += 1
                idx[num] = i
                return s[i]["value"]

            runs = {"pump_on_no_flow": [], "flow_without_pump": []}
            current: dict[str, datetime | None] = {k: None for k in runs}
            t = start
            step = timedelta(minutes=1)
            while t <= end:
                any_on = any(value_at(n, t) >= 0.5 for n in d["pumps"])
                flow = sum(value_at(n, t) for n in d["flows"])
                state = {"pump_on_no_flow": any_on and flow <= 0.5, "flow_without_pump": (not any_on) and flow > 5}
                for k, active in state.items():
                    if active and current[k] is None:
                        current[k] = t
                    elif not active and current[k] is not None:
                        runs[k].append((current[k], t))
                        current[k] = None
                t += step
            for k in runs:
                if current[k] is not None:
                    runs[k].append((current[k], end))
                long_runs = [r for r in runs[k] if r[1] - r[0] >= timedelta(minutes=min_minutes)]
                if not long_runs:
                    continue
                longest = max(long_runs, key=lambda r: r[1] - r[0])
                self._issue("CROSS_SENSOR_MISMATCH", f"CROSS|{k}|{d['id']}", long_runs[0][0], long_runs[-1][1], {
                    "pattern": k, "episodes": len(long_runs),
                    "total_hours": round(sum((b - a).total_seconds() for a, b in long_runs) / 3600, 1),
                    "longest_from": longest[0], "longest_to": longest[1],
                }, device_id=d["id"])

    def clear_stale_issues(self) -> int:
        """Open, unassigned issues the engine no longer detects are resolved automatically."""
        rows = self.conn.execute(
            "update wg.quality_issue set status = 'resolved', updated_at = now() "
            "where status = 'open' and assigned_to is null and last_evaluated_at < %s returning id",
            (self.run_started,),
        ).fetchall()
        for r in rows:
            self.conn.execute(
                "insert into wg.quality_issue_event(issue_id, actor, action, note) values (%s, %s, 'auto_resolved', "
                "'no longer detected')",
                (r["id"], ENGINE_VERSION),
            )
        return len(rows)

    def run(self) -> dict:
        if self.as_of is None:
            return {"as_of": None, "note": "no observations"}
        with self.conn.transaction():
            for check in (self.out_of_range, self.rate_spike, self.flatline, self.missing, self.counter_reset,
                          self.comm_loss, self.calibration, self.rejected_rows, self.duplicates, self.cross_sensor):
                check()
            from .analyser_monitor import flag_suspicious

            flag_suspicious(self, days=36500)
            cleared = self.clear_stale_issues()
            self.conn.execute(
                "update wg.tag_latest tl set quality = o.quality from wg.tag t, wg.observation o "
                "where t.id = tl.tag_id and o.tag_num = t.num and o.ts = tl.ts"
            )
            self.conn.execute(
                "insert into wg.audit_log(actor, action, entity, detail) values (%s, 'evaluate', 'quality', %s)",
                (ENGINE_VERSION, json.dumps({"as_of": self.as_of, "issues": self.counts, "cleared": cleared}, default=str)),
            )
        return {"as_of": self.as_of, "issues": self.counts, "auto_resolved": cleared}


def run_if_needed(conn, force: bool = False) -> dict:
    """Run the checks when data or a rule changed since the last run. Several servers share one database, so a lock
    makes sure only one of them runs the checks at a time."""
    if not conn.execute("select pg_try_advisory_xact_lock(7360, 6) ok").fetchone()["ok"]:
        return {"skipped": "already running"}
    if not force:
        new = conn.execute(
            """with last as (select max(at) t from wg.audit_log where entity = 'quality' and action = 'evaluate')
               select last.t is null
                   or exists (select 1 from wg.import_batch where finished_at > last.t)
                   or exists (select 1 from wg.rejected_row where resolved_at > last.t)
                   or exists (select 1 from wg.tag_latest where updated_at > last.t)
                   or exists (select 1 from wg.rule_history where domain = 'quality' and valid_from > last.t) as needed
               from last""").fetchone()["needed"]
        if not new:
            return {"skipped": "nothing new"}
    return QualityEngine(conn).run()
