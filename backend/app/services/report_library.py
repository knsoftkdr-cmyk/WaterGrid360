"""Master Reports Module: one reporting engine for the predefined report catalogue.

Source: "WaterGrid 360 Master Reports Module" (120 reports in 15 categories, 17 Dec 2026). The document asks for one
unified engine rather than 120 modules, so every report here is a small builder that turns shared data helpers
into the same result shape:

    {title, period, kpis[], chart, tables[], notes[], sources[], status, sample}

The same result is shown on screen, and written to PDF, Excel and CSV by `report_writers`.

Implemented now: categories 1-11, 96 reports (Executive MIS ... Distribution, Electricity & Energy, IoT Devices, Integration & Data Quality).
The other categories are listed in the library as planned.

Rules, so every figure can be defended:
- Real readings only. Out of range (1) and spike (8) readings are always left out. Sample/demo readings (64) are left
  out unless the user asks for them, and then every page says the report contains sample data.
- Nothing is invented. Where an input is not recorded yet (served population, scheduled supply, household
  connections, field chlorine tests) the cell says "Not recorded" and the report lists what is needed.
- Each table says how a figure was derived (method) and the notes list the data limits.
- Days are IST calendar days.
"""

from __future__ import annotations

import re
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from typing import Callable

from ..config import get_settings

IST = timezone(timedelta(hours=5, minutes=30))
OUT_OF_RANGE, SPIKE, SAMPLE = 1, 8, 64
MAX_HOLD_S = 15 * 60          # a flow reading is trusted for at most 15 min when integrating (change-only storage)
FLOW_ON = 1.0                 # m³/h above which water is flowing
INTERRUPTION_MIN = 30         # minutes of no flow that count as an interruption
SHORTAGE_BELOW = 0.8          # a day below 80 % of the reference is a shortage
MAX_DAYS = 92
MAX_DAYS_MONTHLY = 366
MAX_DAYS_HOURLY = 7

# Reference values. Standards are cited; scheme values come from the asset register.
WTP_DESIGN_M3_PER_DAY = 37_000.0   # "WTP 37 MLD Balappakona"
JJM_LPCD = 55                      # Jal Jeevan Mission service level norm
BIS_PH = (6.5, 8.5)                # IS 10500:2012 acceptable range
BIS_TURBIDITY_ACCEPTABLE = 1.0     # NTU, IS 10500 acceptable limit (5 NTU permissible)
BIS_CHLORINE_MIN = 0.2             # mg/L free residual chlorine, IS 10500
CHLORINE_PLAUSIBLE_MAX = 5.0       # mg/L; WHO guideline maximum. Higher readings are treated as instrument faults.

# Supply-point reference data. Not recorded yet: fill from RWS&S records (population served per point and the
# scheduled daily quantity). Reports use these as soon as they are set; until then they print "Not recorded".
SUPPLY_TARGETS: dict[str, dict] = {
    # "BL-VANGANUR": {"population": None, "scheduled_m3_per_day": None, "scheduled_hours": None},
}

SUPPLY_SITE_TYPES = ("branch_line", "trunk_main", "municipal_supply", "bulk_industrial", "housing", "office",
                     "sump", "pump_house", "glbr", "glsr")
SUPPLY_CLASS = {"bulk_industrial": "Industrial", "municipal_supply": "Municipal", "trunk_main": "Transmission",
                "housing": "Domestic", "office": "Domestic", "branch_line": "Domestic", "sump": "Domestic",
                "pump_house": "Domestic", "glbr": "Domestic", "glsr": "Domestic"}
NOT_RECORDED = "Not recorded"


class ReportError(ValueError):
    pass


# ================================================================================================ catalogue

@dataclass
class ReportDef:
    id: str
    no: int
    category: int
    name: str
    purpose: str
    period: str = "range"        # range | day | hourly | monthly
    site_filter: bool = False    # report can be narrowed to one supply point / site
    status: str = "ready"        # ready | partial | needs_data (inputs not yet recorded)
    needs: str | None = None     # what is missing when status is not ready
    clock: str = "data"          # data: default period ends at the last reading; now: ends today (work records, audit)
    build: Callable | None = field(default=None, repr=False)

    def meta(self) -> dict:
        return {"id": self.id, "no": self.no, "category": self.category, "name": self.name, "purpose": self.purpose,
                "period": self.period, "site_filter": self.site_filter, "status": self.status, "needs": self.needs,
                "clock": self.clock}


CATEGORIES = [
    (1, "Executive & Government MIS Reports", 6),
    (2, "Village Water Supply Reports", 12),
    (3, "Raw Water Intake Reports", 6),
    (4, "Water Treatment Plant Reports", 8),
    (5, "Water Quality & Safety Reports", 10),
    (6, "Pump Houses & Intermediate Pumping Station Reports", 10),
    (7, "Reservoirs & Storage Tank Reports", 8),
    (8, "Distribution, Pipeline & Leakage Reports", 10),
    (9, "Electricity & Energy Reports", 8),
    (10, "IoT Devices & Sensor Reports", 10),
    (11, "Integration & Data Quality Reports", 8),
    (12, "Operations, Maintenance & Citizen Service Reports", 8),
    (13, "GIS & Digital Twin Reports", 5),
    (14, "AI & Predictive Analytics Reports", 5),
    (15, "Finance, Procurement & Governance Reports", 6),
]

REPORTS: dict[str, ReportDef] = {}


def report(no: int, category: int, name: str, purpose: str, **kw):
    def wrap(fn):
        rid = f"R{no:03d}"
        REPORTS[rid] = ReportDef(rid, no, category, name, purpose, build=fn, **kw)
        return fn
    return wrap


def supply_point_list(conn) -> list[dict]:
    """Sites that can be chosen in the village / supply point filter: the metered supply points."""
    return conn.execute(
        """select s.code, s.name, s.site_type from wg.site s where s.merged_into is null and s.site_type = any(%s)
             and exists (select 1 from wg.tag t join wg.device d on d.id = t.device_id where d.site_id = s.id
                         and t.code in ('DAILY_VOLUME', 'HOURLY_VOLUME', 'FLOW_RATE', 'TOTALIZER'))
           order by s.name""", (list(SUPPLY_SITE_TYPES),)).fetchall()


def library() -> dict:
    by_cat = defaultdict(list)
    for r in sorted(REPORTS.values(), key=lambda r: r.no):
        by_cat[r.category].append(r.meta())
    return {
        "total": sum(c[2] for c in CATEGORIES),
        "implemented": len(REPORTS),
        "categories": [{"no": no, "name": name, "count": count, "reports": by_cat.get(no, []),
                        "status": "available" if by_cat.get(no) else "planned"} for no, name, count in CATEGORIES],
        "formats": ["pdf", "xlsx", "csv"],
    }


# ================================================================================================ data access

def _fmt_day(d: date) -> str:
    return d.strftime("%d %b %Y")


def _ist(ts: datetime | None) -> str:
    return ts.astimezone(IST).strftime("%d %b %Y %H:%M") if ts else ""


def _r(v, n=1):
    return None if v is None else round(float(v), n)


class Data:
    """Shared queries for one report run. Every reading query filters bad readings the same way and remembers
    whether sample data went into the result."""

    def __init__(self, conn, start: date, end: date, include_sample: bool, data_end: datetime):
        self.conn = conn
        self.start, self.end = start, end
        self.include_sample = include_sample
        self.bad = OUT_OF_RANGE | SPIKE | (0 if include_sample else SAMPLE)
        self.t0 = datetime.combine(start, time(0), IST)
        self.t1 = datetime.combine(end + timedelta(days=1), time(0), IST)
        self.days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
        self.data_end = data_end
        self.used_sample = False
        self._sites = None
        self._tags = None

    def _seen(self, q) -> None:
        if q and q & SAMPLE:
            self.used_sample = True

    # ---- registry
    def sites(self) -> list[dict]:
        if self._sites is None:
            self._sites = self.conn.execute(
                "select s.code, s.name, s.site_type from wg.site s where s.merged_into is null "
                "order by s.name").fetchall()
        return self._sites

    def site_names(self) -> dict[str, str]:
        return {s["code"]: s["name"] for s in self.sites()}

    def tags(self) -> list[dict]:
        if self._tags is None:
            self._tags = self.conn.execute(
                """select s.code site, s.name site_name, s.site_type, d.code device, d.name device_name,
                          t.code, t.num, t.unit, t.quantity, t.kind, t.range_min, t.range_max
                   from wg.tag t join wg.device d on d.id = t.device_id join wg.site s on s.id = d.site_id
                   where s.merged_into is null""").fetchall()
        return self._tags

    def tag(self, site: str, code: str) -> dict | None:
        from .pump_signals import DEAD_STATUS, signal_code
        found = next((t for t in self.tags() if t["site"] == site and t["code"] == code), None)
        if found and (want := signal_code(code)):  # pump houses: the status series is dead, D45-D48 carry the state
            digital = next((t for t in self.tags() if t["device"] == found["device"] and t["code"] == want), None)
            if digital:
                return {**found, "num": digital["num"]}
            if found["device"] in DEAD_STATUS:
                return None
        return found

    def supply_points(self, site: str | None = None) -> list[dict]:
        """Sites that meter water delivered onward (village, municipal, industrial and transmission meters)."""
        volume_sites = {t["site"] for t in self.tags() if t["code"] in ("DAILY_VOLUME", "HOURLY_VOLUME", "FLOW_RATE",
                                                                        "TOTALIZER")}
        out = [s for s in self.sites() if s["code"] in volume_sites and s["site_type"] in SUPPLY_SITE_TYPES]
        if site:
            out = [s for s in out if s["code"] == site]
            if not out:
                raise ReportError("That site is not a metered supply point")
        return out

    # ---- readings
    def daily(self, nums: list[int], fn: str = "sum") -> dict[int, dict[date, dict]]:
        """One value per tag per IST day: sum, max, min or avg of the good readings."""
        if not nums:
            return {}
        agg = {"sum": "sum(value)", "max": "max(value)", "min": "min(value)", "avg": "avg(value)"}[fn]
        rows = self.conn.execute(
            f"""select tag_num, (ts at time zone 'Asia/Kolkata')::date d, {agg} v, min(value) lo, max(value) hi,
                       avg(value) mean, count(*) n, bit_or(quality) q
                from wg.observation where tag_num = any(%s) and ts >= %s and ts < %s and quality & %s = 0
                group by 1, 2""", (nums, self.t0, self.t1, self.bad)).fetchall()
        out: dict[int, dict[date, dict]] = defaultdict(dict)
        for r in rows:
            self._seen(r["q"])
            out[r["tag_num"]][r["d"]] = r
        return out

    def flow(self, nums: list[int], bucket: str = "day") -> dict[int, dict]:
        """Volume and running time from a flow rate (m³/h): each reading is held until the next one, at most 15 min.
        bucket = 'day' (IST date) or 'hour' (IST hour start)."""
        if not nums:
            return {}
        key = ("(ts at time zone 'Asia/Kolkata')::date" if bucket == "day"
               else "date_bin(interval '1 hour', ts, %(t0)s)")
        rows = self.conn.execute(
            f"""with x as (
                  select tag_num, ts, value, quality,
                         extract(epoch from least(coalesce(lead(ts) over w, ts + interval '15 minutes'),
                                                  ts + interval '15 minutes', %(t1)s) - ts) held
                  from wg.observation
                  where tag_num = any(%(nums)s) and ts >= %(t0)s and ts < %(t1)s and quality & %(bad)s = 0
                  window w as (partition by tag_num order by ts))
                select tag_num, {key} k, sum(value * held) / 3600 vol, sum(held) covered,
                       sum(held) filter (where value > %(on)s) running, bit_or(quality) q
                from x group by 1, 2""",
            {"nums": nums, "t0": self.t0, "t1": self.t1, "bad": self.bad, "on": FLOW_ON}).fetchall()
        out: dict[int, dict] = defaultdict(dict)
        for r in rows:
            self._seen(r["q"])
            out[r["tag_num"]][r["k"]] = r
        return out

    def hourly(self, nums: list[int]) -> dict[int, dict[datetime, float]]:
        """Hourly totals stamped by Mirrant (HOURLY_VOLUME), keyed by the IST hour."""
        if not nums:
            return {}
        rows = self.conn.execute(
            """select tag_num, date_bin(interval '1 hour', ts, %s) h, sum(value) v, bit_or(quality) q
               from wg.observation where tag_num = any(%s) and ts >= %s and ts < %s and quality & %s = 0
               group by 1, 2""", (self.t0, nums, self.t0, self.t1, self.bad)).fetchall()
        out: dict[int, dict] = defaultdict(dict)
        for r in rows:
            self._seen(r["q"])
            out[r["tag_num"]][r["h"]] = r["v"]
        return out

    def points(self, nums: list[int], limit: int = 400_000) -> dict[int, list[tuple[datetime, float]]]:
        if not nums:
            return {}
        rows = self.conn.execute(
            """select tag_num, ts, value, quality from wg.observation
               where tag_num = any(%s) and ts >= %s and ts < %s and quality & %s = 0 order by tag_num, ts limit %s""",
            (nums, self.t0, self.t1, self.bad, limit + 1)).fetchall()
        if len(rows) > limit:
            raise ReportError("Too many readings for this period: choose a shorter period")
        out: dict[int, list] = defaultdict(list)
        for r in rows:
            self._seen(r["quality"])
            out[r["tag_num"]].append((r["ts"], r["value"]))
        return out

    def last_readings(self) -> dict[str, datetime]:
        """Newest good reading per site (from the latest-value table)."""
        rows = self.conn.execute(
            """select s.code site, max(tl.ts) ts from wg.tag_latest tl join wg.tag t on t.id = tl.tag_id
               join wg.device d on d.id = t.device_id join wg.site s on s.id = d.site_id
               where tl.quality & %s = 0 group by 1""", (self.bad,)).fetchall()
        return {r["site"]: r["ts"] for r in rows}

    def device_counts(self) -> dict[str, dict]:
        rows = self.conn.execute(
            """select s.code site, count(distinct d.id) devices,
                      count(distinct d.id) filter (where tl.ts >= %s) reporting
               from wg.device d join wg.site s on s.id = d.site_id
               left join wg.tag t on t.device_id = d.id
               left join wg.tag_latest tl on tl.tag_id = t.id and tl.quality & %s = 0
               group by 1""", (self.data_end - timedelta(hours=24), self.bad)).fetchall()
        return {r["site"]: r for r in rows}

    def open_issues(self) -> dict[str, dict]:
        """Open alerts, incidents and quality issues per site at the end of the period."""
        out: dict[str, dict] = defaultdict(lambda: {"alerts": 0, "critical": 0, "incidents": 0, "quality": 0})
        for r in self.conn.execute(
                """select s.code site, count(*) n, count(*) filter (where a.severity = 'critical') c
                   from wg.alert a join wg.site s on s.id = a.site_id
                   where a.status <> 'cleared' and a.raised_at < %s group by 1""", (self.t1,)).fetchall():
            out[r["site"]]["alerts"] += r["n"]
            out[r["site"]]["critical"] += r["c"]
        for r in self.conn.execute(
                """select s.code site, count(*) n from wg.incident i join wg.site s on s.id = i.site_id
                   where i.status <> 'closed' and i.created_at < %s group by 1""", (self.t1,)).fetchall():
            out[r["site"]]["incidents"] += r["n"]
        for r in self.conn.execute(
                """select s.code site, count(*) n from wg.quality_issue q join wg.tag t on t.id = q.tag_id
                   join wg.device d on d.id = t.device_id join wg.site s on s.id = d.site_id
                   where q.status <> 'resolved' and q.started_at < %s group by 1""", (self.t1,)).fetchall():
            out[r["site"]]["quality"] += r["n"]
        return out


# ================================================================================================ shared calculations

def supply_daily(d: Data, points: list[dict]) -> dict[str, dict[date, dict]]:
    """Water delivered per supply point per IST day, from the best meter available:
    1. Mirrant daily total (DAILY_VOLUME)  2. sum of Mirrant hourly totals  3. flow rate integrated over time."""
    codes = {p["code"] for p in points}
    tags = [t for t in d.tags() if t["site"] in codes]
    by = lambda code: {t["site"]: t["num"] for t in tags if t["code"] == code}  # noqa: E731
    daily_t, hourly_t, rate_t = by("DAILY_VOLUME"), by("HOURLY_VOLUME"), by("FLOW_RATE")
    daily = d.daily(list(daily_t.values()), "sum")
    hourly = d.daily(list(hourly_t.values()), "sum")
    rate = d.flow(list(rate_t.values()), "day")
    out: dict[str, dict[date, dict]] = {}
    for p in points:
        site, row = p["code"], {}
        for day in d.days:
            v = None
            if site in daily_t and day in daily.get(daily_t[site], {}):
                v = {"m3": daily[daily_t[site]][day]["v"], "method": "Mirrant daily total", "coverage": 1.0}
            elif site in hourly_t and day in hourly.get(hourly_t[site], {}):
                h = hourly[hourly_t[site]][day]
                v = {"m3": h["v"], "method": "sum of Mirrant hourly totals", "coverage": min(1.0, h["n"] / 24)}
            elif site in rate_t and day in rate.get(rate_t[site], {}):
                f = rate[rate_t[site]][day]
                v = {"m3": f["vol"], "method": "flow rate integrated over time", "coverage": min(1.0, f["covered"] / 86400)}
            if v:
                row[day] = v
        out[site] = row
    return out


def counter_daily(d: Data, site: str, codes: list[str]) -> dict[str, dict[date, float]]:
    """Daily amounts of a meter or pump (TODAY_VOLUME, TODAY_RUN_HOURS, DAILY_KWH).
    - Hourly amounts (kind hourly_total): the day's value is their sum, from the register with the most hours.
    - Counters that restart at midnight: the highest reading of that IST day."""
    from .analytics import registers
    tags = {c: d.tag(site, c) for c in codes}
    hourly = {c: [t for r in registers(c) if (t := d.tag(site, r)) and t["kind"] == "hourly_total"] for c in codes}
    peak = d.daily([t["num"] for t in tags.values() if t and t["kind"] != "hourly_total"], "max")
    sums = d.daily(sorted({t["num"] for ts in hourly.values() for t in ts}), "sum")
    out: dict[str, dict[date, float]] = {}
    for c in codes:
        days = {day for t in hourly[c] for day in sums.get(t["num"], {})}
        got = {day: max((sums[t["num"]][day] for t in hourly[c] if day in sums.get(t["num"], {})),
                        key=lambda r: (r["v"] > 0, r["n"]))["v"] for day in days}
        if tags[c] and tags[c]["kind"] != "hourly_total":
            got = {**got, **{day: r["v"] for day, r in peak.get(tags[c]["num"], {}).items()}}
        if tags[c] or got:
            out[c] = got
    return out


def wtp_production(d: Data) -> dict[date, float]:
    return counter_daily(d, "WTP-BALAPPAKONA", ["FM1_TODAY_VOLUME"]).get("FM1_TODAY_VOLUME", {})


def intake_volume(d: Data) -> dict[date, dict]:
    got = counter_daily(d, "INTAKE", ["FM1_TODAY_VOLUME", "FM2_TODAY_VOLUME"])
    out = {}
    for day in d.days:
        parts = {k: got.get(k, {}).get(day) for k in ("FM1_TODAY_VOLUME", "FM2_TODAY_VOLUME")}
        if any(v is not None for v in parts.values()):
            out[day] = {"fm1": parts["FM1_TODAY_VOLUME"], "fm2": parts["FM2_TODAY_VOLUME"],
                        "total": sum(v for v in parts.values() if v is not None)}
    return out


def wtp_receipt(d: Data) -> dict[date, dict]:
    """Raw water received at the WTP inlet meters (Raw Water Inlet Flowmeter 1 and 2)."""
    pts = [{"code": "WTP-BALAPPAKONA"}]
    tags = [t for t in d.tags() if t["site"] == "WTP-BALAPPAKONA" and t["device"] in ("DEV-MA262FM_AM2", "DEV-MA262FM_AM3")]
    daily = d.daily([t["num"] for t in tags if t["code"] == "DAILY_VOLUME"], "sum")
    rate = d.flow([t["num"] for t in tags if t["code"] == "FLOW_RATE"], "day")
    out = {}
    for day in d.days:
        vals = [daily[n][day]["v"] for n in daily if day in daily[n]]
        if vals:
            out[day] = {"m3": sum(vals), "method": "Mirrant daily total", "meters": len(vals)}
            continue
        vals = [rate[n][day]["vol"] for n in rate if day in rate[n]]
        if vals:
            out[day] = {"m3": sum(vals), "method": "flow rate integrated over time", "meters": len(vals)}
    del pts
    return out


def quality_daily(d: Data, device: str, code: str) -> dict[date, dict]:
    t = next((t for t in d.tags() if t["device"] == device and t["code"] == code), None)
    if not t:
        return {}
    num = t["num"]
    extra = ""
    if code == "PH":
        extra = f", count(*) filter (where value < {BIS_PH[0]} or value > {BIS_PH[1]}) outside"
    elif code == "TURBIDITY":
        extra = f", count(*) filter (where value > {BIS_TURBIDITY_ACCEPTABLE}) outside"
    elif code == "CHLORINE":
        extra = (f", count(*) filter (where value > {CHLORINE_PLAUSIBLE_MAX}) implausible"
                 f", count(*) filter (where value <= {CHLORINE_PLAUSIBLE_MAX} and value < {BIS_CHLORINE_MIN}) outside"
                 f", min(value) filter (where value <= {CHLORINE_PLAUSIBLE_MAX}) plo"
                 f", max(value) filter (where value <= {CHLORINE_PLAUSIBLE_MAX}) phi"
                 f", avg(value) filter (where value <= {CHLORINE_PLAUSIBLE_MAX}) pavg")
    # implausible chlorine readings may carry the out-of-range bit: count them too, separately
    bad = d.bad & ~OUT_OF_RANGE if code == "CHLORINE" else d.bad
    rows = d.conn.execute(
        f"""select (ts at time zone 'Asia/Kolkata')::date d, min(value) lo, max(value) hi, avg(value) mean,
                   count(*) n, bit_or(quality) q {extra}
            from wg.observation where tag_num = %s and ts >= %s and ts < %s and quality & %s = 0
            group by 1""", (num, d.t0, d.t1, bad)).fetchall()
    for r in rows:
        d._seen(r["q"])
    return {r["d"]: r for r in rows}


# ================================================================================================ result helpers

def col(key: str, label: str, unit: str | None = None, num: bool = False) -> dict:
    return {"key": key, "label": label, "unit": unit, "num": num}


def kpi(label: str, value, unit: str | None = None, hint: str | None = None, tone: str = "neutral") -> dict:
    return {"label": label, "value": value, "unit": unit, "hint": hint, "tone": tone}


def table(title: str, columns: list[dict], rows: list[dict], note: str | None = None) -> dict:
    return {"title": title, "columns": columns, "rows": rows, "note": note}


def chart(kind: str, x: str, series: list[tuple[str, str]], rows: list[dict], unit: str | None = None,
          title: str | None = None) -> dict:
    return {"type": kind, "x": x, "series": [{"key": k, "label": lbl} for k, lbl in series], "rows": rows,
            "unit": unit, "title": title}


def pct(a, b):
    return None if a is None or not b else round(100 * a / b, 1)


def total(vals):
    vals = [v for v in vals if v is not None]
    return round(sum(vals), 1) if vals else None


def day_key(day: date) -> str:
    return day.isoformat()


EXC_COLS = [col("priority", "Priority"), col("issue", "Exception"), col("where", "Where"), col("evidence", "Evidence"),
            col("required", "Required action"), col("owner", "Responsible"), col("ticket", "O&M ticket"),
            col("status", "Status")]
SILENT_COLS = [col("device", "Device"), col("name", "Name"), col("site", "Site"), col("last", "Last valid reading (IST)"),
               col("silent", "Silent for", "days", True), col("reason", "Likely reason"), col("owner", "Assigned engineer"),
               col("ticket", "O&M ticket"), col("status", "Status")]


# ================================================================================================ common framework
# Shared by every report (review of 18 Dec 2026): data status classes, an exceptions table with required actions, a
# data reliability / freshness section and a review-and-approval block.

REPORT_VERSION = "1.1"
METER_TOLERANCE_PCT = 5.0          # provisional tolerance for meter balances; to be approved by engineering
CHLORINE_UNVERIFIED_SHARE = 5.0    # % of chlorine readings rejected as implausible above which compliance is unverified
STALE_AFTER_H = 24                 # a reading older than this at the data cut-off is stale
PARTIAL_STATE_BANNER = ("Partial State Coverage - Onboarded Scheme Data Only: 1 district and 1 scheme (JC Nagi Reddy RWS, "
                        "Tadipatri) are connected. State and district totals cover onboarded data only.")

SUPPLY_BOUNDARY = {
    "Transmission": "Bulk transmission main: feeds points downstream that may also be metered",
    "Industrial": "Bulk industrial consumer meter",
    "Municipal": "Bulk supply to the municipality (its distribution is not metered)",
    "Domestic": "Village / habitation supply point",
    "Other": "Other metered point",
}

STATUS_LEGEND = (
    ("Valid readings", "passed the automatic quality rules; not yet independently verified"),
    ("Measured zero", "the meter reported a valid zero"),
    ("Partial data", "some days or intervals have no valid reading"),
    ("No data", "no valid reading: shown as '–', never as zero"),
    ("Stale data", f"last valid reading older than {STALE_AFTER_H} h at the data cut-off"),
    ("Suspected fault", "instrument or integration anomaly, verification pending"),
    ("Demonstration", "sample readings, excluded from official figures"),
)


def data_status(days_valid: int, days_expected: int, zero_days: int = 0, last_ts: datetime | None = None,
                data_end: datetime | None = None, demo: bool = False, fault: bool = False) -> str:
    """One of the STATUS_LEGEND classes for a meter or supply point over the period."""
    if demo:
        return "Demonstration"
    if fault:
        return "Suspected fault"
    if not days_valid:
        return "No data"
    if last_ts is not None and data_end is not None and data_end - last_ts > timedelta(hours=STALE_AFTER_H):
        return "Stale data"
    if zero_days and zero_days >= days_valid:
        return "Measured zero"
    if days_valid < days_expected:
        return "Partial data"
    return "Valid readings"


def expected_days(d: "Data") -> list[date]:
    """Days of the period up to the data cut-off (later days cannot have readings yet)."""
    last = d.data_end.astimezone(IST).date()
    return [x for x in d.days if x <= last]


PRIORITY_ORDER = {"Critical": 0, "High": 1, "Medium": 2, "Low": 3}


def exception(priority: str, issue: str, where: str, evidence: str, action: str, owner: str,
              ticket: str | None = None) -> dict:
    return {"priority": priority, "issue": issue, "where": where, "evidence": evidence, "required": action,
            "owner": owner, "ticket": ticket or "", "status": "Ticket open" if ticket else "No ticket yet"}


def exceptions_table(rows: list[dict], title: str = "Exceptions and required actions") -> dict:
    rows = sorted(rows, key=lambda r: PRIORITY_ORDER.get(r["priority"], 9))
    return table(title, EXC_COLS, rows, None if rows else "No exception detected in this period.")


def open_tickets(d: "Data") -> dict[str, str]:
    """Open incidents per site code, e.g. {'GLBR-X': 'INC-0004 (unassigned)'}."""
    out: dict[str, list[str]] = defaultdict(list)
    for r in d.conn.execute(
            """select s.code site, i.ref, i.assigned_to from wg.incident i join wg.site s on s.id = i.site_id
               where i.status <> 'closed' order by i.created_at""").fetchall():
        out[r["site"]].append(f"{r['ref']} ({r['assigned_to'] or 'unassigned'})")
    return {k: ", ".join(v) for k, v in out.items()}


def silent_devices(d: "Data") -> list[dict]:
    """Devices without a valid reading in the last 24 h before the data cut-off, with the likely reason and owner."""
    rows = d.conn.execute(
        """select dv.code, dv.name, s.name site, s.code site_code,
                  max(tl.ts) filter (where tl.quality & %(bad)s = 0) last_ok,
                  bool_or(tl.quality & 64 <> 0) demo_latest,
                  (select string_agg(distinct r.name, '; ') from wg.quality_issue q join wg.quality_rule r on r.code = q.rule_code
                   where q.status <> 'resolved' and (q.device_id = dv.id or q.tag_id in (select id from wg.tag where device_id = dv.id))) reasons,
                  (select string_agg(distinct q.assigned_to, ', ') from wg.quality_issue q
                   where q.status <> 'resolved' and q.assigned_to is not null
                     and (q.device_id = dv.id or q.tag_id in (select id from wg.tag where device_id = dv.id))) owner
           from wg.device dv join wg.site s on s.id = dv.site_id
           left join wg.tag t on t.device_id = dv.id left join wg.tag_latest tl on tl.tag_id = t.id
           where dv.merged_into is null group by dv.id, dv.code, dv.name, s.name, s.code order by s.name, dv.code""",
        {"bad": d.bad}).fetchall()
    tickets = open_tickets(d)
    out = []
    for r in rows:
        last = r["last_ok"]
        if last is not None and d.data_end - last <= timedelta(hours=24):
            continue
        silent_h = (d.data_end - last).total_seconds() / 3600 if last else None
        reason = ("Only demonstration readings received: no real data from this device" if r["demo_latest"] and not last
                  else r["reasons"] or ("No reading ever received" if not last else "No reading: power, SIM or modem"))
        out.append({"device": r["code"], "name": r["name"], "site": r["site"], "last": _ist(last) or "Never",
                    "silent": _r(silent_h / 24, 1) if silent_h is not None else None, "reason": reason,
                    "owner": r["owner"] or "Not assigned", "ticket": tickets.get(r["site_code"], ""),
                    "status": "Demonstration" if r["demo_latest"] and not last else "Stale data" if last else "No data"})
    return out




def _reliability(d: "Data", rd: "ReportDef", extra: list[dict]) -> dict:
    """Data reliability and freshness section, appended to every report."""
    now = datetime.now(timezone.utc)
    rows = []
    age_d = (now - d.data_end).total_seconds() / 86400
    rows.append({"item": "Data available up to", "value": f"{_ist(d.data_end)} IST" +
                 (f" ({age_d:.0f} day(s) before this report was generated)" if age_d >= 1 else ""),
                 "status": "Current" if age_d < 1 else "Stale data"})
    if d.data_end >= d.t1:
        cover, st = "Readings cover the whole period", "Complete"
    elif d.data_end <= d.t0:
        cover, st = "The period is after the last reading: no telemetry for it", "No data"
    else:
        missing = sum(1 for x in d.days if x > d.data_end.astimezone(IST).date())
        cover = (f"Readings end {_ist(d.data_end)} IST: that day is incomplete" +
                 (f" and {missing} later day(s) have no data" if missing else ""))
        st = "Partial data"
    rows.append({"item": "Period coverage", "value": cover, "status": st if rd.clock == "data" else "Not applicable"})
    over = now >= d.t1
    rows.append({"item": "Report type", "value": "Historical: the period ended before this report was generated" if over
                 else "Current period: figures will change as new data arrives",
                 "status": "Historical" if over else "Provisional"})
    rows.append({"item": "Data classification",
                 "value": "Includes demonstration (sample) readings: NOT for official use" if d.used_sample
                 else "Real field readings only; demonstration readings excluded",
                 "status": "Demonstration" if d.used_sample else "Valid readings"})
    if rd.clock == "data":
        c = d.conn.execute(
            """select count(*) n, count(*) filter (where quality & 9 <> 0) rejected,
                      count(*) filter (where quality & 64 <> 0) demo, count(*) filter (where quality & %s = 0) used
               from wg.observation where ts >= %s and ts < %s""", (d.bad, d.t0, d.t1)).fetchone()
        rows += [
            {"item": "Readings received (all scheme devices)", "value": f"{c['n']:,}", "status": ""},
            {"item": "Valid readings used", "value": f"{c['used']:,} ({pct(c['used'], c['n']) or 0} %)",
             "status": "Valid readings" if c["used"] else "No data"},
            {"item": "Rejected readings (out of range or spike)", "value": f"{c['rejected']:,}",
             "status": "Suspected fault" if c["rejected"] else ""},
            {"item": "Demonstration readings", "value": f"{c['demo']:,} ({'included' if d.include_sample else 'excluded'})",
             "status": "Demonstration" if d.include_sample and c["demo"] else ""},
            {"item": "Duplicate readings", "value": "0: one reading per signal and time is stored", "status": ""},
        ]
        q = d.conn.execute("select avg(completeness) c, max(as_of) a from wg.tag_quality_summary").fetchone()
        if q and q["c"] is not None:
            rows.append({"item": "Average signal completeness", "value": f"{float(q['c']):.1f} % (as of {_ist(q['a'])} IST)",
                         "status": "Partial data" if q["c"] < 95 else "Complete"})
    dev = d.device_counts()
    n_dev, n_rep = sum(r["devices"] for r in dev.values()), sum(r["reporting"] for r in dev.values())
    rows.append({"item": "Devices reporting (last 24 h of data)", "value": f"{n_rep} of {n_dev} ({pct(n_rep, n_dev) or 0} %)",
                 "status": "Complete" if n_rep == n_dev else "Partial data"})
    sync = d.conn.execute("select max(finished_at) t from wg.import_batch where status = 'done'").fetchone()
    rows.append({"item": "Source system", "value": "Mirrant Cloud (IOsense) exports imported into WaterGrid 360" +
                 (f"; last import {_ist(sync['t'])} IST" if sync and sync["t"] else ""), "status": ""})
    today = datetime.now(IST).date()
    cal = d.conn.execute(
        """select count(*) n, count(*) filter (where valid_to < %s) expired, count(*) filter (where state = 'pending') pending
           from wg.calibration""", (today,)).fetchone()
    rows.append({"item": "Calibration and verification",
                 "value": f"{cal['n']} certificate(s) for {n_dev} devices; {cal['expired']} expired; "
                          f"{cal['pending']} pending verification",
                 "status": "Unverified" if cal["pending"] or cal["n"] < n_dev else "Valid readings"})
    rows += extra
    return table("Data reliability and freshness", [col("item", "Item"), col("value", "Value"), col("status", "Status")],
                 rows)


def _approval(user_name: str, generated_at: str) -> dict:
    return table("Review and approval", [col("role", "Role"), col("name", "Name"), col("designation", "Designation"),
                                         col("date", "Date"), col("sign", "Signature"), col("status", "Status")], [
        {"role": "Prepared by", "name": f"{user_name} (system generated)", "designation": "", "date": generated_at,
         "sign": "", "status": "Generated"},
        {"role": "Verified by", "name": "", "designation": "Assistant / Deputy Executive Engineer, RWS&S", "date": "",
         "sign": "", "status": "Pending"},
        {"role": "Approved by", "name": "", "designation": "Executive Engineer, RWS&S", "date": "", "sign": "",
         "status": "Pending"},
    ])


# ================================================================================================ 1. Executive & MIS

def _scheme(d: Data) -> dict:
    return d.conn.execute("select code, name, state, district, mandal from wg.scheme order by code limit 1").fetchone()


def _headline(d: Data) -> dict:
    pts = d.supply_points()
    sup = supply_daily(d, pts)
    delivered = {day: total(sup[p["code"]][day]["m3"] for p in pts if day in sup[p["code"]]) for day in d.days}
    prod = wtp_production(d)
    dev = d.device_counts()
    issues = d.open_issues()
    by_class: dict[str, dict] = defaultdict(lambda: {"points": 0, "with_data": 0, "m3": 0.0})
    for p in pts:
        c = SUPPLY_CLASS.get(p["site_type"], "Other")
        by_class[c]["points"] += 1
        v = total(x["m3"] for x in sup[p["code"]].values())
        if sup[p["code"]]:
            by_class[c]["with_data"] += 1
        by_class[c]["m3"] += v or 0
    critical_dq = d.conn.execute(
        """select count(*) n from wg.quality_issue where severity = 'critical' and status <> 'resolved'
             and started_at < %s""", (d.t1,)).fetchone()["n"]
    return {
        "points": pts, "supply": sup, "delivered": delivered, "produced": prod, "by_class": dict(by_class),
        "with_data": sum(1 for p in pts if sup[p["code"]]),
        "devices": sum(r["devices"] for r in dev.values()), "reporting": sum(r["reporting"] for r in dev.values()),
        "critical": sum(v["critical"] for v in issues.values()), "critical_dq": critical_dq,
        "alerts": sum(v["alerts"] for v in issues.values()),
        "incidents": sum(v["incidents"] for v in issues.values()),
        "chlorine": quality_daily(d, "DEV-MA262FM_D1", "CHLORINE"),
    }


def _chlorine_compliance(cl: dict[date, dict]) -> tuple[float | None, int]:
    good = sum((r["n"] - (r.get("implausible") or 0) - (r.get("outside") or 0)) for r in cl.values())
    plausible = sum(r["n"] - (r.get("implausible") or 0) for r in cl.values())
    implausible = sum(r.get("implausible") or 0 for r in cl.values())
    return (pct(good, plausible), implausible)


def chlorine_verdict(cl: dict[date, dict]) -> tuple[str | float | None, str, str]:
    """(value, hint, tone). Compliance is 'Unverified' when many readings are implausible: missing compliance must
    never read as safe water."""
    n = sum(r["n"] for r in cl.values())
    comp, implausible = _chlorine_compliance(cl)
    if not n:
        return "No data", "no residual chlorine readings", "warn"
    if pct(implausible, n) > CHLORINE_UNVERIFIED_SHARE:
        return "Unverified", f"{implausible:,} implausible reading(s) excluded; field test needed", "bad"
    return comp, f"{implausible} implausible reading(s) excluded" if implausible else "readings ≥ 0.2 mg/L", \
        "good" if comp is not None and comp >= 95 else "warn"


def _performance_row(d: Data, h: dict, label: str) -> dict:
    days_with = [v for v in h["delivered"].values() if v is not None]
    comp, _, _ = chlorine_verdict(h["chlorine"])
    return {"area": label, "schemes": 1, "points": f"{h['with_data']} of {len(h['points'])}",
            "produced": total(h["produced"].values()) if h["produced"] else "No real readings",
            "delivered": total(days_with), "avg": _r(sum(days_with) / len(days_with)) if days_with else None,
            "reporting": f"{h['reporting']} / {h['devices']}", "critical": h["critical"], "critical_dq": h["critical_dq"],
            "incidents": h["incidents"], "chlorine": comp}


PERF_COLS = [col("area", "Area"), col("schemes", "Schemes", num=True), col("points", "Supply points with data"),
             col("produced", "Treated water produced", "m³", True),
             col("delivered", "Recorded supply-point volume", "m³", True),
             col("avg", "Avg recorded / day", "m³", True), col("reporting", "Devices reporting (24 h)"),
             col("critical", "Open critical alerts", num=True), col("critical_dq", "Open critical data issues", num=True),
             col("incidents", "Open incidents", num=True), col("chlorine", "Chlorine compliance", "%", True)]


def _delivered_chart(d: Data, h: dict) -> dict:
    """Recorded volume per day split by supply-point type, so transmission and consumer meters are not added up."""
    classes = [c for c in ("Domestic", "Transmission", "Industrial", "Municipal", "Other") if c in h["by_class"]]
    rows = []
    for day in d.days:
        r = {"day": _fmt_day(day)}
        for c in classes:
            r[c] = total(h["supply"][p["code"]][day]["m3"] for p in h["points"]
                         if SUPPLY_CLASS.get(p["site_type"], "Other") == c and day in h["supply"][p["code"]])
        rows.append(r)
    return chart("stacked", "day", [(c, c) for c in classes], rows, "m³", "Recorded supply-point volume by type")


def _perf_kpis(h: dict, d: Data) -> list[dict]:
    days_with = [v for v in h["delivered"].values() if v is not None]
    cl_val, cl_hint, cl_tone = chlorine_verdict(h["chlorine"])
    return [kpi("Recorded supply-point volume", total(days_with), "m³", "boundary reconciliation pending; see by type"),
            kpi("Supply achievement", "N/A", None, "demand target not approved", "warn"),
            kpi("Devices reporting", pct(h["reporting"], h["devices"]), "%", f"{h['reporting']} of {h['devices']}",
                "good" if h["reporting"] == h["devices"] else "warn"),
            kpi("Chlorine compliance", cl_val, "%" if isinstance(cl_val, float) else None, cl_hint, cl_tone),
            kpi("Actual WTP production", total(h["produced"].values()) if h["produced"] else "N/A",
                "m³" if h["produced"] else None,
                "real outlet readings" if h["produced"] else "no real outlet readings",
                "neutral" if h["produced"] else "warn"),
            kpi("Monitoring coverage", "1 district", None,
                f"1 connected scheme · {h['with_data']} of {len(h['points'])} supply points with data")]


def _functionality(d: Data) -> tuple[list[dict], dict]:
    last = d.last_readings()
    issues = d.open_issues()
    dev = d.device_counts()
    pts = {pt["code"] for pt in d.supply_points()}
    sup = supply_daily(d, [s for s in d.sites() if s["code"] in pts])
    rows, counts = [], defaultdict(int)
    for s in d.sites():
        if s["code"] not in dev:
            continue
        ts = last.get(s["code"])
        age_h = (d.data_end - ts).total_seconds() / 3600 if ts else None
        iss = issues.get(s["code"], {"alerts": 0, "critical": 0, "incidents": 0, "quality": 0})
        delivered = total(v["m3"] for v in sup.get(s["code"], {}).values()) if s["code"] in pts else None
        reasons = []
        if ts is None or age_h > 24:
            status = "Non-functional"
            reasons.append("no reading received" if ts is None else f"no reading for {age_h / 24:.0f} day(s)")
        else:
            if iss["critical"]:
                reasons.append(f"{iss['critical']} critical alert(s)")
            if iss["quality"]:
                reasons.append(f"{iss['quality']} open data-quality issue(s)")
            if s["code"] in pts and not delivered:
                reasons.append("no water recorded in the period")
            if age_h > 2:
                reasons.append(f"last reading {age_h:.0f} h before data end")
            status = "Partially functional" if reasons else "Functional"
        counts[status] += 1
        rows.append({"site": s["name"], "type": s["site_type"].replace("_", " ").title(),
                     "devices": f"{dev[s['code']]['reporting']} / {dev[s['code']]['devices']}",
                     "last": _ist(ts) or "Never", "delivered": delivered, "status": status,
                     "reason": "; ".join(reasons) or "reporting normally"})
    return rows, counts


def _score(name: str, actual, unit: str | None, target=None, basis: str = "", higher: bool = True,
           prev=None, status: str | None = None) -> dict:
    num = isinstance(actual, (int, float)) and not isinstance(actual, bool)
    tnum = isinstance(target, (int, float))
    variance = (actual - target if isinstance(actual, int) and isinstance(target, int) else _r(actual - target, 1)) \
        if num and tnum else None
    ach = (pct(actual, target) if higher else pct(target, actual)) if num and tnum and actual else None
    if status is None:
        if actual is None or actual == NOT_RECORDED:
            status = "Not recorded"
        elif not num:
            status = str(actual) if str(actual) in ("Unverified", "No data", "N/A") else "Information"
        elif not tnum:
            status = "Target not set"
        else:
            status = "Met" if (actual >= target if higher else actual <= target) else "Not met"
    trend = ""
    if num and isinstance(prev, (int, float)) and prev:
        ch = (actual - prev) / prev * 100
        trend = "Stable" if abs(ch) < 5 else ("Up" if ch > 0 else "Down")
        trend += f" ({ch:+.0f} %)"
    return {"kpi": name, "actual": NOT_RECORDED if actual is None else actual, "unit": unit or "",
            "target": target if target is not None else NOT_RECORDED, "variance": variance, "ach": ach,
            "prev": prev, "trend": trend, "status": status, "basis": basis}


SCORE_COLS = [col("kpi", "Indicator"), col("actual", "Actual", num=True), col("unit", "Unit"), col("target", "Target"),
              col("variance", "Variance", num=True), col("ach", "Achievement", "%", True),
              col("prev", "Previous period", num=True), col("trend", "Trend"), col("status", "Status"),
              col("basis", "Basis / source")]


def _prev_supply(d: Data) -> tuple[float | None, int]:
    """Recorded supply-point volume in the period of equal length just before this one."""
    n = len(d.days)
    pd_ = Data(d.conn, d.start - timedelta(days=n), d.start - timedelta(days=1), d.include_sample, d.data_end)
    pts = pd_.supply_points()
    sup = supply_daily(pd_, pts)
    vals = [x["m3"] for p in pts for x in sup[p["code"]].values()]
    return total(vals), sum(1 for p in pts if sup[p["code"]])


def _state_exceptions(d: Data, h: dict, silent: list[dict]) -> list[dict]:
    out = []
    tickets = open_tickets(d)
    if silent:
        demo = sum(1 for x in silent if x["status"] == "Demonstration")
        out.append(exception("High", "Devices not communicating", f"{len(silent)} device(s) at "
                             f"{len({x['site'] for x in silent})} site(s)",
                             f"{len(silent)} of {h['devices']} devices without a valid reading in the last 24 h of data"
                             + (f"; {demo} send only demonstration data" if demo else ""),
                             "Raise a communication incident per site; check power, SIM / modem and Mirrant mapping "
                             "(see 'Devices not reporting')", "Instrumentation / O&M engineer"))
    cl_val, cl_hint, _ = chlorine_verdict(h["chlorine"])
    if cl_val in ("Unverified", "No data"):
        out.append(exception("Critical", "Residual chlorine compliance unverified", "WTP clear-water analyser",
                             cl_hint, "Water-quality team to field-test residual chlorine at the WTP outlet and tail ends; "
                             "recalibrate or replace the analyser. Missing compliance must not be read as safe water.",
                             "Water-quality team / Chemist", tickets.get("WTP-BALAPPAKONA")))
    if not intake_volume(d):
        out.append(exception("Critical", "Intake monitoring coverage failure", "Raw water intake",
                             "No valid intake flow reading in the period",
                             "Verify intake meters, channels, mapping, integration and communication. Do not assume "
                             "zero intake or a confirmed fault from missing data.", "O&M engineer / Mirrant integration",
                             tickets.get("INTAKE")))
    if not h["produced"]:
        out.append(exception("High", "No real treated-water production readings", "WTP outlet flow meter",
                             "WTP production comes only from demonstration readings or is missing",
                             "Restore real readings from the WTP outlet meter before production KPIs are reported",
                             "WTP in-charge / Instrumentation", tickets.get("WTP-BALAPPAKONA")))
    no_data = [p for p in h["points"] if not h["supply"][p["code"]]]
    if no_data:
        out.append(exception("High", "Supply points without readings", ", ".join(p["name"] for p in no_data),
                             f"No valid reading for any day of the period ({len(no_data)} point(s)): shown as no data, "
                             "not zero supply", "Check meter, power and communication at each point", "O&M engineer",
                             ", ".join(t for t in (tickets.get(p["code"]) for p in no_data) if t) or None))
    vals = {day: v for day, v in h["delivered"].items() if v is not None and day in expected_days(d)}
    if len(vals) >= 3:
        med = statistics.median(vals.values())
        low = [(day, v) for day, v in vals.items() if med and v < 0.5 * med]
        if low:
            out.append(exception("Medium", "Large drop in recorded supply volume",
                                 ", ".join(_fmt_day(x) for x, _ in low),
                                 "; ".join(f"{v:,.0f} m³ vs median {med:,.0f} m³" for _, v in low),
                                 "Investigate supply operations, pump performance, meter coverage and data availability. "
                                 "A drop in recorded volume is not, by itself, proof of household shortage.",
                                 "Assistant Engineer (O&M)"))
    if not SUPPLY_TARGETS:
        out.append(exception("Medium", "Service targets not approved", "All supply points",
                             "Population, households, LPCD target and scheduled quantity are not recorded",
                             "Approve and record targets per supply point so achievement and LPCD can be reported",
                             "Executive Engineer, RWS&S"))
    if datetime.now(timezone.utc) - d.data_end > timedelta(hours=24):
        out.append(exception("High", "Telemetry not current", "Mirrant data import",
                             f"Latest data is from {_ist(d.data_end)} IST",
                             "Run the Mirrant import or enable the live feed; label older figures as historical",
                             "System administrator"))
    return out


def _state_scorecard(d: Data, h: dict, counts: dict) -> list[dict]:
    from . import report_library_ext as ext   # noqa: PLC0415 - registered after this module
    days_with = [v for v in h["delivered"].values() if v is not None]
    avg = sum(days_with) / len(days_with) if days_with else None
    prev_total, prev_points = _prev_supply(d)
    n_prev_days = len(d.days)
    energy = ext.scheme_energy(d)
    inc = d.conn.execute(
        """select count(*) n, count(*) filter (where closed_at is not null and closed_at < %s) closed
           from wg.incident where created_at >= %s and created_at < %s""", (d.t1, d.t0, d.t1)).fetchone()
    wo = d.conn.execute(
        """select count(*) n, count(*) filter (where status = 'done') done from wg.work_order
           where incident_id is not null and created_at >= %s and created_at < %s""", (d.t0, d.t1)).fetchone()
    storages = d.conn.execute(
        """select count(*) n from wg.site where site_type in ('glbr', 'glsr', 'sump') and merged_into is null""").fetchone()["n"]
    low = d.conn.execute(
        """select count(distinct a.site_id) n from wg.alert a where a.rule_code in ('RESERVOIR_LOW', 'SUMP_LOW')
             and a.raised_at < %s and (a.cleared_at is null or a.cleared_at >= %s)""", (d.t1, d.t1)).fetchone()["n"]
    interrupted = None
    if len(d.days) <= 31:
        try:
            k = r_interruptions(d, {})["kpis"]
            interrupted = k[2]["value"]
        except ReportError:
            interrupted = None
    assessed = sum(counts.values())
    cl_val, cl_hint, _ = chlorine_verdict(h["chlorine"])
    point_days = sum(len(h["supply"][p["code"]]) for p in h["points"])
    exp_days = len(expected_days(d))
    return [
        _score("Districts connected", 1, "district", None, "Only onboarded districts; state total not recorded",
               status="Partial coverage"),
        _score("Schemes monitored", 1, "scheme", None, "JC Nagi Reddy RWS Scheme", status="Partial coverage"),
        _score("Supply points (villages) monitored", h["with_data"], f"of {len(h['points'])} metered", len(h["points"]),
               "metered supply points with at least one valid day", prev=prev_points),
        _score("Population served", None, "persons", None, "Not recorded in WaterGrid"),
        _score("Households covered", None, "households", None, "Not recorded in WaterGrid"),
        _score("Required water quantity", None, "m³/day", None, "needs population × approved LPCD"),
        _score("Recorded supply-point volume", _r(avg), "m³/day", None,
               "average per day with data; includes transmission (not unique end-use delivery)",
               prev=_r(prev_total / n_prev_days) if prev_total else None),
        _score("Demand vs supply gap", None, "m³/day", None, "needs required quantity"),
        _score("Supply achievement", None, "%", 100, "needs required quantity"),
        _score("LPCD (litres per capita per day)", None, "LPCD", JJM_LPCD, "JJM norm 55 LPCD; needs served population"),
        _score("Scheme functionality", pct(counts.get("Functional", 0), assessed), "% of sites", None,
               "sites reporting normally (see R003)"),
        _score("Functional / partial / non-functional sites",
               f"{counts.get('Functional', 0)} / {counts.get('Partially functional', 0)} / {counts.get('Non-functional', 0)}",
               "sites", None, "R003 rules", status="Information"),
        _score("Supply points with no data", len(h["points"]) - h["with_data"], "points", 0,
               "shown as unavailable, not zero supply", higher=False),
        _score("Villages with interrupted supply", interrupted, "points", 0,
               f"≥ {INTERRUPTION_MIN} min without flow (R014)", higher=False),
        _score("Water-quality testing coverage", None, "%", None,
               "laboratory / field tests not recorded; one online analyser at the WTP outlet"),
        _score("Verified water-quality compliance", cl_val, "%", 100, cl_hint),
        _score("Reservoirs below low level", low, f"of {storages} storages", 0, "open RESERVOIR_LOW / SUMP_LOW alerts",
               higher=False),
        _score("Active pumping stations", energy["active"], f"of {energy['stations']}", energy["stations"],
               "stations with run hours or energy in the period"),
        _score("Water balance / unexplained losses", None, "m³", None,
               "not reconciled: intake and WTP flow meters have no real readings"),
        _score("Total energy consumption", energy["kwh"], "kWh", None, "metered pumping stations"),
        _score("Specific energy consumption", energy["spec"], "kWh/m³", None,
               "stations with energy and volume both metered"),
        _score("Incidents opened / closed", f"{inc['n']} / {inc['closed']}", "incidents", None, "in the period",
               status="Information"),
        _score("Pending citizen complaints", None, "complaints", 0, "complaint register not connected"),
        _score("O&M work orders done", wo["done"], f"of {wo['n']}", wo["n"] or None, "work orders created in the period"),
        _score("Data confidence: point-days with valid data", pct(point_days, len(h["points"]) * exp_days), "%", 95,
               f"{point_days} of {len(h['points']) * exp_days} point-days"),
        _score("Devices reporting", pct(h["reporting"], h["devices"]), "%", 95, f"{h['reporting']} of {h['devices']} devices"),
    ]


@report(1, 1, "State Water Supply Performance Report", "Overall water supply performance across districts")
def r_state(d: Data, p: dict) -> dict:
    s, h = _scheme(d), _headline(d)
    _, counts = _functionality(d)
    silent = silent_devices(d)
    by_class = [{"class": c, "points": v["points"], "with_data": v["with_data"], "m3": _r(v["m3"]),
                 "share": pct(v["m3"], sum(x["m3"] for x in h["by_class"].values())),
                 "boundary": SUPPLY_BOUNDARY.get(c, "")} for c, v in sorted(h["by_class"].items(), key=lambda x: -x[1]["m3"])]
    return {"banner": PARTIAL_STATE_BANNER, "kpis": _perf_kpis(h, d), "chart": _delivered_chart(d, h),
            "tables": [table("Executive scorecard: target, actual and achievement", SCORE_COLS,
                             _state_scorecard(d, h, counts)),
                       table("Recorded supply-point volume by type", [
                           col("class", "Supply-point type"), col("points", "Points", num=True),
                           col("with_data", "With data", num=True), col("m3", "Recorded volume", "m³", True),
                           col("share", "Share", "%", True), col("boundary", "Measurement boundary")], by_class,
                             "Report the types separately: a transmission main may feed points already counted, so the "
                             "sum is not unique end-consumer delivery."),
                       table(f"{s['state']}: performance by district (onboarded data only)", PERF_COLS,
                             [_performance_row(d, h, s["district"])]),
                       table("Devices not reporting", SILENT_COLS, silent,
                             None if silent else "All devices sent a valid reading in the last 24 h of data."),
                       exceptions_table(_state_exceptions(d, h, silent), "Exceptions and executive recommendations")],
            "reliability": [{"item": "Supply points with data", "value": f"{h['with_data']} of {len(h['points'])}",
                             "status": "Complete" if h["with_data"] == len(h["points"]) else "Partial data"}],
            "notes": ["Recorded supply-point volume is what the meters recorded; it is not verified end-use delivery and "
                      "the measurement boundaries are not reconciled yet.",
                      "Open critical alerts are as at the end of the period; open critical data issues are listed "
                      "separately because missing data does not raise a supply alert.",
                      "Previous period: the same number of days immediately before this period."]}


@report(2, 1, "District Water Supply Performance Report", "Compare schemes and villages within each district")
def r_district(d: Data, p: dict) -> dict:
    s, h = _scheme(d), _headline(d)
    by_class = defaultdict(float)
    rows = []
    for pt in h["points"]:
        v = total(x["m3"] for x in h["supply"][pt["code"]].values())
        by_class[SUPPLY_CLASS.get(pt["site_type"], "Other")] += v or 0
        rows.append({"point": pt["name"], "class": SUPPLY_CLASS.get(pt["site_type"], "Other"), "m3": v,
                     "days": len(h["supply"][pt["code"]])})
    rows.sort(key=lambda r: -(r["m3"] or 0))
    return {"banner": PARTIAL_STATE_BANNER, "kpis": _perf_kpis(h, d),
            "chart": chart("pie", "class", [("m3", "Recorded volume (m³)")],
                           [{"class": k, "m3": round(v, 1)} for k, v in by_class.items() if v], "m³",
                           "Recorded supply-point volume by type"),
            "tables": [table(f"{s['district']} district: schemes", PERF_COLS, [_performance_row(d, h, s["name"])]),
                       table("Villages and supply points in the district",
                             [col("point", "Supply point"), col("class", "Type"), col("m3", "Recorded volume", "m³", True),
                              col("days", "Days with data", num=True)], rows)],
            "notes": ["Village boundaries are not yet mapped; supply points are listed by the metered location name."]}


@report(3, 1, "Scheme Functionality Status Report", "Identify functional, partially functional and non-functional schemes")
def r_functionality(d: Data, p: dict) -> dict:
    rows, counts = _functionality(d)
    order = {"Non-functional": 0, "Partially functional": 1, "Functional": 2}
    rows.sort(key=lambda r: (order[r["status"]], r["site"]))
    return {"kpis": [kpi("Functional", counts["Functional"], "sites", None, "good"),
                     kpi("Partially functional", counts["Partially functional"], "sites", None, "warn"),
                     kpi("Non-functional", counts["Non-functional"], "sites", None, "bad"),
                     kpi("Sites assessed", len(rows))],
            "chart": chart("pie", "status", [("n", "Sites")],
                           [{"status": k, "n": counts[k]} for k in order if counts[k]], None, "Functionality status"),
            "tables": [table("Site functionality", [col("site", "Site"), col("type", "Type"),
                                                    col("devices", "Devices reporting"), col("last", "Last reading (IST)"),
                                                    col("delivered", "Delivered in period", "m³", True),
                                                    col("status", "Status"), col("reason", "Reason")], rows)],
            "notes": ["Non-functional: no reading for more than 24 h before the data end. Partially functional: "
                      "reporting, but with a critical alert, an open data-quality issue, no water delivered, or a "
                      "reading older than 2 h.",
                      f"Data end: {_ist(d.data_end)} IST."]}


@report(4, 1, "Daily Executive Summary Report", "Summarise supply, quality, equipment and operational issues", period="day")
def r_daily_summary(d: Data, p: dict) -> dict:
    day = d.end
    h = _headline(d)
    prev = day - timedelta(days=1)
    pumps = _pump_day(d, "INTAKE", day) + _pump_day(d, "WTP-BALAPPAKONA", day)
    ran = [x for x in pumps if (x["hours"] or 0) > 0]
    intake = intake_volume(d).get(day)
    q_rows = []
    for dev, code, name, unit, rule in (("DEV-MA262FM_D1", "PH", "Treated water pH", "pH", "6.5 to 8.5"),
                                         ("DEV-MA262FM_D1", "TURBIDITY", "Treated water turbidity", "NTU", "≤ 1 NTU"),
                                         ("DEV-MA262FM_D1", "CHLORINE", "Residual chlorine", "mg/L", "≥ 0.2 mg/L"),
                                         ("DEV-MA262FM_AM1", "PH", "Raw water pH", "pH", "-"),
                                         ("DEV-MA262FM_AM1", "TURBIDITY", "Raw water turbidity", "NTU", "-")):
        r = quality_daily(d, dev, code).get(day)
        if code == "CHLORINE" and r:
            lo, hi, mean = r["plo"], r["phi"], r["pavg"]
            note = f"{r['implausible']} implausible reading(s) above 5 mg/L excluded" if r["implausible"] else ""
            if r["implausible"] and pct(r["implausible"], r["n"]) > CHLORINE_UNVERIFIED_SHARE:
                note += ": compliance unverified, field test needed"
        else:
            lo, hi, mean, note = (r["lo"], r["hi"], r["mean"], "") if r else (None, None, None, "")
        out = (r.get("outside") or 0) if r else 0
        q_rows.append({"param": name, "min": _r(lo, 2), "avg": _r(mean, 2), "max": _r(hi, 2), "unit": unit,
                       "limit": rule, "outside": out if r else None,
                       "status": "No data" if not r else "Unverified" if "unverified" in note else
                       ("Check" if out or note else "Within limit"),
                       "note": note})
    alerts = d.conn.execute(
        """select a.raised_at, a.severity, s.name site, a.message, a.status from wg.alert a
           left join wg.site s on s.id = a.site_id
           where a.raised_at >= %s and a.raised_at < %s order by a.raised_at""", (d.t0 + timedelta(days=(day - d.start).days), d.t1)).fetchall()
    sup_rows = []
    for pt in h["points"]:
        today = h["supply"][pt["code"]].get(day)
        yday = h["supply"][pt["code"]].get(prev)
        sup_rows.append({"point": pt["name"], "today": _r(today["m3"]) if today else None,
                         "yesterday": _r(yday["m3"]) if yday else None,
                         "change": pct((today["m3"] - yday["m3"]), yday["m3"]) if today and yday else None})
    delivered = h["delivered"].get(day)
    return {"kpis": [kpi("Recorded supply-point volume", delivered, "m³", "metered supply points; not unique end-use"),
                     kpi("Raw water drawn", _r(intake["total"]) if intake else None, "m³",
                         None if intake else "No real intake readings", "neutral" if intake else "warn"),
                     kpi("Treated water produced", _r(h["produced"].get(day)), "m³"),
                     kpi("Pumps that ran", f"{len(ran)} / {len(pumps)}" if pumps else None, None,
                         f"{total(x['hours'] for x in ran) or 0} pump-hours" if pumps else "No real pump readings"),
                     kpi("Alerts raised", len(alerts), None, None, "bad" if any(a["severity"] == "critical" for a in alerts) else "neutral"),
                     kpi("Devices reporting", f"{h['reporting']} / {h['devices']}")],
            "chart": chart("bar", "point", [("today", _fmt_day(day)), ("yesterday", _fmt_day(prev))],
                           sup_rows, "m³", "Water delivered by supply point"),
            "tables": [table("Water supply", [col("point", "Supply point"), col("today", _fmt_day(day), "m³", True),
                                              col("yesterday", _fmt_day(prev), "m³", True),
                                              col("change", "Change", "%", True)], sup_rows),
                       table("Water quality", [col("param", "Parameter"), col("min", "Min", num=True),
                                               col("avg", "Avg", num=True), col("max", "Max", num=True),
                                               col("unit", "Unit"), col("limit", "Limit (IS 10500)"),
                                               col("outside", "Readings outside", num=True), col("status", "Status"),
                                               col("note", "Note")], q_rows),
                       table("Pumps", [col("site", "Station"), col("pump", "Pump"), col("hours", "Run hours", "h", True),
                                       col("starts", "Starts", num=True)], pumps,
                             None if pumps else "No real pump readings for this day."),
                       table("Alerts raised", [col("time", "Raised (IST)"), col("severity", "Severity"),
                                               col("site", "Site"), col("message", "Message"), col("status", "Status")],
                             [{"time": _ist(a["raised_at"]), "severity": a["severity"], "site": a["site"],
                               "message": a["message"], "status": a["status"]} for a in alerts])],
            "notes": ["Change compares with the previous IST day."]}


@report(5, 1, "Government KPI Performance Report", "Compare actual performance against approved targets", status="partial",
        needs="Approved targets for data availability, energy and service levels; served population for LPCD")
def r_kpis(d: Data, p: dict) -> dict:
    prod = wtp_production(d)
    prod_days = [v for v in prod.values() if v is not None]
    ph = quality_daily(d, "DEV-MA262FM_D1", "PH")
    tu = quality_daily(d, "DEV-MA262FM_D1", "TURBIDITY")
    cl = quality_daily(d, "DEV-MA262FM_D1", "CHLORINE")
    comp, implausible = _chlorine_compliance(cl)
    dev = d.device_counts()
    devices, reporting = sum(r["devices"] for r in dev.values()), sum(r["reporting"] for r in dev.values())
    inc = d.conn.execute(
        """select count(*) n, count(*) filter (where closed_at is not null and (due_at is null or closed_at <= due_at)) ok
           from wg.incident where created_at >= %s and created_at < %s""", (d.t0, d.t1)).fetchone()

    def share_ok(q):
        n = sum(r["n"] for r in q.values())
        return pct(n - sum(r.get("outside") or 0 for r in q.values()), n)

    cl_val, cl_hint, _ = chlorine_verdict(cl)
    avg_prod = sum(prod_days) / len(prod_days) if prod_days else None
    rows = [
        _score("WTP capacity utilisation", pct(avg_prod, WTP_DESIGN_M3_PER_DAY), "%", None,
               f"avg daily production ÷ plant design capacity 37 MLD ({len(prod_days)} day(s) with real readings)"),
        _score("Treated water pH within 6.5-8.5", share_ok(ph), "% readings", 100, "IS 10500:2012"),
        _score("Treated water turbidity ≤ 1 NTU", share_ok(tu), "% readings", 100, "IS 10500:2012 acceptable limit"),
        _score("Residual chlorine ≥ 0.2 mg/L", cl_val, "% readings", 100, f"IS 10500:2012; {cl_hint}"),
        _score("Devices reporting", pct(reporting, devices), "%", None, "reading in the last 24 h of data"),
        _score("Incidents closed on time", pct(inc["ok"], inc["n"]), "%", None, f"{inc['n']} incident(s) raised in period"),
        _score("Service level (LPCD)", None, "LPCD", JJM_LPCD, "JJM norm 55 LPCD; needs served population"),
    ]
    del comp, implausible
    chart_rows = [{"kpi": r["kpi"], "actual": r["actual"] if isinstance(r["actual"], (int, float)) else None,
                   "target": r["target"] if isinstance(r["target"], (int, float)) else None}
                  for r in rows if r["unit"].startswith("%")]
    met = sum(1 for r in rows if r["status"] == "Met")
    return {"kpis": [kpi("KPIs met", met, f"of {len(rows)}", None, "good" if met == len(rows) else "warn"),
                     kpi("KPIs without a target", sum(1 for r in rows if r["status"] == "Target not set"), None,
                         "approve targets to assess these", "warn"),
                     kpi("Chlorine compliance", cl_val, "%" if isinstance(cl_val, float) else None, cl_hint,
                         "bad" if cl_val == "Unverified" else "neutral"),
                     kpi("Devices reporting", pct(reporting, devices), "%")],
            "chart": chart("bar", "kpi", [("actual", "Actual (%)"), ("target", "Target (%)")], chart_rows, "%",
                           "Actual vs target"),
            "tables": [table("Government KPIs: target, actual, variance and achievement", SCORE_COLS, rows)],
            "notes": ["Water-quality targets are the IS 10500:2012 limits. Other targets are not approved yet and show "
                      "'Not recorded'; the report assesses them once they are set."]}


@report(6, 1, "Critical Issues & Escalation Report", "Identify priority issues requiring management intervention")
def r_critical(d: Data, p: dict) -> dict:
    now = min(d.t1, max(d.data_end, d.t0))
    alerts = d.conn.execute(
        """select a.raised_at, a.severity, a.status, a.message, a.rule_code, a.acknowledged_by, s.name site, i.ref
           from wg.alert a left join wg.site s on s.id = a.site_id left join wg.incident i on i.id = a.incident_id
           where a.severity in ('critical', 'warning') and a.raised_at < %s
             and (a.cleared_at is null or a.cleared_at >= %s) order by a.severity, a.raised_at""", (d.t1, d.t0)).fetchall()
    incidents = d.conn.execute(
        """select i.ref, i.title, i.category, i.severity, i.status, i.assigned_to, i.created_at, i.due_at, s.name site
           from wg.incident i left join wg.site s on s.id = i.site_id
           where i.created_at < %s and (i.closed_at is null or i.closed_at >= %s)
           order by case i.severity when 'critical' then 0 when 'high' then 1 when 'medium' then 2 else 3 end,
                    i.created_at""", (d.t1, d.t0)).fetchall()

    def escalate_alert(a):
        age = (now - a["raised_at"]).total_seconds() / 3600
        if a["severity"] == "critical" and not a["acknowledged_by"]:
            return age, ("Escalate to Superintending Engineer" if age > 24 else
                         "Escalate to Executive Engineer" if age > 4 else "Operator to acknowledge")
        if a["status"] == "active" and age > 24:
            return age, "Escalate to Assistant Engineer"
        return age, "Monitor"

    a_rows = []
    for a in alerts:
        age, action = escalate_alert(a)
        a_rows.append({"raised": _ist(a["raised_at"]), "severity": a["severity"].title(), "site": a["site"],
                       "issue": a["message"], "status": a["status"], "age": _r(max(age, 0)), "incident": a["ref"],
                       "action": action})
    i_rows = []
    for i in incidents:
        overdue = i["due_at"] is not None and i["due_at"] < now and i["status"] != "closed"
        i_rows.append({"ref": i["ref"], "title": i["title"], "site": i["site"], "category": i["category"].replace("_", " "),
                       "severity": i["severity"].title(), "status": i["status"].replace("_", " "),
                       "assigned": i["assigned_to"] or "Unassigned", "age": _r((now - i["created_at"]).total_seconds() / 86400),
                       "action": "Overdue: escalate" if overdue else ("Assign an engineer" if not i["assigned_to"] else "In hand")})
    by_cat = defaultdict(int)
    for i in incidents:
        by_cat[i["category"].replace("_", " ").title()] += 1
    for a in alerts:
        by_cat["Alerts: " + a["severity"]] += 1
    esc = sum(1 for r in a_rows if r["action"].startswith("Escalate")) + sum(1 for r in i_rows if r["action"].startswith("Overdue"))
    return {"kpis": [kpi("Critical alerts", sum(1 for a in alerts if a["severity"] == "critical"), None, None, "bad"),
                     kpi("Warnings", sum(1 for a in alerts if a["severity"] == "warning"), None, None, "warn"),
                     kpi("Open incidents", len(incidents)),
                     kpi("Need escalation", esc, None, None, "bad" if esc else "good")],
            "chart": chart("bar", "category", [("n", "Issues")],
                           [{"category": k, "n": v} for k, v in sorted(by_cat.items(), key=lambda x: -x[1])], None,
                           "Issues by category"),
            "tables": [table("Alerts active in the period", [col("raised", "Raised (IST)"), col("severity", "Severity"),
                                                             col("site", "Site"), col("issue", "Issue"),
                                                             col("status", "Status"), col("age", "Age", "h", True),
                                                             col("incident", "Incident"), col("action", "Escalation")],
                             a_rows),
                       table("Incidents open in the period", [col("ref", "Ref"), col("title", "Title"), col("site", "Site"),
                                                              col("category", "Category"), col("severity", "Severity"),
                                                              col("status", "Status"), col("assigned", "Assigned to"),
                                                              col("age", "Age", "days", True), col("action", "Action")],
                             i_rows)],
            "notes": ["Escalation rule: an unacknowledged critical alert goes to the Executive Engineer after 4 h and "
                      "to the Superintending Engineer after 24 h; an incident past its due time is overdue.",
                      "Ages are measured to the end of the period or the data end, whichever is earlier."]}


# ================================================================================================ 2. Village supply

def _points_matrix(d: Data, p: dict) -> tuple[list[dict], dict]:
    pts = d.supply_points(p.get("site"))
    return pts, supply_daily(d, pts)


def _method(row: dict) -> str:
    methods = sorted({v["method"] for v in row.values()})
    return ", ".join(methods) or "no readings"


def point_observations(name: str, by_day: dict[date, float | None], days: list[date]) -> list[tuple[str, str]]:
    """Rule-based observations for one supply point: (observation, suggested check). Not a diagnosis."""
    vals = {x: by_day.get(x) for x in days}
    have = {x: v for x, v in vals.items() if v is not None}
    out = []
    if not have:
        return [(f"No readings for {len(days)} day(s)", "Check meter, power, SIM / modem and Mirrant mapping")]
    missing = [x for x in days if x not in have]
    if missing:
        out.append((f"No reading on {', '.join(x.strftime('%d %b') for x in missing)}",
                    "Check communication for those days"))
    zeros = [x for x, v in have.items() if v == 0]
    positive = [v for v in have.values() if v > 0]
    if zeros:
        extra = f"; {positive[0]:,.0f} m³ on the only other day" if len(positive) == 1 else ""
        out.append((f"Zero recorded on {len(zeros)} day(s){extra}",
                    "Confirm whether supply was really off (valve closed, pump off) or the meter is stuck"))
    if len(positive) >= 3:
        med = statistics.median(positive)
        for x, v in have.items():
            if 0 < v < 0.1 * med:
                out.append((f"Only {v:,.2f} m³ on {x.strftime('%d %b')} (usual {med:,.0f} m³)",
                            "Check for a supply interruption, partial day or meter fault"))
            elif 0.1 * med <= v < 0.5 * med:
                out.append((f"Reduction to {v:,.1f} m³ on {x.strftime('%d %b')} (usual {med:,.0f} m³)",
                            "Check pump operation and upstream supply that day"))
    return out


@report(7, 2, "Village-wise Daily Water Supply Report", "Water quantity received by each village", site_filter=True)
def r_village_daily(d: Data, p: dict) -> dict:
    pts, sup = _points_matrix(d, p)
    exp = expected_days(d)
    last = d.last_readings()
    tickets = open_tickets(d)
    owners = {r["site"]: r["owner"] for r in d.conn.execute(
        """select s.code site, string_agg(distinct i.assigned_to, ', ') owner from wg.incident i
           join wg.site s on s.id = i.site_id where i.status <> 'closed' and i.assigned_to is not null group by 1""").fetchall()}
    cols = [col("point", "Village / supply point"), col("class", "Type")] + \
           [col(day_key(day), day.strftime("%d %b"), "m³", True) for day in d.days] + \
           [col("total", "Total", "m³", True), col("avg", "Avg / day", "m³", True), col("status", "Status")]
    rows, status_rows, inv, excs = [], [], [], []
    classes: dict[str, dict[date, list]] = defaultdict(lambda: defaultdict(list))
    for pt in pts:
        s_ = sup[pt["code"]]
        cls = SUPPLY_CLASS.get(pt["site_type"], "Other")
        vals = [v["m3"] for v in s_.values()]
        days_valid = sum(1 for x in exp if x in s_)
        zero_days = sum(1 for x in exp if x in s_ and s_[x]["m3"] == 0)
        cover = _avg_cov = (sum(s_[x]["coverage"] for x in exp if x in s_) / len(exp) * 100) if exp else None
        status = data_status(days_valid, len(exp), zero_days, last.get(pt["code"]), d.data_end)
        r = {"point": pt["name"], "class": cls, "status": status}
        for day in d.days:
            r[day_key(day)] = _r(s_[day]["m3"]) if day in s_ else None
            if day in s_:
                classes[cls][day].append(s_[day]["m3"])
        r["total"], r["avg"] = total(vals), _r(sum(vals) / len(vals)) if vals else None
        rows.append(r)
        obs = point_observations(pt["name"], {x: s_[x]["m3"] for x in s_}, exp)
        for o, check in obs:
            inv.append({"point": pt["name"], "observation": o, "check": check,
                        "ticket": tickets.get(pt["code"], ""), "owner": owners.get(pt["code"], "Not assigned")})
        tgt = SUPPLY_TARGETS.get(pt["code"], {})
        need = tgt.get("scheduled_m3_per_day")
        popn = tgt.get("population")
        status_rows.append({
            "id": pt["code"], "point": pt["name"], "class": cls, "boundary": SUPPLY_BOUNDARY.get(cls, ""),
            "valid": f"{days_valid} of {len(exp)}", "zero": zero_days, "cover": _r(cover, 0) if cover is not None else None,
            "last": _ist(last.get(pt["code"])) or "Never", "avg": r["avg"],
            "required": need if need is not None else NOT_RECORDED,
            "ach": pct(r["avg"], need) if need and r["avg"] is not None else NOT_RECORDED,
            "lpcd": _r(r["avg"] * 1000 / popn) if popn and r["avg"] is not None else NOT_RECORDED,
            "status": status, "reason": "; ".join(o for o, _ in obs) or "No anomaly found",
            "ticket": tickets.get(pt["code"], ""), "owner": owners.get(pt["code"], "Not assigned")})
        del _avg_cov
    # subtotals by type; the overall sum is labelled as recorded volume, not unique delivery
    for cls in ("Domestic", "Transmission", "Industrial", "Municipal", "Other"):
        if cls not in classes:
            continue
        sub = {day: total(classes[cls].get(day, [])) for day in d.days}
        rows.append({"point": f"Subtotal: {cls}", "class": "", "status": "",
                     **{day_key(k): v for k, v in sub.items()}, "total": total(sub.values()), "avg": None})
    day_tot = {day: total(sup[pt["code"]][day]["m3"] for pt in pts if day in sup[pt["code"]]) for day in d.days}
    rows.append({"point": "Total recorded (not unique delivery)", "class": "", "status": "",
                 **{day_key(k): v for k, v in day_tot.items()}, "total": total(day_tot.values()), "avg": None})
    top = sorted(rows[:len(pts)], key=lambda r: -(r["total"] or 0))[:8]
    with_data = sum(1 for pt in pts if sup[pt["code"]])
    point_days = sum(sum(1 for x in exp if x in sup[pt["code"]]) for pt in pts)
    have = {k: v for k, v in day_tot.items() if v is not None and k in exp}
    hi = max(have.items(), key=lambda x: x[1]) if have else None
    lo = min(have.items(), key=lambda x: x[1]) if have else None
    for row_ in status_rows:
        if row_["status"] in ("No data", "Stale data"):
            excs.append(exception("High", "Supply point without readings" if row_["status"] == "No data" else
                                  "Supply point stale", row_["point"], row_["reason"],
                                  "Check meter, power and communication; report as unavailable, not zero supply",
                                  "O&M engineer", row_["ticket"] or None))
        elif row_["zero"]:
            excs.append(exception("Medium", "Zero supply recorded", row_["point"], row_["reason"],
                                  "Confirm with the operator whether supply was off; inspect the meter if not",
                                  "Section officer", row_["ticket"] or None))
    if hi and lo and hi[1] and (hi[1] - lo[1]) / hi[1] > 0.5:
        excs.append(exception("Medium", "Large day-to-day reduction", f"{_fmt_day(lo[0])}",
                              f"{lo[1]:,.0f} m³ vs {hi[1]:,.0f} m³ on {_fmt_day(hi[0])}",
                              "Investigate supply operations, pumps, meter coverage and data availability; not by itself "
                              "proof of household shortage", "Assistant Engineer (O&M)"))
    return {"kpis": [kpi("Recorded supply-point volume", total(day_tot.values()), "m³",
                         "all metered points; includes transmission, not unique delivery"),
                     kpi("Supply points with data", pct(with_data, len(pts)), "%", f"{with_data} of {len(pts)} points",
                         "good" if with_data == len(pts) else "warn"),
                     kpi("Point-days with valid data", pct(point_days, len(pts) * len(exp)), "%",
                         f"{point_days} of {len(pts) * len(exp)} point-days", "good" if point_days == len(pts) * len(exp)
                         else "warn"),
                     kpi("Highest day", hi[1] if hi else None, "m³", _fmt_day(hi[0]) if hi else None),
                     kpi("Lowest day", lo[1] if lo else None, "m³", _fmt_day(lo[0]) if lo else None),
                     kpi("Highest-to-lowest reduction", pct(hi[1] - lo[1], hi[1]) if hi and lo else None, "%",
                         "not proof of household shortage")],
            "chart": chart("stacked", "day", [(r["point"], r["point"]) for r in top],
                           [{"day": day.strftime("%d %b"), **{r["point"]: r[day_key(day)] for r in top}} for day in d.days],
                           "m³", "Daily recorded volume (largest supply points)"),
            "tables": [table("Daily water supply", cols, rows, "'–' means no valid reading that day: it is not zero supply."),
                       table("Supply point status, targets and accountability", [
                           col("point", "Supply point"), col("id", "Supply point ID"), col("class", "Type"),
                           col("boundary", "Measurement boundary"), col("valid", "Days with valid readings"),
                           col("zero", "Days measured zero", num=True), col("cover", "Interval coverage", "%", True),
                           col("last", "Last received reading (IST)"), col("avg", "Recorded / day", "m³", True),
                           col("required", "Required / day", "m³"), col("ach", "Achievement", "%"),
                           col("lpcd", "Actual LPCD"), col("status", "Status"), col("reason", "Suspected reason"),
                           col("ticket", "O&M ticket"), col("owner", "Responsible officer")], status_rows,
                             "District, mandal, gram panchayat, habitation, population and households are not recorded "
                             "for the supply points yet; required volume, achievement and LPCD follow once they are."),
                       table("Supply points requiring investigation", [
                           col("point", "Supply point"), col("observation", "Observation"), col("check", "Suggested check"),
                           col("ticket", "O&M ticket"), col("owner", "Responsible officer")], inv,
                             None if inv else "No anomaly found."),
                       exceptions_table(excs)],
            "reliability": [{"item": "Supply points with data", "value": f"{with_data} of {len(pts)} ({pct(with_data, len(pts))} %)",
                             "status": "Complete" if with_data == len(pts) else "Partial data"},
                            {"item": "Point-days with valid data", "value": f"{point_days} of {len(pts) * len(exp)}",
                             "status": "Complete" if point_days == len(pts) * len(exp) else "Partial data"}],
            "notes": ["Mirrant daily totals are dated as Mirrant stamps them (midnight IST).",
                      "Interval coverage is the share of each day covered by readings (100 % for Mirrant daily totals).",
                      "Suspected reasons are rule-based observations to check, not confirmed causes."]}


@report(8, 2, "Village-wise Hourly Water Supply Report", "Hourly distribution patterns", period="hourly", site_filter=True)
def r_village_hourly(d: Data, p: dict) -> dict:
    pts = d.supply_points(p.get("site"))
    codes = {pt["code"] for pt in pts}
    tags = [t for t in d.tags() if t["site"] in codes]
    hourly_t = {t["site"]: t["num"] for t in tags if t["code"] == "HOURLY_VOLUME"}
    rate_t = {t["site"]: t["num"] for t in tags if t["code"] == "FLOW_RATE"}
    hourly = d.hourly(list(hourly_t.values()))
    rate = d.flow([n for s, n in rate_t.items()], "hour")
    hours = [d.t0 + timedelta(hours=i) for i in range(int((d.t1 - d.t0).total_seconds() // 3600))]
    rows, methods = [], {}
    for h in hours:
        r = {"hour": h.astimezone(IST).strftime("%d %b %H:00")}
        for pt in pts:
            v = None
            if pt["code"] in hourly_t and h in hourly.get(hourly_t[pt["code"]], {}):
                v, methods[pt["code"]] = hourly[hourly_t[pt["code"]]][h], "Mirrant hourly total"
            elif pt["code"] in rate_t and h in rate.get(rate_t[pt["code"]], {}):
                v = rate[rate_t[pt["code"]]][h]["vol"]
                methods.setdefault(pt["code"], "flow rate integrated per hour")
            r[pt["code"]] = _r(v)
        r["total"] = total(r[pt["code"]] for pt in pts)
        rows.append(r)
    rows = [r for r in rows if r["total"] is not None] or rows[:0]
    peak = max(rows, key=lambda r: r["total"] or 0) if rows else None
    shown = sorted(pts, key=lambda pt: -sum(r[pt["code"]] or 0 for r in rows))[:6]
    return {"kpis": [kpi("Total delivered", total(r["total"] for r in rows), "m³"),
                     kpi("Hours with data", len(rows), f"of {len(hours)}"),
                     kpi("Peak hour", peak["hour"] if peak else None, None,
                         f"{peak['total']} m³" if peak else None)],
            "chart": chart("line", "hour", [(pt["code"], pt["name"]) for pt in shown], rows, "m³",
                           "Hourly water delivered"),
            "tables": [table("Hourly water supply (m³)", [col("hour", "Hour (IST)")] +
                             [col(pt["code"], pt["name"], "m³", True) for pt in pts] + [col("total", "Total", "m³", True)],
                             rows, None if rows else "No hourly readings in this period."),
                       table("Method per supply point", [col("point", "Supply point"), col("method", "Method")],
                             [{"point": pt["name"], "method": methods.get(pt["code"], "no readings")} for pt in pts])],
            "notes": [f"Hourly reports cover at most {MAX_DAYS_HOURLY} days."]}


@report(9, 2, "Village-wise Monthly Water Supply Report", "Monthly water delivery performance", period="monthly",
        site_filter=True)
def r_village_monthly(d: Data, p: dict) -> dict:
    pts, sup = _points_matrix(d, p)
    months = sorted({(day.year, day.month) for day in d.days})
    label = lambda ym: date(ym[0], ym[1], 1).strftime("%b %Y")  # noqa: E731
    rows = []
    for pt in pts:
        s = sup[pt["code"]]
        r = {"point": pt["name"], "class": SUPPLY_CLASS.get(pt["site_type"], "Other")}
        for ym in months:
            vals = [v["m3"] for day, v in s.items() if (day.year, day.month) == ym]
            r[f"m{ym[0]}{ym[1]:02d}"] = total(vals)
            r[f"n{ym[0]}{ym[1]:02d}"] = len(vals)
        r["total"] = total(v["m3"] for v in s.values())
        rows.append(r)
    cols = [col("point", "Village / supply point"), col("class", "Type")]
    for ym in months:
        cols += [col(f"m{ym[0]}{ym[1]:02d}", label(ym), "m³", True), col(f"n{ym[0]}{ym[1]:02d}", "Days", num=True)]
    cols.append(col("total", "Total", "m³", True))
    return {"kpis": [kpi("Total delivered", total(r["total"] for r in rows), "m³"), kpi("Months", len(months)),
                     kpi("Supply points", len(pts))],
            "chart": chart("bar", "month", [("m3", "Delivered (m³)")],
                           [{"month": label(ym), "m3": total(r[f"m{ym[0]}{ym[1]:02d}"] for r in rows)} for ym in months],
                           "m³", "Monthly water delivered"),
            "tables": [table("Monthly water supply", cols, rows)],
            "notes": ["'Days' is the number of days in that month with meter data; a month with few days is partial."]}


def _target(code: str, key: str):
    return SUPPLY_TARGETS.get(code, {}).get(key)


@report(10, 2, "Scheduled vs Actual Water Supply Report", "Compare promised and actual supply", site_filter=True,
        status="partial", needs="Scheduled daily quantity per supply point")
def r_scheduled(d: Data, p: dict) -> dict:
    pts, sup = _points_matrix(d, p)
    rows = []
    for pt in pts:
        s = sup[pt["code"]]
        vals = [v["m3"] for v in s.values()]
        avg = sum(vals) / len(vals) if vals else None
        sched = _target(pt["code"], "scheduled_m3_per_day")
        below = sum(1 for v in vals if sched and v < sched) if sched else None
        rows.append({"point": pt["name"], "scheduled": sched if sched is not None else NOT_RECORDED,
                     "actual": _r(avg), "achieved": pct(avg, sched) if sched else None,
                     "below": below, "days": len(vals),
                     "status": "Schedule not recorded" if sched is None else
                     ("On schedule" if avg and avg >= sched else "Below schedule")})
    set_n = sum(1 for r in rows if r["scheduled"] != NOT_RECORDED)
    return {"kpis": [kpi("Supply points with a schedule", set_n, f"of {len(rows)}", None, "warn" if set_n < len(rows) else "good"),
                     kpi("Avg delivered / day", total(r["actual"] for r in rows), "m³")],
            "chart": chart("bar", "point", [("actual", "Actual avg / day (m³)")], rows, "m³", "Actual daily supply"),
            "tables": [table("Scheduled vs actual", [col("point", "Village / supply point"),
                                                     col("scheduled", "Scheduled / day", "m³"),
                                                     col("actual", "Actual avg / day", "m³", True),
                                                     col("achieved", "Achieved", "%", True),
                                                     col("below", "Days below schedule", num=True),
                                                     col("days", "Days with data", num=True), col("status", "Status")], rows)],
            "notes": ["Scheduled quantities are not recorded in WaterGrid yet. Record them per supply point (RWS&S "
                      "supply schedule) and this report compares automatically."]}


@report(11, 2, "Litres Per Capita Per Day (LPCD) Report", "Calculate water received per person using served population",
        site_filter=True, status="partial", needs="Served population per village / supply point")
def r_lpcd(d: Data, p: dict) -> dict:
    pts, sup = _points_matrix(d, p)
    rows = []
    for pt in pts:
        vals = [v["m3"] for v in sup[pt["code"]].values()]
        avg = sum(vals) / len(vals) if vals else None
        pop = _target(pt["code"], "population")
        lpcd = _r(avg * 1000 / pop) if avg is not None and pop else None
        domestic = SUPPLY_CLASS.get(pt["site_type"]) == "Domestic"
        rows.append({"point": pt["name"], "class": SUPPLY_CLASS.get(pt["site_type"], "Other"),
                     "population": pop if pop else (NOT_RECORDED if domestic else "n/a"), "avg": _r(avg),
                     "lpcd": lpcd, "norm": JJM_LPCD if domestic else None,
                     "status": ("n/a (not domestic)" if not domestic else "Population not recorded" if not pop else
                                "Meets norm" if lpcd >= JJM_LPCD else "Below norm")})
    return {"kpis": [kpi("JJM norm", JJM_LPCD, "LPCD"),
                     kpi("Villages with population", sum(1 for r in rows if isinstance(r["population"], (int, float))),
                         f"of {sum(1 for r in rows if r['class'] == 'Domestic')} domestic", None, "warn")],
            "chart": None,
            "tables": [table("LPCD by village", [col("point", "Village / supply point"), col("class", "Type"),
                                                 col("population", "Population served"),
                                                 col("avg", "Avg delivered / day", "m³", True),
                                                 col("lpcd", "LPCD", "L/person/day", True), col("norm", "Norm", "LPCD", True),
                                                 col("status", "Status")], rows)],
            "notes": ["LPCD = average daily m³ × 1000 ÷ population served. Population served per supply point is not "
                      "recorded yet; add it from the village records to calculate LPCD.",
                      "Industrial and transmission meters are not assessed for LPCD."]}


def _duration(d: Data, pts: list[dict]) -> dict[str, dict[date, dict]]:
    codes = {pt["code"] for pt in pts}
    rate_t = {t["site"]: t["num"] for t in d.tags() if t["site"] in codes and t["code"] == "FLOW_RATE"}
    flows = d.flow(list(rate_t.values()), "day")
    return {pt["code"]: flows.get(rate_t.get(pt["code"]), {}) for pt in pts}


@report(12, 2, "Village Water Supply Duration Report", "Actual duration of daily water delivery", site_filter=True)
def r_duration(d: Data, p: dict) -> dict:
    pts = d.supply_points(p.get("site"))
    dur = _duration(d, pts)
    rows = []
    for pt in pts:
        r = {"point": pt["name"]}
        hrs = []
        for day in d.days:
            x = dur[pt["code"]].get(day)
            v = _r(x["running"] / 3600) if x and x["running"] is not None else (0.0 if x else None)
            r[day_key(day)] = v
            if v is not None:
                hrs.append(v)
        r["avg"] = _r(sum(hrs) / len(hrs)) if hrs else None
        sched = _target(pt["code"], "scheduled_hours")
        r["scheduled"] = sched if sched else NOT_RECORDED
        rows.append(r)
    with_data = [r for r in rows if r["avg"] is not None]
    return {"kpis": [kpi("Avg supply duration", _r(sum(r["avg"] for r in with_data) / len(with_data)) if with_data else None,
                         "h/day", f"{len(with_data)} supply point(s) with flow readings"),
                     kpi("Longest", max((r["avg"] for r in with_data), default=None), "h/day")],
            "chart": chart("bar", "point", [("avg", "Avg hours of supply / day")], with_data, "h",
                           "Average daily supply duration"),
            "tables": [table("Hours of supply per day", [col("point", "Village / supply point")] +
                             [col(day_key(day), day.strftime("%d %b"), "h", True) for day in d.days] +
                             [col("avg", "Avg", "h", True), col("scheduled", "Scheduled", "h")], rows)],
            "notes": [f"Water is counted as flowing while the meter reads above {FLOW_ON} m³/h; a reading is held for "
                      "at most 15 minutes. Days without flow-rate readings are blank."]}


@report(13, 2, "Village Water Shortage Report", "Identify villages receiving below-target quantities", site_filter=True)
def r_shortage(d: Data, p: dict) -> dict:
    pts, sup = _points_matrix(d, p)
    rows, short_points = [], set()
    for pt in pts:
        s = sup[pt["code"]]
        vals = [v["m3"] for v in s.values() if v["m3"] is not None]
        sched = _target(pt["code"], "scheduled_m3_per_day")
        ref, basis = (sched, "scheduled quantity") if sched else \
            ((statistics.median(vals), "usual (median of the period)") if len(vals) >= 3 else (None, None))
        if not ref:
            continue
        for day, v in sorted(s.items()):
            if v["m3"] is not None and v["m3"] < SHORTAGE_BELOW * ref:
                short_points.add(pt["code"])
                rows.append({"point": pt["name"], "day": _fmt_day(day), "actual": _r(v["m3"]), "reference": _r(ref),
                             "basis": basis, "short": _r(ref - v["m3"]), "pct": pct(ref - v["m3"], ref)})
    by_point = defaultdict(float)
    for r in rows:
        by_point[r["point"]] += r["short"] or 0
    return {"kpis": [kpi("Villages with a shortage", len(short_points), f"of {len(pts)}", None,
                         "bad" if short_points else "good"),
                     kpi("Shortage days", len(rows)), kpi("Total shortfall", total(r["short"] for r in rows), "m³")],
            "chart": chart("bar", "point", [("short", "Shortfall (m³)")],
                           [{"point": k, "short": round(v, 1)} for k, v in sorted(by_point.items(), key=lambda x: -x[1])],
                           "m³", "Shortfall by village"),
            "tables": [table("Shortage days", [col("point", "Village / supply point"), col("day", "Day"),
                                               col("actual", "Delivered", "m³", True),
                                               col("reference", "Reference", "m³", True), col("basis", "Reference basis"),
                                               col("short", "Shortfall", "m³", True), col("pct", "Shortfall", "%", True)],
                             rows, None if rows else "No day fell below the reference.")],
            "notes": [f"A day is a shortage when delivery is below {int(SHORTAGE_BELOW * 100)} % of the reference. The "
                      "reference is the scheduled quantity when recorded, otherwise the point's usual (median) daily "
                      "delivery in the period, which needs at least 3 days of data."]}


def interruptions(points: list[tuple[datetime, float]], t0: datetime, t1: datetime,
                  min_minutes: int = INTERRUPTION_MIN) -> list[dict]:
    """Periods without supply: flow at or below FLOW_ON, or no reading for more than 15 min."""
    out, start, cause = [], None, None
    hold = timedelta(seconds=MAX_HOLD_S)

    def close(at):
        if start is not None and (at - start) >= timedelta(minutes=min_minutes):
            out.append({"start": start, "end": at, "hours": (at - start).total_seconds() / 3600, "cause": cause})

    prev_t = None
    for t, v in points:
        if prev_t is not None and t - prev_t > hold and start is None:
            start, cause = prev_t + hold, "no data"
        flowing = v > FLOW_ON
        if flowing and start is not None:
            close(t)
            start = None
        elif not flowing and start is None:
            start, cause = t, "zero flow"
        prev_t = t
    if start is not None:
        close(min(t1, prev_t + hold) if cause == "zero flow" else prev_t + hold)
    return out


@report(14, 2, "Village Water Supply Interruption Report", "Track supply interruptions and their duration", site_filter=True)
def r_interruptions(d: Data, p: dict) -> dict:
    if (d.end - d.start).days + 1 > 31:
        raise ReportError("Choose at most 31 days for the interruption report")
    pts = d.supply_points(p.get("site"))
    codes = {pt["code"] for pt in pts}
    rate_t = {t["site"]: t["num"] for t in d.tags() if t["site"] in codes and t["code"] == "FLOW_RATE"}
    series = d.points(list(rate_t.values()))
    rows, per = [], defaultdict(lambda: [0, 0.0])
    names = {pt["code"]: pt["name"] for pt in pts}
    for code, num in rate_t.items():
        for i in interruptions(series.get(num, []), d.t0, d.t1):
            rows.append({"point": names[code], "start": _ist(i["start"]), "end": _ist(i["end"]),
                         "hours": _r(i["hours"], 2), "cause": i["cause"]})
            per[names[code]][0] += 1
            per[names[code]][1] += i["hours"]
    rows.sort(key=lambda r: (r["point"], r["start"]))
    return {"kpis": [kpi("Interruptions", len(rows), None, f"≥ {INTERRUPTION_MIN} min", "warn" if rows else "good"),
                     kpi("Total hours without supply", total(r["hours"] for r in rows), "h"),
                     kpi("Villages affected", len(per), f"of {len(rate_t)} with flow meters")],
            "chart": chart("bar", "point", [("hours", "Hours without supply")],
                           [{"point": k, "hours": round(v[1], 1)} for k, v in sorted(per.items(), key=lambda x: -x[1][1])],
                           "h", "Hours without supply by village"),
            "tables": [table("Interruptions", [col("point", "Village / supply point"), col("start", "From (IST)"),
                                               col("end", "To (IST)"), col("hours", "Duration", "h", True),
                                               col("cause", "Cause")], rows,
                             None if rows else "No interruption longer than 30 minutes."),
                       table("Summary by village", [col("point", "Village / supply point"), col("n", "Interruptions", num=True),
                                                    col("hours", "Hours", "h", True)],
                             [{"point": k, "n": v[0], "hours": round(v[1], 2)} for k, v in sorted(per.items())])],
            "notes": [f"An interruption is at least {INTERRUPTION_MIN} minutes with flow at or below {FLOW_ON} m³/h, or "
                      "with no reading for more than 15 minutes (cause 'no data': meter or communication).",
                      "Supply points without a flow-rate meter cannot be assessed."]}


@report(15, 2, "Village-wise Chlorination Verification Report", "Track verified and pending chlorination evidence",
        site_filter=True, status="partial", needs="Field residual-chlorine test records per village")
def r_chlorination(d: Data, p: dict) -> dict:
    cl = quality_daily(d, "DEV-MA262FM_D1", "CHLORINE")
    rows = []
    for day in d.days:
        r = cl.get(day)
        if not r:
            rows.append({"day": _fmt_day(day), "n": 0, "plausible": 0, "min": None, "avg": None, "max": None,
                         "ok": None, "implausible": 0, "status": "No readings"})
            continue
        plausible = r["n"] - (r["implausible"] or 0)
        ok = pct(plausible - (r["outside"] or 0), plausible)
        status = ("Suspected instrument fault: field test needed" if plausible == 0 else
                  "Verified at WTP outlet" if ok is not None and ok >= 95 else "Below 0.2 mg/L: check dosing")
        rows.append({"day": _fmt_day(day), "n": r["n"], "plausible": plausible, "min": _r(r["plo"], 2),
                     "avg": _r(r["pavg"], 2), "max": _r(r["phi"], 2), "ok": ok, "implausible": r["implausible"],
                     "status": status})
    villages = [{"point": pt["name"], "evidence": "Pending", "last": NOT_RECORDED,
                 "source": "WTP outlet analyser only"} for pt in d.supply_points(p.get("site"))
                if SUPPLY_CLASS.get(pt["site_type"]) == "Domestic"]
    verified = sum(1 for r in rows if r["status"].startswith("Verified"))
    return {"kpis": [kpi("Days verified at WTP outlet", verified, f"of {len(rows)}", None, "good" if verified == len(rows) else "warn"),
                     kpi("Implausible readings", sum(r["implausible"] for r in rows), None, "above 5 mg/L",
                         "bad" if any(r["implausible"] for r in rows) else "good"),
                     kpi("Villages with field evidence", 0, f"of {len(villages)}", "no field tests recorded", "warn")],
            "chart": chart("line", "day", [("avg", "Avg residual chlorine (mg/L)"), ("min", "Min (mg/L)")],
                           rows, "mg/L", "Residual chlorine at WTP outlet (plausible readings)"),
            "tables": [table("Residual chlorine at the WTP outlet", [col("day", "Day"), col("n", "Readings", num=True),
                                                                      col("plausible", "Plausible", num=True),
                                                                      col("min", "Min", "mg/L", True), col("avg", "Avg", "mg/L", True),
                                                                      col("max", "Max", "mg/L", True),
                                                                      col("ok", "≥ 0.2 mg/L", "%", True),
                                                                      col("implausible", "Above 5 mg/L", num=True),
                                                                      col("status", "Status")], rows),
                       table("Village chlorination evidence", [col("point", "Village / supply point"),
                                                               col("evidence", "Field test evidence"),
                                                               col("last", "Last test"), col("source", "Current source")],
                             villages)],
            "notes": ["Readings above 5 mg/L are physically implausible for drinking water and are treated as an "
                      "analyser or scaling fault, not as chlorination. They need an independent field test.",
                      "Village-level verification needs field residual-chlorine tests (e.g. OTK/DPD kit) recorded "
                      "against each village; none are recorded in WaterGrid yet."]}


@report(16, 2, "Household Water Service Coverage Report",
        "Monitor household service and representative tap verification", site_filter=True, status="needs_data",
        needs="Household connection (FHTC) counts and tap verification records per village")
def r_households(d: Data, p: dict) -> dict:
    pts = [pt for pt in d.supply_points(p.get("site")) if SUPPLY_CLASS.get(pt["site_type"]) == "Domestic"]
    pts_sup = supply_daily(d, pts)
    rows = [{"point": pt["name"], "households": NOT_RECORDED, "fhtc": NOT_RECORDED, "coverage": None,
             "tap": "Pending", "supply": "Yes" if pts_sup[pt["code"]] else "No meter data"} for pt in pts]
    return {"kpis": [kpi("Villages listed", len(rows)), kpi("Households recorded", 0, None, "not recorded yet", "warn"),
                     kpi("Taps verified", 0, None, None, "warn")],
            "chart": None,
            "tables": [table("Household service coverage", [col("point", "Village / supply point"),
                                                            col("households", "Households"),
                                                            col("fhtc", "Functional tap connections"),
                                                            col("coverage", "Coverage", "%", True),
                                                            col("tap", "Representative tap verified"),
                                                            col("supply", "Bulk supply metered")], rows)],
            "notes": ["Needed to complete this report: number of households and functional household tap connections "
                      "(FHTC, e.g. from the JJM IMIS) per village, and representative tap verification visits."]}


@report(17, 2, "Single Village Scheme (SVS) Report", "Performance of individual village schemes", status="needs_data",
        needs="Single village schemes registered in WaterGrid")
def r_svs(d: Data, p: dict) -> dict:
    schemes = d.conn.execute("select code, name from wg.scheme order by name").fetchall()
    pts = d.supply_points()
    rows = [{"scheme": s["name"], "villages": len(pts), "type": "Multi-village scheme" if len(pts) > 1 else "Single village scheme"}
            for s in schemes]
    svs = [r for r in rows if r["type"] == "Single village scheme"]
    return {"kpis": [kpi("Single village schemes", len(svs), None, "registered in WaterGrid", "warn" if not svs else "good"),
                     kpi("Schemes registered", len(rows))],
            "chart": None,
            "tables": [table("Registered schemes", [col("scheme", "Scheme"), col("villages", "Metered supply points", num=True),
                                                    col("type", "Classification")], rows),
                       table("Single village schemes", [col("scheme", "Scheme"), col("villages", "Villages", num=True)], svs,
                             None if svs else "No single village scheme is registered yet. JC Nagi Reddy is a multi-village "
                                              "scheme; see the MVS report.")],
            "notes": ["Single village schemes appear here once they are registered with their own source and meters."]}


@report(18, 2, "Multi-Village Scheme (MVS) Report", "Compare supply distribution across connected villages")
def r_mvs(d: Data, p: dict) -> dict:
    pts, sup = _points_matrix(d, p)
    prod = wtp_production(d)
    rows = []
    for pt in pts:
        vals = [v["m3"] for v in sup[pt["code"]].values()]
        rows.append({"point": pt["name"], "class": SUPPLY_CLASS.get(pt["site_type"], "Other"), "total": total(vals),
                     "avg": _r(sum(vals) / len(vals)) if vals else None, "days": len(vals)})
    grand = total(r["total"] for r in rows) or 0
    for r in rows:
        r["share"] = pct(r["total"], grand)
    rows.sort(key=lambda r: -(r["total"] or 0))
    produced = total(prod.values())
    both = [day for day in d.days if day in prod and any(day in sup[pt["code"]] for pt in pts)]
    same_del = total(sup[pt["code"]][day]["m3"] for pt in pts for day in both if day in sup[pt["code"]])
    same_prod = total(prod[day] for day in both)
    return {"kpis": [kpi("Villages and supply points", len(rows)), kpi("Total delivered", grand, "m³"),
                     kpi("WTP production", produced, "m³", None if prod else "No real WTP outlet readings",
                         "neutral" if prod else "warn"),
                     kpi("Delivered ÷ produced", pct(same_del, same_prod), "%",
                         f"over {len(both)} day(s) with both readings; includes the trunk-main meter")],
            "chart": chart("pie", "point", [("total", "Delivered (m³)")], [r for r in rows if r["total"]], "m³",
                           "Share of water delivered"),
            "tables": [table("Distribution across connected villages", [col("point", "Village / supply point"),
                                                                        col("class", "Type"),
                                                                        col("total", "Delivered", "m³", True),
                                                                        col("share", "Share", "%", True),
                                                                        col("avg", "Avg / day", "m³", True),
                                                                        col("days", "Days with data", num=True)], rows)],
            "notes": ["Supply points have meter data on different days; compare shares over the same days for a fair view."]}


# ================================================================================================ 3. Raw water intake

def _pump_day(d: Data, site: str, day: date) -> list[dict]:
    pumps = sorted({t["code"].split("_")[0] for t in d.tags() if t["site"] == site and t["code"].endswith("_STATUS")
                    and t["code"].startswith("P")})
    hours = counter_daily(d, site, [f"{p}_TODAY_RUN_HOURS" for p in pumps])
    status_t = {p: d.tag(site, f"{p}_STATUS") for p in pumps}
    status = d.points([t["num"] for t in status_t.values() if t])
    out = []
    for pmp in pumps:
        runs = _status_runs(status.get(status_t[pmp]["num"], []), d.t1) if status_t[pmp] else {}
        h = hours.get(f"{pmp}_TODAY_RUN_HOURS", {}).get(day)
        if h is not None:
            out.append({"site": d.site_names().get(site, site), "pump": pmp, "hours": _r(h, 2),
                        "starts": runs[day]["starts"] if day in runs else (0 if status_t[pmp] else None)})
    return out


def tag_stats(d: Data, nums: list[int]) -> dict[int, dict]:
    """Per signal over the period: valid / demonstration / rejected counts, last valid reading, first and last valid
    value (opening and closing totaliser) and min / avg / max of valid values."""
    if not nums:
        return {}
    rows = d.conn.execute(
        """select tag_num,
                  count(*) filter (where quality & %(bad)s = 0) n_ok,
                  count(*) filter (where quality & 64 <> 0 and quality & 9 = 0) n_demo,
                  count(*) filter (where quality & 9 <> 0) n_rej,
                  count(*) filter (where quality & 73 = 0) n_real,
                  max(ts) filter (where quality & %(bad)s = 0) last_ok,
                  (array_agg(value order by ts) filter (where quality & %(bad)s = 0))[1] first_v,
                  (array_agg(value order by ts desc) filter (where quality & %(bad)s = 0))[1] last_v,
                  avg(value) filter (where quality & %(bad)s = 0) avg_v,
                  min(value) filter (where quality & %(bad)s = 0) min_v,
                  max(value) filter (where quality & %(bad)s = 0) max_v,
                  bit_or(quality) filter (where quality & %(bad)s = 0) q
           from wg.observation where tag_num = any(%(nums)s) and ts >= %(t0)s and ts < %(t1)s group by 1""",
        {"bad": d.bad, "nums": nums, "t0": d.t0, "t1": d.t1}).fetchall()
    for r in rows:
        d._seen(r["q"])
    return {r["tag_num"]: r for r in rows}


def device_checks(d: Data, codes: list[str]) -> dict[str, dict]:
    """Calibration and open data-quality issues per device code."""
    today = datetime.now(IST).date()
    out = {}
    for r in d.conn.execute(
            """select dv.code, (select max(valid_to) from wg.calibration c where c.device_id = dv.id) cal_to,
                      (select string_agg(distinct state, ', ') from wg.calibration c where c.device_id = dv.id) cal_state,
                      (select count(*) from wg.quality_issue q where q.status <> 'resolved' and (q.device_id = dv.id
                         or q.tag_id in (select id from wg.tag where device_id = dv.id))) issues,
                      (select string_agg(distinct r.name, '; ') from wg.quality_issue q join wg.quality_rule r on r.code = q.rule_code
                       where q.status <> 'resolved' and (q.device_id = dv.id
                         or q.tag_id in (select id from wg.tag where device_id = dv.id))) issue_names
               from wg.device dv where dv.code = any(%s)""", (codes,)).fetchall():
        cal = (NOT_RECORDED if r["cal_to"] is None else
               f"{'Expired' if r['cal_to'] < today else 'Valid to'} {_fmt_day(r['cal_to'])} ({r['cal_state']})")
        out[r["code"]] = {"cal": cal, "issues": r["issues"], "issue_names": r["issue_names"] or ""}
    return out


INSTRUMENT_COLS = [col("inst", "Instrument"), col("id", "Device · signal"), col("ok", "Valid readings", num=True),
                   col("demo", "Demonstration readings", num=True), col("rej", "Rejected", num=True),
                   col("last", "Last valid reading (IST)"), col("open", "Opening totaliser", "m³", True),
                   col("close", "Closing totaliser", "m³", True), col("diff", "Difference", "m³", True),
                   col("avg", "Avg", num=True), col("min", "Min", num=True), col("max", "Max", num=True),
                   col("unit", "Unit"), col("cal", "Calibration"), col("issues", "Open data issues", num=True),
                   col("status", "Status"), col("reason", "Suspected reason")]


def instrument_rows(d: Data, items: list[tuple[str, str, str, str | None]]) -> list[dict]:
    """items: (label, site, main signal code, totaliser code or None). One row per instrument."""
    tags = {}
    for label, site, code, tot in items:
        tags[(label, "main")] = d.tag(site, code)
        tags[(label, "tot")] = d.tag(site, tot) if tot else None
    stats = tag_stats(d, [t["num"] for t in tags.values() if t])
    checks = device_checks(d, sorted({t["device"] for t in tags.values() if t}))
    rows = []
    for label, site, code, tot in items:
        t, tt = tags[(label, "main")], tags[(label, "tot")]
        if not t:
            rows.append({"inst": label, "id": f"{site} · {code}", "status": "No data", "reason": "Signal not mapped",
                         "cal": NOT_RECORDED})
            continue
        st = stats.get(t["num"], {})
        ts_ = stats.get(tt["num"], {}) if tt else {}
        chk = checks.get(t["device"], {})
        n_ok, n_demo, n_real = st.get("n_ok") or 0, st.get("n_demo") or 0, st.get("n_real") or 0
        zero = n_ok and (st.get("max_v") or 0) == 0
        if n_real == 0 and n_demo:
            status = "Demonstration"
            reason = "Only demonstration readings: real meter data not integrated from Mirrant"
        elif not n_ok:
            status, reason = "No data", "No valid reading: check instrument, channel, power and communication"
        elif zero and t["quantity"] in ("flow_rate", "volume"):
            status = "Suspected fault"
            reason = "Reads zero throughout: verify real zero, meter, mapping or absent data (verification pending)"
        else:
            status = data_status(1, 1, 0, st.get("last_ok"), d.data_end)
            reason = chk.get("issue_names") or ""
        o, c_ = ts_.get("first_v"), ts_.get("last_v")
        rows.append({"inst": label, "id": f"{t['device']} · {code}", "ok": n_ok, "demo": n_demo, "rej": st.get("n_rej") or 0,
                     "last": _ist(st.get("last_ok")) or "None in period", "open": _r(o), "close": _r(c_),
                     "diff": _r(c_ - o) if o is not None and c_ is not None and c_ >= o else None,
                     "avg": _r(st.get("avg_v"), 2), "min": _r(st.get("min_v"), 2), "max": _r(st.get("max_v"), 2),
                     "unit": t["unit"] or "", "cal": chk.get("cal", NOT_RECORDED), "issues": chk.get("issues", 0),
                     "status": status, "reason": reason})
    return rows


REFERENCE_COLS = [col("item", "Item"), col("value", "Value"), col("source", "Source / basis")]


@report(19, 3, "Raw Water Intake Quantity Report", "Quantity of water drawn at the intake")
def r_intake_qty(d: Data, p: dict) -> dict:
    from . import report_library_ext as ext   # noqa: PLC0415
    exp = expected_days(d)
    iv = intake_volume(d)
    rec = wtp_receipt(d)
    sump = _level_daily(d, "INTAKE", "INTAKE_SUMP_LEVEL")
    st = ext.stations(d).get("INTAKE", {"days": []})
    st_day = {date.fromisoformat(x["day"]): x for x in st["days"]}
    inst = instrument_rows(d, [
        ("Intake flow meter 1", "INTAKE", "FM1_FLOW_RATE", "FM1_TOTALIZER"),
        ("Intake flow meter 2", "INTAKE", "FM2_FLOW_RATE", "FM2_TOTALIZER"),
        ("Intake sump level", "INTAKE", "INTAKE_SUMP_LEVEL", None),
    ] + [(f"WTP raw water inlet meter {i + 1}", "WTP-BALAPPAKONA", t["code"], None)
         for i, t in enumerate(sorted((t for t in d.tags() if t["device"] in ("DEV-MA262FM_AM2", "DEV-MA262FM_AM3")
                                       and t["code"] == "FLOW_RATE"), key=lambda t: t["device"]))])
    # the inlet meters share the FLOW_RATE code: label them by device
    inlet_tags = sorted((t for t in d.tags() if t["device"] in ("DEV-MA262FM_AM2", "DEV-MA262FM_AM3")
                         and t["code"] == "FLOW_RATE"), key=lambda t: t["device"])
    if inlet_tags:
        stats = tag_stats(d, [t["num"] for t in inlet_tags])
        checks = device_checks(d, [t["device"] for t in inlet_tags])
        inst = [r for r in inst if not r["inst"].startswith("WTP raw water inlet")]
        for i, t in enumerate(inlet_tags):
            s_ = stats.get(t["num"], {})
            n_ok, n_real, n_demo = s_.get("n_ok") or 0, s_.get("n_real") or 0, s_.get("n_demo") or 0
            zero = n_ok and (s_.get("max_v") or 0) == 0
            status, reason = (("Demonstration", "Only demonstration readings: real data not integrated") if not n_real and n_demo
                              else ("No data", "No valid reading in the period") if not n_ok
                              else ("Suspected fault", "Reads zero throughout: suspected meter or data anomaly, "
                                    "verification pending") if zero
                              else (data_status(1, 1, 0, s_.get("last_ok"), d.data_end),
                                    checks.get(t["device"], {}).get("issue_names", "")))
            inst.append({"inst": f"WTP raw water inlet meter {i + 1}", "id": f"{t['device']} · FLOW_RATE", "ok": n_ok,
                         "demo": n_demo, "rej": s_.get("n_rej") or 0, "last": _ist(s_.get("last_ok")) or "None in period",
                         "avg": _r(s_.get("avg_v"), 2), "min": _r(s_.get("min_v"), 2), "max": _r(s_.get("max_v"), 2),
                         "unit": t["unit"] or "", "cal": checks.get(t["device"], {}).get("cal", NOT_RECORDED),
                         "issues": checks.get(t["device"], {}).get("issues", 0), "status": status, "reason": reason})
    intake_demo = any(r["status"] == "Demonstration" for r in inst if r["inst"].startswith("Intake flow"))
    rows = []
    for day in d.days:
        x = st_day.get(day)
        hrs = total(pr["hours"] for pr in x["pumps"]) if x and x["pumps"] else None
        kwh = x["energy_kwh"]["value"] if x and x["energy_kwh"] else None
        a = iv[day]["total"] if day in iv else None
        b = rec[day]["m3"] if day in rec else None
        rows.append({"day": _fmt_day(day), "fm1": _r(iv[day]["fm1"]) if day in iv else None,
                     "fm2": _r(iv[day]["fm2"]) if day in iv else None, "total": _r(a),
                     "ml": _r(a / 1000, 3) if a is not None else None,
                     "sump": _r(sump[day]["mean"], 2) if day in sump else None, "hours": _r(hrs, 1), "kwh": _r(kwh),
                     "receipt": _r(b), "diff": _r(a - b) if a is not None and b else None,
                     "status": ("No data" if a is None else "Demonstration" if intake_demo else
                                "Measured zero" if a == 0 else "Valid readings") if day in exp else "No data"})
    vals = [r["total"] for r in rows if r["total"] is not None]
    rec_vals = [r["receipt"] for r in rows if r["receipt"] is not None]
    site = d.conn.execute(
        """select extensions.st_y(location::extensions.geometry) lat, extensions.st_x(location::extensions.geometry) lon,
                  location_source from wg.site where code = 'INTAKE'""").fetchone()
    ref = [
        {"item": "Raw water source name and ID", "value": NOT_RECORDED, "source": "RWS&S scheme records"},
        {"item": "Intake location", "value": f"{site['lat']:.5f}, {site['lon']:.5f}" if site and site["lat"] else NOT_RECORDED,
         "source": f"site register ({site['location_source'] or 'unknown'})" if site else ""},
        {"item": "Source reservoir level", "value": "Not integrated", "source": "irrigation department"},
        {"item": "Intake design capacity", "value": NOT_RECORDED, "source": "intake design records"},
        {"item": "Approved abstraction quantity", "value": NOT_RECORDED, "source": "water allocation order"},
        {"item": "Required intake quantity", "value": NOT_RECORDED,
         "source": "37 MLD is the WTP plant design capacity, not a confirmed intake capacity or requirement"},
        {"item": "Power availability and outages", "value": "Not metered", "source": "feeder / panel signals not integrated"},
        {"item": "Pipeline travel time / storage adjustment", "value": NOT_RECORDED,
         "source": "intake and WTP receipt are compared day by day without a lag adjustment"},
    ]
    excs = []
    tickets = open_tickets(d)
    if not vals:
        excs.append(exception("Critical", "Intake monitoring coverage failure", "Intake flow meters 1 and 2",
                              f"0 of {len(exp)} day(s) with valid intake readings" +
                              (": only demonstration readings exist" if intake_demo else ""),
                              "Verify source data, field instruments, meter channels, timestamps, mapping, integration and "
                              "communication. Do not infer zero intake or a confirmed fault from missing data.",
                              "O&M engineer / Mirrant integration", tickets.get("INTAKE")))
    for r in inst:
        if r["status"] == "Suspected fault":
            excs.append(exception("High", "Suspected meter or data anomaly - verification pending", r["inst"], r["reason"],
                                  "Check whether the zero is real (no flow), a meter fault, a mapping error or absent data",
                                  "Instrumentation engineer", tickets.get("WTP-BALAPPAKONA")))
        elif r["status"] == "Demonstration" and vals:
            excs.append(exception("High", "Real data not integrated", r["inst"], r["reason"],
                                  "Map the real Mirrant signal for this instrument", "Mirrant integration"))
        if str(r.get("cal", "")).startswith("Expired"):
            excs.append(exception("Medium", "Calibration expired", r["inst"], r["cal"], "Recalibrate and upload the certificate",
                                  "Instrumentation engineer"))
    zero_receipt = rec_vals and max(rec_vals) == 0
    return {"kpis": [kpi("Valid intake reading days", f"{len(vals)} / {len(exp)}", None,
                         "real intake flow readings" if vals else "no real intake flow readings",
                         "good" if len(vals) == len(exp) else "bad" if not vals else "warn"),
                     kpi("Raw water quantity", total(vals) if vals else "Unavailable", "m³" if vals else None,
                         f"{len(vals)} day(s) with intake meter evidence" if vals else "no intake meter evidence",
                         "neutral" if vals else "bad"),
                     kpi("WTP inlet volume", "Zero recorded" if zero_receipt else total(rec_vals) if rec_vals else "No data",
                         "m³" if rec_vals and not zero_receipt else None,
                         "unresolved: verify meter, mapping or data" if zero_receipt else
                         f"{len(rec_vals)} day(s) with readings" if rec_vals else "no WTP inlet readings",
                         "warn" if zero_receipt or not rec_vals else "neutral"),
                     kpi("WTP plant design capacity", "37 MLD", None,
                         "37,000 m³/day plant capacity, not confirmed intake capacity")],
            "chart": chart("stacked", "day", [("fm1", "Intake flow meter 1"), ("fm2", "Intake flow meter 2")], rows, "m³",
                           "Raw water drawn per day"),
            "tables": [table("Raw water drawn at the intake (daily volume)", [
                col("day", "Day"), col("fm1", "Flow meter 1", "m³", True), col("fm2", "Flow meter 2", "m³", True),
                col("total", "Total", "m³", True), col("ml", "Total", "ML", True),
                col("sump", "Intake sump avg", "m", True), col("hours", "Intake pump hours", "h", True),
                col("kwh", "Intake energy", "kWh", True), col("receipt", "WTP raw water receipt", "m³", True),
                col("diff", "Intake − WTP receipt", "m³", True), col("status", "Status")], rows,
                "'–' means no valid reading: unavailable readings are never shown as zero."),
                       table("Meter and instrument status", INSTRUMENT_COLS, inst),
                       table("Source and reference data", REFERENCE_COLS, ref),
                       exceptions_table(excs)],
            "reliability": [{"item": "Valid intake reading days", "value": f"{len(vals)} of {len(exp)}",
                             "status": "Complete" if len(vals) == len(exp) else "No data" if not vals else "Partial data"}],
            "notes": ["Daily volumes are in m³ and ML (megalitres); MLD (megalitres per day) is used only for capacity.",
                      "Intake volume per day is the highest reading of the meters' 'today volume' counters, which restart "
                      "at midnight. Midnight-reset behaviour, counter rollover and complete reporting intervals are not "
                      "yet verified, so daily counter values are provisional.",
                      "Intake and WTP receipt are compared only on days when both have readings; the difference is not a "
                      "loss figure until both meters are verified and travel time / storage is accounted for.",
                      "Missing data is not treated as zero intake or as a confirmed equipment fault."]}


def _level_daily(d: Data, site: str, code: str, device: str | None = None) -> dict[date, dict]:
    t = next((t for t in d.tags() if t["site"] == site and t["code"] == code and (device is None or t["device"] == device)), None)
    if not t:
        return {}
    return d.daily([t["num"]], "avg").get(t["num"], {})


@report(20, 3, "Surface Water Source Availability Report", "Monitor available source water using validated observations",
        status="partial", needs="Source reservoir / dam level from the irrigation department")
def r_source(d: Data, p: dict) -> dict:
    sump = _level_daily(d, "INTAKE", "INTAKE_SUMP_LEVEL")
    raw = _level_daily(d, "WTP-BALAPPAKONA", "LEVEL", "DEV-MA262FM_AM1")
    iv = intake_volume(d)
    rows = []
    for day in d.days:
        s, r = sump.get(day), raw.get(day)
        rows.append({"day": _fmt_day(day), "smin": _r(s["lo"], 2) if s else None, "savg": _r(s["mean"], 2) if s else None,
                     "smax": _r(s["hi"], 2) if s else None, "raw": _r(r["mean"], 2) if r else None,
                     "drawn": _r(iv[day]["total"]) if day in iv else None})
    avgs = [r["savg"] for r in rows if r["savg"] is not None]
    trend = _r(avgs[-1] - avgs[0], 2) if len(avgs) >= 2 else None
    return {"kpis": [kpi("Avg intake sump level", _r(sum(avgs) / len(avgs), 2) if avgs else None, "m",
                         None if avgs else "No real intake level readings", "neutral" if avgs else "warn"),
                     kpi("Change over period", trend, "m", "last day avg − first day avg",
                         "bad" if trend is not None and trend < 0 else "neutral"),
                     kpi("Lowest level", min((r["smin"] for r in rows if r["smin"] is not None), default=None), "m")],
            "chart": chart("line", "day", [("savg", "Intake sump avg (m)"), ("smin", "Intake sump min (m)")], rows, "m",
                           "Source availability at the intake"),
            "tables": [table("Source water availability", [col("day", "Day"), col("smin", "Intake sump min", "m", True),
                                                           col("savg", "Intake sump avg", "m", True),
                                                           col("smax", "Intake sump max", "m", True),
                                                           col("raw", "Raw water analyser level", "m", True),
                                                           col("drawn", "Water drawn", "m³", True)], rows)],
            "notes": ["The intake sump level is used as the available-source indicator. The source reservoir level is "
                      "not integrated yet; once it is, this report shows storage and days of supply remaining."]}


@report(21, 3, "Intake Well & Sump Level Report", "Track water levels at intake locations")
def r_intake_level(d: Data, p: dict) -> dict:
    t = d.tag("INTAKE", "INTAKE_SUMP_LEVEL")
    lv = _level_daily(d, "INTAKE", "INTAKE_SUMP_LEVEL")
    rows = []
    for day in d.days:
        x = lv.get(day)
        rows.append({"day": _fmt_day(day), "min": _r(x["lo"], 2) if x else None, "avg": _r(x["mean"], 2) if x else None,
                     "max": _r(x["hi"], 2) if x else None, "range": _r(x["hi"] - x["lo"], 2) if x else None,
                     "n": x["n"] if x else 0})
    have = [r for r in rows if r["n"]]
    rmax = t["range_max"] if t else None
    return {"kpis": [kpi("Lowest", min((r["min"] for r in have), default=None), "m", None, "neutral" if have else "warn"),
                     kpi("Highest", max((r["max"] for r in have), default=None), "m"),
                     kpi("Days with readings", len(have), f"of {len(rows)}"),
                     kpi("Sensor range", rmax, "m", "expected maximum")],
            "chart": chart("line", "day", [("max", "Max (m)"), ("avg", "Avg (m)"), ("min", "Min (m)")], rows, "m",
                           "Intake sump level"),
            "tables": [table("Intake well / sump level", [col("day", "Day"), col("min", "Min", "m", True),
                                                          col("avg", "Avg", "m", True), col("max", "Max", "m", True),
                                                          col("range", "Daily swing", "m", True),
                                                          col("n", "Readings", num=True)], rows,
                             None if have else "No real intake level readings in this period.")],
            "notes": ["A daily swing near zero with readings present means the sensor may be stuck."]}


def _status_runs(points: list[tuple[datetime, float]], t1: datetime) -> dict[date, dict]:
    """Starts and running hours per IST day from a pump ON/OFF status (change-only)."""
    out: dict[date, dict] = defaultdict(lambda: {"starts": 0, "secs": 0.0})
    for i, (t, v) in enumerate(points):
        nxt = points[i + 1][0] if i + 1 < len(points) else t1
        if v >= 0.5:
            if i == 0 or points[i - 1][1] < 0.5:
                out[t.astimezone(IST).date()]["starts"] += 1
            cur = t
            while cur < nxt:  # split the ON period across IST midnights
                midnight = datetime.combine(cur.astimezone(IST).date() + timedelta(days=1), time(0), IST)
                seg_end = min(nxt, midnight)
                out[cur.astimezone(IST).date()]["secs"] += (seg_end - cur).total_seconds()
                cur = seg_end
    return out


@report(22, 3, "Intake Pump Performance Report", "Monitor intake pumping operations")
def r_intake_pumps(d: Data, p: dict) -> dict:
    site = "INTAKE"
    pumps = sorted({t["code"].split("_")[0] for t in d.tags() if t["site"] == site and t["code"].startswith("P")
                    and t["code"].endswith("_STATUS")})
    hours = counter_daily(d, site, [f"{x}_TODAY_RUN_HOURS" for x in pumps])
    status_t = {x: d.tag(site, f"{x}_STATUS") for x in pumps}
    status = d.points([t["num"] for t in status_t.values() if t])
    press_t = {x: d.tag(site, f"{x}_PRESSURE") for x in pumps}
    press = {}
    nums = [t["num"] for t in press_t.values() if t]
    if nums:
        for r in d.conn.execute(
                """select tag_num, (ts at time zone 'Asia/Kolkata')::date d, avg(value) v, bit_or(quality) q
                   from wg.observation where tag_num = any(%s) and ts >= %s and ts < %s and quality & %s = 0 and value > 0
                   group by 1, 2""", (nums, d.t0, d.t1, d.bad)).fetchall():
            d._seen(r["q"])
            press[(r["tag_num"], r["d"])] = r["v"]
    energy_codes = sorted(t["code"] for t in d.tags() if t["site"] == site and t["code"].endswith("_DAILY_KWH"))
    energy = counter_daily(d, site, energy_codes)
    iv = intake_volume(d)
    rows, summary = [], []
    for x in pumps:
        runs = _status_runs(status.get(status_t[x]["num"], []), d.t1) if status_t[x] else {}
        tot_h, tot_s = [], 0
        for day in d.days:
            h = hours.get(f"{x}_TODAY_RUN_HOURS", {}).get(day)
            if h is None and day in runs:
                h = runs[day]["secs"] / 3600
            s = runs[day]["starts"] if day in runs else None
            pr = press.get((press_t[x]["num"], day)) if press_t[x] else None
            if h is None and s is None and pr is None:
                continue
            rows.append({"day": _fmt_day(day), "pump": x, "hours": _r(h, 2), "starts": s, "pressure": _r(pr, 2),
                         "util": pct(h, 24) if h is not None else None})
            if h is not None:
                tot_h.append(h)
            tot_s += s or 0
        summary.append({"pump": x, "hours": total(tot_h), "avg": _r(sum(tot_h) / len(tot_h), 2) if tot_h else None,
                        "starts": tot_s, "days": len(tot_h)})
    e_rows = []
    for day in d.days:
        vals = {c: energy.get(c, {}).get(day) for c in energy_codes}
        kwh = total(vals.values())
        vol = iv.get(day, {}).get("total")
        if kwh is None and vol is None:
            continue
        e_rows.append({"day": _fmt_day(day), **{c: _r(v) for c, v in vals.items()}, "kwh": kwh, "m3": _r(vol),
                       "spec": _r(kwh / vol, 3) if kwh and vol else None})
    e_tot, v_tot = total(r["kwh"] for r in e_rows), total(r["m3"] for r in e_rows if r["kwh"] is not None)
    return {"kpis": [kpi("Pump-hours", total(s["hours"] for s in summary), "h", f"{len(pumps)} intake pumps",
                         "neutral" if rows else "warn"),
                     kpi("Pump starts", sum(s["starts"] for s in summary)),
                     kpi("Energy", e_tot, "kWh"),
                     kpi("Specific energy", _r(e_tot / v_tot, 3) if e_tot and v_tot else None, "kWh/m³")],
            "chart": chart("bar", "pump", [("hours", "Run hours"), ("starts", "Starts")], summary, None,
                           "Run hours and starts per pump"),
            "tables": [table("Pump summary", [col("pump", "Pump"), col("hours", "Run hours", "h", True),
                                              col("avg", "Avg / day", "h", True), col("starts", "Starts", num=True),
                                              col("days", "Days", num=True)], summary),
                       table("Pump by day", [col("day", "Day"), col("pump", "Pump"), col("hours", "Run hours", "h", True),
                                             col("util", "Utilisation", "%", True), col("starts", "Starts", num=True),
                                             col("pressure", "Avg discharge pressure (running)", "bar", True)], rows,
                             None if rows else "No real intake pump readings in this period."),
                       table("Energy", [col("day", "Day")] + [col(c, c.replace("_DAILY_KWH", " kWh"), "kWh", True)
                                                              for c in energy_codes] +
                             [col("kwh", "Total", "kWh", True), col("m3", "Water drawn", "m³", True),
                              col("spec", "Specific energy", "kWh/m³", True)], e_rows)],
            "notes": ["Run hours come from the pumps' daily run-hour counters, or from the ON/OFF status when the counter "
                      "is missing. Starts are counted from OFF→ON changes of the status.",
                      "Energy meters are listed as metered (EM1..EM3); their mapping to pumps is not confirmed."]}


@report(23, 3, "Raw Water Transmission Performance Report", "Compare intake discharge and WTP receipt")
def r_transmission(d: Data, p: dict) -> dict:
    iv, rec = intake_volume(d), wtp_receipt(d)
    rows = []
    for day in d.days:
        a = iv.get(day, {}).get("total")
        b = rec.get(day, {}).get("m3")
        if a is None and b is None:
            continue
        if a is None or b is None:
            verdict = "Intake reading missing" if a is None else "WTP inlet reading missing"
            diff = None
        elif a > 0 and b <= 0:
            verdict, diff = "Suspected meter or data anomaly - verification pending", None
        else:
            diff = a - b
            verdict = (f"Within {METER_TOLERANCE_PCT:g} % tolerance" if a and abs(diff) <= METER_TOLERANCE_PCT / 100 * a
                       else ("Difference: investigate" if diff > 0 else "Gain (meter mismatch)"))
        rows.append({"day": _fmt_day(day), "intake": _r(a), "receipt": _r(b), "diff": _r(diff),
                     "pct": pct(diff, a) if diff is not None and a else None, "verdict": verdict,
                     "method": rec.get(day, {}).get("method", "")})
    measured = [r for r in rows if r["diff"] is not None]
    return {"kpis": [kpi("Days compared", len(measured), f"of {len(rows)} with any reading", None,
                         "good" if measured else "warn"),
                     kpi("Transmission difference", total(r["diff"] for r in measured), "m³"),
                     kpi("Average difference", _r(sum(r["pct"] for r in measured if r["pct"] is not None) / len(measured), 1)
                         if measured else None, "%")],
            "chart": chart("bar", "day", [("intake", "Intake discharge (m³)"), ("receipt", "WTP receipt (m³)")], rows, "m³",
                           "Intake discharge vs WTP receipt"),
            "tables": [table("Transmission balance", [col("day", "Day"), col("intake", "Intake discharge", "m³", True),
                                                      col("receipt", "Received at WTP", "m³", True),
                                                      col("diff", "Difference", "m³", True), col("pct", "Difference", "%", True),
                                                      col("verdict", "Verdict"), col("method", "WTP receipt method")], rows,
                             None if rows else "No intake or WTP inlet readings in this period.")],
            "notes": [f"Difference = intake discharge − WTP receipt. The {METER_TOLERANCE_PCT:g} % meter tolerance is "
                      "provisional and must be approved by engineering.",
                      "A WTP inlet meter that reads zero while the intake pumps water is a suspected meter or data anomaly "
                      "(verification pending), not a loss and not a confirmed fault.",
                      "Water losses cannot be established without verified intake and receipt meters, storage changes "
                      "and pipeline travel time."]}


@report(24, 3, "Raw Water Availability & Demand Report", "Compare source availability against treatment requirements")
def r_availability(d: Data, p: dict) -> dict:
    iv, prod = intake_volume(d), wtp_production(d)
    sump = _level_daily(d, "INTAKE", "INTAKE_SUMP_LEVEL")
    rows = []
    for day in d.days:
        a = iv.get(day, {}).get("total")
        need = prod.get(day)
        if a is None and need is None:
            continue
        rows.append({"day": _fmt_day(day), "available": _r(a), "demand": _r(need), "design": WTP_DESIGN_M3_PER_DAY,
                     "cover": pct(a, need) if a is not None and need else None,
                     "util": pct(need, WTP_DESIGN_M3_PER_DAY) if need is not None else None,
                     "sump": _r(sump[day]["mean"], 2) if day in sump else None,
                     "status": ("No demand reading" if need is None else "No intake reading" if a is None else
                                "Sufficient" if a >= need else "Short")})
    short = sum(1 for r in rows if r["status"] == "Short")
    covers = [r["cover"] for r in rows if r["cover"] is not None]
    return {"kpis": [kpi("Avg supply cover", _r(sum(covers) / len(covers)) if covers else None, "%",
                         "raw water drawn ÷ treated water produced", "neutral" if covers else "warn"),
                     kpi("Days short", short, f"of {len(rows)}", None, "bad" if short else "good"),
                     kpi("WTP plant design capacity", WTP_DESIGN_M3_PER_DAY, "m³/day", "37 MLD plant capacity, not intake")],
            "chart": chart("bar", "day", [("available", "Raw water drawn (m³)"), ("demand", "Treated water produced (m³)")],
                           rows, "m³", "Raw water availability vs treatment demand"),
            "tables": [table("Availability and demand", [col("day", "Day"), col("available", "Raw water drawn", "m³", True),
                                                         col("demand", "Treatment demand", "m³", True),
                                                         col("cover", "Cover", "%", True),
                                                         col("util", "Of design capacity", "%", True),
                                                         col("sump", "Intake sump avg", "m", True),
                                                         col("status", "Status")], rows,
                             None if rows else "No intake or WTP readings in this period.")],
            "notes": ["Treatment demand is taken as the treated (clear) water the WTP produced that day; process losses "
                      "(backwash, sludge) are not metered yet. 37 MLD is the WTP plant design capacity, not a confirmed intake "
                      "capacity."]}


# ================================================================================================ 4. Water Treatment Plant

WTP_SITE = "WTP-BALAPPAKONA"
RAW_ANALYSER, CLEAR_ANALYSER = "DEV-MA262FM_AM1", "DEV-MA262FM_D1"
WTP_PUMPS = (1, 2, 3, 4, 5)       # clear water pump house pumps
WTP_ENERGY_METERS = (1, 2, 3, 4, 5)
INLET_DEVICES = ("DEV-MA262FM_AM2", "DEV-MA262FM_AM3")   # raw water inlet flowmeters 1 and 2


def _loss_tolerance() -> float:
    """Receipt vs production difference treated as meter tolerance (%). Set WTP_METER_TOLERANCE_PCT; engineering must approve it."""
    return get_settings().wtp_meter_tolerance_pct


def _wtp_sample_days(d: Data) -> set[date]:
    """Days whose WTP inlet or outlet reading is sample (demonstration) data. Empty unless sample data was allowed in the run."""
    prod = d.tag(WTP_SITE, "FM1_TODAY_VOLUME")
    nums = [t["num"] for t in d.tags() if (prod and t["num"] == prod["num"])
            or (t["device"] in INLET_DEVICES and t["code"] in ("DAILY_VOLUME", "FLOW_RATE"))]
    return {day for byday in d.daily(nums, "max").values() for day, r in byday.items() if r["q"] and r["q"] & SAMPLE}


def _plant_name(d: Data) -> str:
    return d.site_names().get(WTP_SITE, "Water Treatment Plant")


def _levels(d: Data, code: str) -> dict[date, dict]:
    t = d.tag(WTP_SITE, code)
    return d.daily([t["num"]], "avg").get(t["num"], {}) if t else {}


def _real_production(d: Data) -> dict[date, float]:
    """Treated water per day with demonstration (sample) days removed, for calculations that must use real readings only."""
    demo = _wtp_sample_days(d)
    return {day: v for day, v in wtp_production(d).items() if day not in demo}


@report(25, 4, "WTP Production & Capacity Utilisation Report", "Raw water received, treated water produced and plant loading")
def r_wtp_production(d: Data, p: dict) -> dict:
    rec, prod = wtp_receipt(d), wtp_production(d)
    demo_days = _wtp_sample_days(d)
    tol = _loss_tolerance()
    rows, real, demo = [], [], []     # real / demo: unrounded treated-water volumes
    for day in d.days:
        a, b = rec.get(day, {}).get("m3"), prod.get(day)
        if a is None and b is None:
            continue
        is_demo = day in demo_days
        if b is not None:
            (demo if is_demo else real).append(b)
        diff = a - b if a is not None and b is not None and a > 0 else None
        rows.append({"day": _fmt_day(day), "data": "Demonstration" if is_demo else "Real", "raw": _r(a), "treated": _r(b),
                     "util": pct(b, WTP_DESIGN_M3_PER_DAY), "diff": _r(diff), "diff_pct": pct(diff, a),
                     "status": ("Treated water reading missing" if b is None else "Raw water reading missing" if a is None else
                                "Suspected meter or data anomaly - verification pending" if a <= 0 else
                                "Within tolerance" if abs(diff) <= tol / 100 * a else
                                "Process loss (backwash, sludge, meter error)" if diff > 0 else "Treated exceeds raw: meter mismatch")})
    peak = max((r for r in rows if r["treated"] is not None and r["data"] == "Real"), key=lambda r: r["treated"], default=None)
    loading = pct(sum(real), WTP_DESIGN_M3_PER_DAY * len(real)) if real else None
    kpis = [kpi("Treated water produced", total(real) if real else "Unavailable", "m³" if real else None,
                f"{len(real)} day(s) with a real reading" if real else "no real treated-water readings", "good" if real else "warn"),
            kpi("Average per day", _r(sum(real) / len(real), 0) if real else None, "m³", "real readings only"),
            kpi("Average plant loading", loading, "%", "of 37 MLD design capacity; real readings only"),
            kpi("Peak day", peak["treated"] if peak else None, "m³", peak["day"] if peak else None)]
    if demo:
        kpis.append(kpi("Demonstration production", total(demo), "m³", f"{len(demo)} day(s); excluded from the figures above", "warn"))
    notes = ["Raw water = the two raw water inlet flowmeters at the WTP. Treated water = the highest reading of the "
             "clear water outlet meter's daily counter.",
             f"Difference = raw − treated. Within {tol:g} % is treated as meter tolerance. This is a provisional, configurable value "
             "(WTP_METER_TOLERANCE_PCT) that engineering must approve. Backwash and sludge water are not metered, so a loss cannot be "
             "split between process use and meter error, and no water loss is established without reliable raw inlet and outlet "
             "readings, storage change and process use.",
             "Design capacity is 37 MLD (37,000 m³/day). Plant loading = real treated water ÷ (37,000 m³/day × days with a real reading). "
             "Totals and loading are calculated from unrounded readings; figures are rounded only for display.",
             "A raw inlet meter reading of zero is flagged for verification. It is not treated as a confirmed meter fault."]
    if demo:
        notes.insert(0, "Rows marked Demonstration are sample readings. They are left out of the totals, averages and loading, "
                        "and must not be used for official or operational decisions.")
    return {"kpis": kpis,
            "chart": chart("bar", "day", [("raw", "Raw water received (m³)"), ("treated", "Treated water produced (m³)")],
                           rows, "m³", "Raw water received vs treated water produced" + (" (includes demonstration values)" if demo else "")),
            "tables": [table("Daily production", [col("day", "Day"), col("data", "Data"), col("raw", "Raw water received", "m³", True),
                                                  col("treated", "Treated water produced", "m³", True),
                                                  col("util", "Of design capacity", "%", True), col("diff", "Difference", "m³", True),
                                                  col("diff_pct", "Difference", "%", True), col("status", "Status")], rows,
                             None if rows else "No WTP inlet or outlet readings in this period.")],
            "notes": notes}


@report(26, 4, "Raw vs Treated Water Quality Report", "Treatment efficiency: turbidity removal and pH before and after treatment")
def r_wtp_quality(d: Data, p: dict) -> dict:
    rt, ct = quality_daily(d, RAW_ANALYSER, "TURBIDITY"), quality_daily(d, CLEAR_ANALYSER, "TURBIDITY")
    rp, cp = quality_daily(d, RAW_ANALYSER, "PH"), quality_daily(d, CLEAR_ANALYSER, "PH")
    rows = []
    for day in d.days:
        if not any(day in x for x in (rt, ct, rp, cp)):
            continue
        raw, clr = rt.get(day), ct.get(day)
        raw_m, clr_m = (float(raw["mean"]) if raw else None), (float(clr["mean"]) if clr else None)
        meaningful = raw_m is not None and raw_m > BIS_TURBIDITY_ACCEPTABLE and clr_m is not None
        rows.append({"day": _fmt_day(day), "raw_ntu": _r(raw_m, 2), "treated_ntu": _r(clr_m, 2),
                     "treated_max": _r(float(clr["hi"]), 2) if clr else None,
                     "removal": _r(max(0.0, (1 - clr_m / raw_m) * 100)) if meaningful else None,
                     "turb_ok": None if not clr else ("Yes" if not clr["outside"] else f"No ({clr['outside']} readings)"),
                     "raw_ph": _r(float(rp[day]["mean"]), 2) if day in rp else None,
                     "treated_ph": _r(float(cp[day]["mean"]), 2) if day in cp else None,
                     "ph_ok": None if day not in cp else ("Yes" if not cp[day]["outside"] else f"No ({cp[day]['outside']} readings)"),
                     "note": ("Raw water already clear: removal not meaningful" if raw_m is not None and not meaningful and clr_m is not None
                              else None)})
    rem = [r["removal"] for r in rows if r["removal"] is not None]
    t_days = [r for r in rows if r["turb_ok"]]
    p_days = [r for r in rows if r["ph_ok"]]
    return {"kpis": [kpi("Average turbidity removal", _r(sum(rem) / len(rem)) if rem else None, "%",
                         f"{len(rem)} days with turbid raw water", "good" if rem else "warn"),
                     kpi("Treated turbidity within limit", f"{sum(r['turb_ok'] == 'Yes' for r in t_days)} / {len(t_days)}", "days",
                         "all readings ≤ 1 NTU", "good" if t_days and all(r["turb_ok"] == "Yes" for r in t_days) else "warn"),
                     kpi("Treated pH within limit", f"{sum(r['ph_ok'] == 'Yes' for r in p_days)} / {len(p_days)}", "days",
                         "6.5 to 8.5", "good" if p_days and all(r["ph_ok"] == "Yes" for r in p_days) else "warn")],
            "chart": chart("line", "day", [("raw_ntu", "Raw turbidity (NTU)"), ("treated_ntu", "Treated turbidity (NTU)")], rows, "NTU",
                           "Raw vs treated turbidity (daily average)"),
            "tables": [table("Daily quality before and after treatment",
                             [col("day", "Day"), col("raw_ntu", "Raw turbidity", "NTU", True), col("treated_ntu", "Treated turbidity", "NTU", True),
                              col("treated_max", "Treated max", "NTU", True), col("removal", "Removal", "%", True),
                              col("turb_ok", "Treated ≤ 1 NTU"), col("raw_ph", "Raw pH", None, True),
                              col("treated_ph", "Treated pH", None, True), col("ph_ok", "pH 6.5-8.5"), col("note", "Note")], rows,
                             None if rows else "No raw or clear water analyser readings in this period.")],
            "notes": ["Raw water comes from the raw water analyser and treated water from the clear water analyser. Daily values are "
                      "averages of the good readings; limits are from IS 10500:2012 (turbidity 1 NTU acceptable, pH 6.5 to 8.5).",
                      "Removal = 1 − treated ÷ raw, shown only when the raw water average is above 1 NTU. The two analysers sample "
                      "at different points, so treat removal as an indicator, not a lab result."]}


@report(27, 4, "Clear Water Chlorine Residual Report", "Residual chlorine leaving the treatment plant")
def r_wtp_chlorine(d: Data, p: dict) -> dict:
    cl = quality_daily(d, CLEAR_ANALYSER, "CHLORINE")
    rows = []
    for day in d.days:
        r = cl.get(day)
        if not r:
            continue
        bad, low = int(r.get("implausible") or 0), int(r.get("outside") or 0)
        ok = int(r["n"]) - bad
        rows.append({"day": _fmt_day(day), "n": int(r["n"]), "min": _r(r.get("plo"), 2), "avg": _r(r.get("pavg"), 2),
                     "max": _r(r.get("phi"), 2), "low": low, "implausible": bad,
                     "verdict": ("Suspected sensor fault - verification pending" if ok <= 0 else
                                 (f"Verification pending: {bad} implausible reading(s) excluded; " if bad else "") +
                                 ("the rest meet 0.2 mg/L" if bad and not low else "Meets 0.2 mg/L minimum" if not low else
                                  f"{low} of {ok} {'other ' if bad else ''}readings below 0.2 mg/L"))})
    good, bad_n = _chlorine_compliance({d_: v for d_, v in cl.items() if d.start <= d_ <= d.end})
    ok_days = sum(r["verdict"] == "Meets 0.2 mg/L minimum" for r in rows)
    return {"kpis": [kpi("Readings meeting 0.2 mg/L", good, "%", "of plausible readings; excluded readings are unverified" if bad_n else "of plausible readings",
                         "good" if good and good >= 95 and not bad_n else "warn"),
                     kpi("Days fully compliant", f"{ok_days} / {len(rows)}", "days", None, "good" if rows and ok_days == len(rows) else "warn"),
                     kpi("Implausible readings", bad_n, None, f"above {CHLORINE_PLAUSIBLE_MAX:g} mg/L, left out; need verification" if bad_n else f"above {CHLORINE_PLAUSIBLE_MAX:g} mg/L, left out",
                         "bad" if bad_n else "good")],
            "chart": chart("line", "day", [("min", "Min (mg/L)"), ("avg", "Average (mg/L)"), ("max", "Max (mg/L)")], rows, "mg/L",
                           "Clear water residual chlorine"),
            "tables": [table("Daily residual chlorine", [col("day", "Day"), col("n", "Readings", None, True), col("min", "Min", "mg/L", True),
                                                         col("avg", "Average", "mg/L", True), col("max", "Max", "mg/L", True),
                                                         col("low", "Below 0.2", None, True), col("implausible", "Implausible", None, True),
                                                         col("verdict", "Verdict")], rows,
                             None if rows else "No clear water chlorine readings in this period.")],
            "notes": ["Source: the chlorine sensor on the clear water analyser. Minimum free residual chlorine is 0.2 mg/L (IS 10500).",
                      f"Readings above {CHLORINE_PLAUSIBLE_MAX:g} mg/L are implausible. They are counted, not averaged, and are a data-quality exception "
                      "for the water-quality team to verify. Compliance is not assessed for them and is not evidence that the water is safe.",
                      "These are online sensor readings and are not laboratory-verified."]}


def _cwph(d: Data) -> dict[int, dict[date, dict]]:
    """Per CWPH pump and IST day: running hours (counter), starts and trips (from the status points)."""
    hrs = counter_daily(d, WTP_SITE, [f"P{n}_TODAY_RUN_HOURS" for n in WTP_PUMPS])
    st = {n: d.tag(WTP_SITE, f"P{n}_STATUS") for n in WTP_PUMPS}
    tr = {n: d.tag(WTP_SITE, f"P{n}_TRIP") for n in WTP_PUMPS}
    pts = d.points([t["num"] for t in (*st.values(), *tr.values()) if t])
    out: dict[int, dict[date, dict]] = {}
    for n in WTP_PUMPS:
        runs = _status_runs(pts.get(st[n]["num"], []), d.t1) if st[n] else {}
        trips = _status_runs(pts.get(tr[n]["num"], []), d.t1) if tr[n] else {}
        h = hrs.get(f"P{n}_TODAY_RUN_HOURS", {})
        out[n] = {day: {"hours": h.get(day), "starts": runs[day]["starts"] if day in runs else (0 if st[n] else None),
                        "trips": trips[day]["starts"] if day in trips else (0 if tr[n] else None)}
                  for day in d.days if day in h or day in runs or day in trips}
    return out


@report(28, 4, "Clear Water Pump House (CWPH) Performance Report", "Running hours, starts and trips of the clear water pumps")
def r_wtp_pumps(d: Data, p: dict) -> dict:
    per = _cwph(d)
    rows = [{"day": _fmt_day(day), "pump": f"Pump {n}", "hours": _r(v["hours"], 2), "starts": v["starts"], "trips": v["trips"]}
            for n, days in per.items() for day, v in sorted(days.items())]
    rows.sort(key=lambda r: (r["day"], r["pump"]))
    summary = []
    for n, days in per.items():
        hs = [v["hours"] for v in days.values() if v["hours"] is not None]
        summary.append({"pump": f"Pump {n}", "days": sum(1 for v in days.values() if (v["hours"] or 0) > 0), "hours": _r(sum(hs), 1) if hs else None,
                        "starts": sum(v["starts"] or 0 for v in days.values()) if days else None,
                        "trips": sum(v["trips"] or 0 for v in days.values()) if days else None})
    by_day: dict[str, dict] = {}
    for r in rows:
        by_day.setdefault(r["day"], {"day": r["day"]})[r["pump"]] = r["hours"]
    trips = sum(s["trips"] or 0 for s in summary)
    active = [s for s in summary if (s["hours"] or 0) > 0]
    return {"kpis": [kpi("Pumps that ran", f"{len(active)} / {len(WTP_PUMPS)}", None, None, "good" if active else "warn"),
                     kpi("Total running hours", total(s["hours"] for s in summary), "h"),
                     kpi("Total starts", sum(s["starts"] or 0 for s in summary)),
                     kpi("Pump trips", trips, None, None, "bad" if trips else "good")],
            "chart": chart("stacked", "day", [(f"Pump {n}", f"Pump {n} (h)") for n in WTP_PUMPS], list(by_day.values()), "h",
                           "Running hours per pump") if by_day else None,
            "tables": [table("Pump summary", [col("pump", "Pump"), col("days", "Days running", None, True), col("hours", "Running hours", "h", True),
                                              col("starts", "Starts", None, True), col("trips", "Trips", None, True)], summary),
                       table("Daily pump record", [col("day", "Day"), col("pump", "Pump"), col("hours", "Running hours", "h", True),
                                                   col("starts", "Starts", None, True), col("trips", "Trips", None, True)], rows,
                             None if rows else "No clear water pump readings in this period.")],
            "notes": ["Running hours = the pump's own daily run-hours counter. Starts and trips are counted from changes in the pump "
                      "status and trip signals, so they depend on the signals being recorded.",
                      "A pump with no counter or status readings shows no row rather than zero."]}


@report(29, 4, "WTP Energy Consumption & Specific Energy Report", "Electricity used by the plant and per cubic metre treated")
def r_wtp_energy(d: Data, p: dict) -> dict:
    got = counter_daily(d, WTP_SITE, [f"EM{k}_DAILY_KWH" for k in WTP_ENERGY_METERS])
    prod = _real_production(d)
    rows = []
    for day in d.days:
        parts = {k: got.get(f"EM{k}_DAILY_KWH", {}).get(day) for k in WTP_ENERGY_METERS}
        if all(v is None for v in parts.values()):
            continue
        kwh = sum(v for v in parts.values() if v is not None)
        m3 = prod.get(day)
        rows.append({"day": _fmt_day(day), **{f"em{k}": _r(v, 1) for k, v in parts.items()}, "kwh": _r(kwh, 1), "m3": _r(m3),
                     "kwh_m3": round(kwh / m3, 3) if m3 and m3 > 0 else None,
                     "meters": sum(v is not None for v in parts.values())})
    used = sum(r["kwh"] for r in rows)
    both = [r for r in rows if r["kwh_m3"] is not None]
    spec = sum(r["kwh"] for r in both) / sum(r["m3"] for r in both) if both else None
    return {"kpis": [kpi("Energy used", _r(used, 0) if rows else None, "kWh", f"{len(rows)} days with readings", "good" if rows else "warn"),
                     kpi("Average per day", _r(used / len(rows), 0) if rows else None, "kWh"),
                     kpi("Specific energy", round(spec, 3) if spec is not None else None, "kWh/m³", "days with both energy and production")],
            "chart": chart("bar", "day", [("kwh", "Energy (kWh)")], rows, "kWh", "Daily energy consumption"),
            "tables": [table("Daily energy by meter", [col("day", "Day"), *[col(f"em{k}", f"Meter {k}", "kWh", True) for k in WTP_ENERGY_METERS],
                                                       col("kwh", "Total", "kWh", True), col("m3", "Treated water", "m³", True),
                                                       col("kwh_m3", "Specific energy", "kWh/m³", True), col("meters", "Meters reporting", None, True)],
                             rows, None if rows else "No WTP energy meter readings in this period.")],
            "notes": ["Daily energy = the highest reading of each meter's daily kWh counter for the IST day; total = sum of the meters "
                      "that reported. A day with fewer meters reporting understates the total.",
                      "Which energy meter feeds which load is not recorded in WaterGrid, so meters are not matched to pumps.",
                      "Specific energy = kWh ÷ treated water produced that day. Demonstration production readings are not used."]}


@report(30, 4, "Clear Water Sump Level & Pressure Report", "Clear water sump level and pump header pressure")
def r_wtp_sump(d: Data, p: dict) -> dict:
    lv, ps = _levels(d, "CWPH_SUMP_LEVEL"), _levels(d, "CWPH_PRESSURE")
    rows = []
    for day in d.days:
        if day not in lv and day not in ps:
            continue
        a, b = lv.get(day), ps.get(day)
        rows.append({"day": _fmt_day(day), "lo": _r(float(a["lo"]), 2) if a else None, "avg": _r(float(a["mean"]), 2) if a else None,
                     "hi": _r(float(a["hi"]), 2) if a else None, "n": int(a["n"]) if a else None,
                     "p_lo": _r(float(b["lo"]), 2) if b else None, "p_avg": _r(float(b["mean"]), 2) if b else None,
                     "p_hi": _r(float(b["hi"]), 2) if b else None})
    avg = [r["avg"] for r in rows if r["avg"] is not None]
    return {"kpis": [kpi("Average sump level", _r(sum(avg) / len(avg), 2) if avg else None, "m", None, "neutral" if avg else "warn"),
                     kpi("Lowest level", min((r["lo"] for r in rows if r["lo"] is not None), default=None), "m"),
                     kpi("Highest header pressure", max((r["p_hi"] for r in rows if r["p_hi"] is not None), default=None), "bar")],
            "chart": chart("line", "day", [("lo", "Min level (m)"), ("avg", "Average level (m)"), ("hi", "Max level (m)")], rows, "m",
                           "Clear water sump level"),
            "tables": [table("Daily level and pressure", [col("day", "Day"), col("lo", "Level min", "m", True), col("avg", "Level avg", "m", True),
                                                          col("hi", "Level max", "m", True), col("n", "Readings", None, True),
                                                          col("p_lo", "Pressure min", "bar", True), col("p_avg", "Pressure avg", "bar", True),
                                                          col("p_hi", "Pressure max", "bar", True)], rows,
                             None if rows else "No clear water sump or pressure readings in this period.")],
            "notes": ["Level and pressure come from the CWPH sensors on the WTP controller; out-of-range readings are left out.",
                      "Sump capacity and low-level alarm settings are not recorded, so no low or overflow verdict is given."]}


@report(31, 4, "Filter & Backwash Report", "Backwash tank level; filter runs and backwash events once recorded", status="partial",
        needs="Filter in-service status, backwash start/stop events and filter head loss")
def r_wtp_backwash(d: Data, p: dict) -> dict:
    lv = _levels(d, "BACKWASH_LEVEL")
    rows = [{"day": _fmt_day(day), "lo": _r(float(lv[day]["lo"]), 2), "avg": _r(float(lv[day]["mean"]), 2),
             "hi": _r(float(lv[day]["hi"]), 2), "swing": _r(float(lv[day]["hi"]) - float(lv[day]["lo"]), 2), "n": int(lv[day]["n"])}
            for day in d.days if day in lv]
    gaps = [{"item": i, "value": NOT_RECORDED} for i in ("Filters in service", "Filter run time", "Backwash events", "Backwash duration",
                                                         "Filter head loss", "Filter outlet turbidity")]
    return {"kpis": [kpi("Days with tank readings", len(rows), None, None, "good" if rows else "warn"),
                     kpi("Largest daily level swing", max((r["swing"] for r in rows), default=None), "m", "highest − lowest in a day"),
                     kpi("Backwash events", NOT_RECORDED, None, "no event signal yet", "warn")],
            "chart": chart("line", "day", [("lo", "Min (m)"), ("avg", "Average (m)"), ("hi", "Max (m)")], rows, "m", "Backwash tank level"),
            "tables": [table("Backwash tank level", [col("day", "Day"), col("lo", "Min", "m", True), col("avg", "Average", "m", True),
                                                     col("hi", "Max", "m", True), col("swing", "Swing", "m", True), col("n", "Readings", None, True)],
                             rows, None if rows else "No backwash tank readings in this period."),
                       table("Filter records", [col("item", "Item"), col("value", "Value")], gaps)],
            "notes": ["Only the backwash tank level is measured today. A large daily swing can point to backwashing, but it is not "
                      "counted as a backwash event because the plant sends no event signal."]}


@report(32, 4, "Chemical Dosing & Consumption Report", "Chemical dosing, consumption and stock against treated water", status="needs_data",
        needs="Alum/PAC, lime and chlorine dosing rates, consumption and stock records")
def r_wtp_chemicals(d: Data, p: dict) -> dict:
    prod = _real_production(d)
    ct, cc = quality_daily(d, CLEAR_ANALYSER, "TURBIDITY"), quality_daily(d, CLEAR_ANALYSER, "CHLORINE")
    chems = [{"chemical": c, "dose": NOT_RECORDED, "used": NOT_RECORDED, "stock": NOT_RECORDED, "per_m3": NOT_RECORDED}
             for c in ("Alum / PAC (coagulant)", "Lime / soda ash (pH correction)", "Chlorine (disinfection)")]
    rows = [{"day": _fmt_day(day), "m3": _r(prod.get(day)), "ntu": _r(float(ct[day]["mean"]), 2) if day in ct else None,
             "cl": _r(cc[day].get("pavg"), 2) if day in cc else None}
            for day in d.days if day in prod or day in ct or day in cc]
    return {"kpis": [kpi("Chemicals tracked", f"0 / {len(chems)}", None, "no dosing or stock records", "warn"),
                     kpi("Treated water produced", total(prod.get(x) for x in d.days), "m³")],
            "chart": None,
            "tables": [table("Chemical records", [col("chemical", "Chemical"), col("dose", "Dose rate"), col("used", "Consumed"),
                                                  col("stock", "Stock"), col("per_m3", "Per m³ treated")], chems),
                       table("Measured treatment outcome", [col("day", "Day"), col("m3", "Treated water", "m³", True),
                                                            col("ntu", "Treated turbidity", "NTU", True), col("cl", "Residual chlorine", "mg/L", True)],
                             rows, None if rows else "No treated water or clear water analyser readings in this period.")],
            "notes": ["No dosing pump, chemical tank or stock readings exist in WaterGrid, so dose and consumption are not estimated.",
                      "The outcome table shows what treatment achieved, which is useful once dosing records are added alongside it."]}


# ================================================================================================ shared helpers, categories 5-8

def _episodes(points: list[tuple[datetime, float]], bad: Callable, dev: Callable, t1: datetime) -> list[dict]:
    """Periods where readings fail a test (bad(value) is true). A reading holds until the next one, at most 15 min.
    dev(value) says how far a value is past the limit; the worst reading of each period is reported."""
    out, cur, prev = [], None, None
    hold = timedelta(seconds=MAX_HOLD_S)

    def close(at):
        nonlocal cur
        if cur:
            out.append({"start": cur["start"], "end": at, "hours": (at - cur["start"]).total_seconds() / 3600, "worst": cur["worst"]})
            cur = None

    for t, v in points:
        if cur and prev is not None and t - prev > hold:
            close(prev + hold)                 # a gap in readings ends the period: it is not assumed to continue
        if bad(v):
            if cur is None:
                cur = {"start": t, "worst": v}
            elif dev(v) > dev(cur["worst"]):
                cur["worst"] = v
        elif cur:
            close(t)
        prev = t
    if cur and prev is not None:
        close(min(t1, prev + hold))
    return out


def _hourly_avg(d: Data, nums: list[int], positive: bool = False) -> dict[int, dict[datetime, float]]:
    """Average of the good readings per IST hour (start of hour), for level-type tags."""
    if not nums:
        return {}
    rows = d.conn.execute(
        f"""select tag_num, date_bin(interval '1 hour', ts, %s) h, avg(value) v, bit_or(quality) q from wg.observation
            where tag_num = any(%s) and ts >= %s and ts < %s and quality & %s = 0{' and value > 0' if positive else ''}
            group by 1, 2""", (d.t0, nums, d.t0, d.t1, d.bad)).fetchall()
    out: dict[int, dict] = defaultdict(dict)
    for r in rows:
        d._seen(r["q"])
        out[r["tag_num"]][r["h"]] = r["v"]
    return out


def _daily_pos(d: Data, nums: list[int], above: float = 0.0) -> dict[tuple[int, date], dict]:
    """Daily average and maximum of the good readings above a floor (pressure and flow while pumping)."""
    if not nums:
        return {}
    rows = d.conn.execute(
        """select tag_num, (ts at time zone 'Asia/Kolkata')::date d, avg(value) av, max(value) mx, count(*) n, bit_or(quality) q
           from wg.observation where tag_num = any(%s) and ts >= %s and ts < %s and quality & %s = 0 and value > %s
           group by 1, 2""", (nums, d.t0, d.t1, d.bad, above)).fetchall()
    for r in rows:
        d._seen(r["q"])
    return {(r["tag_num"], r["d"]): r for r in rows}


def _site_type_tags(d: Data, types: tuple[str, ...]) -> list[dict]:
    return [t for t in d.tags() if t["site_type"] in types]


def _alerts(d: Data, rule_like: str | None = None, rules: tuple[str, ...] | None = None, quantities: tuple[str, ...] | None = None) -> list[dict]:
    """Alerts that were active at any time in the period."""
    return d.conn.execute(
        """select a.rule_code, r.name rule, a.severity, a.status, a.started_at, a.cleared_at, a.message, a.worst_value, s.name site,
                  i.ref incident
           from wg.alert a join wg.alert_rule r on r.code = a.rule_code left join wg.site s on s.id = a.site_id
           left join wg.incident i on i.id = a.incident_id
           where a.started_at < %s and coalesce(a.cleared_at, 'infinity'::timestamptz) >= %s
             and (%s::text[] is null or a.rule_code = any(%s)) and (%s::text[] is null or r.quantity = any(%s))
           order by a.started_at""", (d.t1, d.t0, list(rules) if rules else None, list(rules) if rules else None,
                                      list(quantities) if quantities else None, list(quantities) if quantities else None)).fetchall()


def _alert_rows(rows: list[dict]) -> list[dict]:
    return [{"rule": a["rule"], "site": a["site"] or "-", "severity": a["severity"], "status": a["status"],
             "start": _ist(a["started_at"]), "end": _ist(a["cleared_at"]) if a["cleared_at"] else "Still active",
             "worst": _r(a["worst_value"], 2), "incident": a["incident"] or "-"} for a in rows]


ALERT_COLS = [col("rule", "Alert"), col("site", "Site"), col("severity", "Severity"), col("status", "Status"),
              col("start", "From (IST)"), col("end", "To (IST)"), col("worst", "Worst value", None, True), col("incident", "Incident")]


def _gap_table(title: str, items: list[tuple], labels: tuple[str, str] = ("Item", "Value")) -> dict:
    return table(title, [col("item", labels[0]), col("value", labels[1])], [{"item": i, "value": NOT_RECORDED} for i in items])


# ================================================================================================ 5. Water Quality & Safety

QUALITY_PARAMS = (("PH", "pH", "pH", "6.5 to 8.5"), ("TURBIDITY", "Turbidity", "NTU", "≤ 1 NTU (5 NTU permissible)"),
                  ("CHLORINE", "Residual chlorine", "mg/L", "≥ 0.2 mg/L"))


def _param_totals(rows: dict[date, dict], code: str, d: Data) -> dict:
    """Readings, readings outside the IS 10500 limit, min, average and max of one parameter over the period."""
    days = [r for day, r in rows.items() if d.start <= day <= d.end]
    chl = code == "CHLORINE"
    n = sum(int(r["n"]) - (int(r.get("implausible") or 0) if chl else 0) for r in days)
    out = sum(int(r.get("outside") or 0) for r in days)
    lo, hi, mean = ("plo", "phi", "pavg") if chl else ("lo", "hi", "mean")
    vals = [r for r in days if r[mean] is not None]
    w = sum(int(r["n"]) - (int(r.get("implausible") or 0) if chl else 0) for r in vals)
    avg = sum(float(r[mean]) * (int(r["n"]) - (int(r.get("implausible") or 0) if chl else 0)) for r in vals) / w if w else None
    return {"n": n, "out": out, "pct": pct(n - out, n), "lo": min((float(r[lo]) for r in vals), default=None),
            "hi": max((float(r[hi]) for r in vals), default=None), "avg": avg, "days": len(days),
            "bad": sum(int(r.get("implausible") or 0) for r in days) if chl else 0}


def _q_summary(d: Data, p: dict) -> dict:
    rows, daily, ok_days = [], {}, defaultdict(dict)
    for code, name, unit, limit in QUALITY_PARAMS:
        q = quality_daily(d, CLEAR_ANALYSER, code)
        t = _param_totals(q, code, d)
        for day, r in q.items():
            if d.start <= day <= d.end:
                ok_days[day][code] = (int(r.get("outside") or 0) == 0) if (int(r["n"]) - int(r.get("implausible") or 0)) > 0 else None
                if code == "CHLORINE" and int(r.get("implausible") or 0) > 0:
                    ok_days[day][code] = "pending"      # implausible readings stay unverified, so the day is not called compliant
        rows.append({"param": name, "limit": limit, "n": t["n"], "out": t["out"], "pct": t["pct"], "lo": _r(t["lo"], 2), "avg": _r(t["avg"], 2),
                     "hi": _r(t["hi"], 2), "days": t["days"],
                     "bad": t["bad"],
                     "verdict": ("Readings outside the limit" if t["out"] else
                                 f"Verification pending: {t['bad']} implausible reading(s) excluded" if t["bad"] else
                                 "No readings" if not t["n"] else "Compliant")})
    day_rows = [{"day": _fmt_day(day), **{c: ("Verification pending" if v.get(c) == "pending" else "Yes" if v.get(c) is True else
                                              "No" if v.get(c) is False else "No reading") for c, *_ in QUALITY_PARAMS}}
                for day, v in sorted(ok_days.items())]
    full = [r for r in day_rows if all(r[c] != "No reading" for c, *_ in QUALITY_PARAMS)]
    clean = [r for r in full if all(r[c] == "Yes" for c, *_ in QUALITY_PARAMS)]
    measured = [r for r in rows if r["n"]]
    return {"kpis": [kpi("Parameters compliant", f"{sum(r['verdict'] == 'Compliant' for r in measured)} / {len(measured)}", None,
                         "of those with readings", "good" if measured and all(r["verdict"] == "Compliant" for r in measured) else "warn"),
                     kpi("Readings within limit", pct(sum(r["n"] - r["out"] for r in rows), sum(r["n"] for r in rows)), "%"),
                     kpi("Fully compliant days", f"{len(clean)} / {len(full)}", None, "days with all three parameters measured")]
            + ([kpi("Excluded chlorine readings", sum(r["bad"] for r in rows), None, "implausible, unverified: not evidence of safe water", "bad")]
               if any(r["bad"] for r in rows) else []),
            "chart": chart("bar", "param", [("pct", "Readings within limit (%)")], [r for r in rows if r["pct"] is not None], "%",
                           "Share of readings within the limit"),
            "tables": [table("Compliance by parameter", [col("param", "Parameter"), col("limit", "IS 10500 limit"), col("n", "Readings", None, True),
                                                         col("out", "Outside limit", None, True), col("pct", "Within limit", "%", True),
                                                         col("lo", "Min", None, True), col("avg", "Average", None, True), col("hi", "Max", None, True),
                                                         col("days", "Days with data", None, True), col("verdict", "Verdict")], rows),
                       table("Day by day", [col("day", "Day")] + [col(c, n) for c, n, *_ in QUALITY_PARAMS], day_rows,
                             None if day_rows else "No clear water analyser readings in this period.")],
            "notes": ["Source: the clear water analyser at the WTP, the only online quality sensors in the network.",
                      "Limits: IS 10500:2012 acceptable limits. Chlorine readings above 5 mg/L are implausible: they are left out of the "
                      "counts and remain a data-quality exception until the water-quality team verifies them. Compliance is not assessed for "
                      "them and is not evidence that the water is safe.",
                      "These are online sensor readings and are not laboratory-verified."]}


@report(36, 5, "Turbidity Monitoring Report", "Track turbidity changes and exceptions")
def r_q_turbidity(d: Data, p: dict) -> dict:
    raw, clr = quality_daily(d, RAW_ANALYSER, "TURBIDITY"), quality_daily(d, CLEAR_ANALYSER, "TURBIDITY")
    rows = [{"day": _fmt_day(day), "raw": _r(raw[day]["mean"], 2) if day in raw else None, "avg": _r(clr[day]["mean"], 2) if day in clr else None,
             "max": _r(clr[day]["hi"], 2) if day in clr else None, "n": int(clr[day]["n"]) if day in clr else None,
             "out": int(clr[day]["outside"]) if day in clr else None,
             "pct": pct(int(clr[day]["n"]) - int(clr[day]["outside"]), int(clr[day]["n"])) if day in clr else None}
            for day in d.days if day in raw or day in clr]
    t = next((x for x in d.tags() if x["device"] == CLEAR_ANALYSER and x["code"] == "TURBIDITY"), None)
    pts = d.points([t["num"]]).get(t["num"], []) if t else []
    eps = [{"start": _ist(e["start"]), "end": _ist(e["end"]), "hours": _r(e["hours"], 2), "peak": _r(e["worst"], 2),
            "level": "Above 5 NTU permissible limit" if e["worst"] > 5 else "Above 1 NTU acceptable limit"}
           for e in _episodes(pts, lambda v: v > BIS_TURBIDITY_ACCEPTABLE, lambda v: v, d.t1)]
    tot = _param_totals(clr, "TURBIDITY", d)
    return {"kpis": [kpi("Treated readings within 1 NTU", tot["pct"], "%", f"{tot['n']} readings", "good" if tot["pct"] == 100 else "warn" if tot["n"] else "warn"),
                     kpi("Exceedance periods", len(eps), None, "treated water above 1 NTU", "bad" if eps else "good"),
                     kpi("Peak treated turbidity", _r(tot["hi"], 2), "NTU")],
            "chart": chart("line", "day", [("raw", "Raw (NTU)"), ("avg", "Treated average (NTU)"), ("max", "Treated max (NTU)")], rows, "NTU",
                           "Raw and treated turbidity"),
            "tables": [table("Daily turbidity", [col("day", "Day"), col("raw", "Raw average", "NTU", True), col("avg", "Treated average", "NTU", True),
                                                 col("max", "Treated max", "NTU", True), col("n", "Readings", None, True),
                                                 col("out", "Above 1 NTU", None, True), col("pct", "Within limit", "%", True)], rows,
                             None if rows else "No turbidity readings in this period."),
                       table("Exceedance periods (treated water)", [col("start", "From (IST)"), col("end", "To (IST)"), col("hours", "Duration", "h", True),
                                                                    col("peak", "Peak", "NTU", True), col("level", "Level")], eps,
                             None if eps else "Treated turbidity stayed within 1 NTU.")],
            "notes": ["IS 10500:2012: 1 NTU acceptable, 5 NTU permissible where no alternative source exists.",
                      "A period starts at the first reading above the limit and ends at the next reading within it. A gap in readings of more "
                      "than 15 minutes ends the period, so it is not assumed to continue."]}


@report(35, 5, "pH Monitoring Report", "Analyse pH measurements and trends")
def r_q_ph(d: Data, p: dict) -> dict:
    raw, clr = quality_daily(d, RAW_ANALYSER, "PH"), quality_daily(d, CLEAR_ANALYSER, "PH")
    rows = [{"day": _fmt_day(day), "raw": _r(raw[day]["mean"], 2) if day in raw else None, "lo": _r(clr[day]["lo"], 2) if day in clr else None,
             "avg": _r(clr[day]["mean"], 2) if day in clr else None, "hi": _r(clr[day]["hi"], 2) if day in clr else None,
             "n": int(clr[day]["n"]) if day in clr else None, "out": int(clr[day]["outside"]) if day in clr else None,
             "pct": pct(int(clr[day]["n"]) - int(clr[day]["outside"]), int(clr[day]["n"])) if day in clr else None}
            for day in d.days if day in raw or day in clr]
    tot = _param_totals(clr, "PH", d)
    return {"kpis": [kpi("Treated readings in range", tot["pct"], "%", f"{tot['n']} readings", "good" if tot["pct"] == 100 else "warn"),
                     kpi("Readings outside 6.5 to 8.5", tot["out"], None, None, "bad" if tot["out"] else "good"),
                     kpi("Treated pH range", f"{_r(tot['lo'], 2)} to {_r(tot['hi'], 2)}" if tot["lo"] is not None else None)],
            "chart": chart("line", "day", [("lo", "Treated min"), ("avg", "Treated average"), ("hi", "Treated max")], rows, "pH", "Treated water pH"),
            "tables": [table("Daily pH", [col("day", "Day"), col("raw", "Raw average", "pH", True), col("lo", "Treated min", "pH", True),
                                          col("avg", "Treated average", "pH", True), col("hi", "Treated max", "pH", True), col("n", "Readings", None, True),
                                          col("out", "Outside range", None, True), col("pct", "In range", "%", True)], rows,
                             None if rows else "No pH readings in this period.")],
            "notes": ["Range: IS 10500:2012 acceptable pH 6.5 to 8.5. Source: raw and clear water analysers at the WTP."]}


def _q_episodes(d: Data, p: dict) -> dict:
    rules = (("PH", "pH", lambda v: v < BIS_PH[0] or v > BIS_PH[1], lambda v: max(BIS_PH[0] - v, v - BIS_PH[1]), "outside 6.5 to 8.5"),
             ("TURBIDITY", "Turbidity (NTU)", lambda v: v > BIS_TURBIDITY_ACCEPTABLE, lambda v: v, "above 1 NTU"),
             ("CHLORINE", "Residual chlorine (mg/L)", lambda v: v < BIS_CHLORINE_MIN, lambda v: BIS_CHLORINE_MIN - v, "below 0.2 mg/L"))
    rows = []
    for code, name, bad, dev, limit in rules:
        t = next((x for x in d.tags() if x["device"] == CLEAR_ANALYSER and x["code"] == code), None)
        pts = d.points([t["num"]]).get(t["num"], []) if t else []
        for e in _episodes(pts, bad, dev, d.t1):
            rows.append({"param": name, "limit": limit, "start": _ist(e["start"]), "end": _ist(e["end"]), "hours": _r(e["hours"], 2),
                         "worst": _r(e["worst"], 2), "_s": e["start"]})
    rows.sort(key=lambda r: r["_s"])
    for r in rows:
        del r["_s"]
    per = Counter(r["param"] for r in rows)
    return {"kpis": [kpi("Exceedance periods", len(rows), None, None, "bad" if rows else "good"),
                     kpi("Hours outside limits", total(r["hours"] for r in rows), "h"),
                     kpi("Parameters affected", len(per), "of 3")],
            "chart": chart("bar", "param", [("n", "Periods")], [{"param": k, "n": v} for k, v in per.items()], None, "Exceedance periods by parameter") if per else None,
            "tables": [table("Exceedance periods", [col("param", "Parameter"), col("limit", "Limit"), col("start", "From (IST)"), col("end", "To (IST)"),
                                                    col("hours", "Duration", "h", True), col("worst", "Worst reading", None, True)], rows,
                             None if rows else "No reading was outside the limits in this period.")],
            "notes": ["Source: clear water analyser. Chlorine readings flagged out of range (above 5 mg/L) are implausible, not exceedances; they await verification.",
                      "A period ends at the next reading within the limit, or when readings stop for more than 15 minutes."]}


def _q_raw(d: Data, p: dict) -> dict:
    tu, ph = quality_daily(d, RAW_ANALYSER, "TURBIDITY"), quality_daily(d, RAW_ANALYSER, "PH")
    rows = [{"day": _fmt_day(day), "t_lo": _r(tu[day]["lo"], 2) if day in tu else None, "t_avg": _r(tu[day]["mean"], 2) if day in tu else None,
             "t_hi": _r(tu[day]["hi"], 2) if day in tu else None, "p_lo": _r(ph[day]["lo"], 2) if day in ph else None,
             "p_avg": _r(ph[day]["mean"], 2) if day in ph else None, "p_hi": _r(ph[day]["hi"], 2) if day in ph else None}
            for day in d.days if day in tu or day in ph]
    avgs = [r["t_avg"] for r in rows if r["t_avg"] is not None]
    peak = max((r for r in rows if r["t_hi"] is not None), key=lambda r: r["t_hi"], default=None)
    return {"kpis": [kpi("Average raw turbidity", _r(sum(avgs) / len(avgs), 2) if avgs else None, "NTU", None, "neutral" if avgs else "warn"),
                     kpi("Peak raw turbidity", peak["t_hi"] if peak else None, "NTU", peak["day"] if peak else None),
                     kpi("Days with readings", len(rows), f"of {len(d.days)}")],
            "chart": chart("line", "day", [("t_lo", "Min (NTU)"), ("t_avg", "Average (NTU)"), ("t_hi", "Max (NTU)")], rows, "NTU", "Raw water turbidity"),
            "tables": [table("Daily raw water quality", [col("day", "Day"), col("t_lo", "Turbidity min", "NTU", True), col("t_avg", "Turbidity avg", "NTU", True),
                                                         col("t_hi", "Turbidity max", "NTU", True), col("p_lo", "pH min", None, True),
                                                         col("p_avg", "pH avg", None, True), col("p_hi", "pH max", None, True)], rows,
                             None if rows else "No raw water analyser readings in this period."),
                       _gap_table("Raw water parameters not measured", ("Conductivity / TDS", "Colour", "Alkalinity", "Hardness"))],
            "notes": ["Source: the raw water analyser at the WTP. Raw water has no IS 10500 limit; the trend shows what the plant must treat."]}


def _q_alerts(d: Data, p: dict) -> dict:
    alerts = _alerts(d, quantities=("ph", "turbidity", "chlorine"))
    inc = d.conn.execute(
        """select i.ref, i.title, i.severity, i.status, i.created_at, s.name site from wg.incident i left join wg.site s on s.id = i.site_id
           where i.category = 'water_quality' and i.created_at >= %s and i.created_at < %s order by i.created_at""", (d.t0, d.t1)).fetchall()
    inc_rows = [{"ref": i["ref"], "title": i["title"], "site": i["site"] or "-", "severity": i["severity"], "status": i["status"], "at": _ist(i["created_at"])}
                for i in inc]
    by = Counter(a["rule"] for a in alerts)
    return {"kpis": [kpi("Quality alerts", len(alerts), None, None, "bad" if alerts else "good"),
                     kpi("Still active", sum(a["status"] != "cleared" for a in alerts), None, None, "warn" if any(a["status"] != "cleared" for a in alerts) else "good"),
                     kpi("Quality incidents", len(inc_rows))],
            "chart": chart("bar", "rule", [("n", "Alerts")], [{"rule": k, "n": v} for k, v in by.items()], None, "Alerts by rule") if by else None,
            "tables": [table("Quality alerts", ALERT_COLS, _alert_rows(alerts), None if alerts else "No pH, turbidity or chlorine alert in this period."),
                       table("Water quality incidents", [col("ref", "Incident"), col("title", "Title"), col("site", "Site"), col("severity", "Severity"),
                                                         col("status", "Status"), col("at", "Opened (IST)")], inc_rows,
                             None if inc_rows else "No water quality incident was opened in this period.")],
            "notes": ["Alerts use the thresholds set in the alert rules (for example chlorine below 0.2 mg/L, turbidity above 5 NTU). They differ "
                      "from the IS 10500 acceptable limits used in the compliance reports.", "Source: WaterGrid alerts and incidents."]}


@report(42, 5, "Water Quality Sampling & Calibration Report", "Monitor sampling coverage, analyser accuracy and calibration", status="partial",
        needs="Sampling schedule and records, and analyser calibration or accuracy checks")
def r_q_sensors(d: Data, p: dict) -> dict:
    tags = [t for t in d.tags() if t["quantity"] in ("ph", "turbidity", "chlorine")]
    nums = [t["num"] for t in tags]
    cnt = {r["tag_num"]: r for r in d.conn.execute(
        """select tag_num, count(*) filter (where quality & %s = 0) good, count(*) filter (where quality & 1 <> 0) oor,
                  count(*) filter (where quality & 8 <> 0) spike, max(ts) filter (where quality & %s = 0) last,
                  count(distinct (ts at time zone 'Asia/Kolkata')::date) filter (where quality & %s = 0) days
           from wg.observation where tag_num = any(%s) and ts >= %s and ts < %s group by 1""",
        (d.bad, d.bad, d.bad, nums, d.t0, d.t1)).fetchall()} if nums else {}
    issues = Counter(r["tag_id"] for r in d.conn.execute(
        "select tag_id from wg.quality_issue where status <> 'resolved' and started_at < %s", (d.t1,)).fetchall())
    tag_ids = {t["num"]: r["id"] for t in tags for r in [d.conn.execute("select id from wg.tag where num = %s", (t["num"],)).fetchone()]}
    rows = []
    for t in tags:
        c = cnt.get(t["num"], {})
        rows.append({"sensor": f"{t['device_name']}: {t['code']}", "days": int(c.get("days") or 0), "good": int(c.get("good") or 0),
                     "oor": int(c.get("oor") or 0), "spike": int(c.get("spike") or 0), "last": _ist(c["last"]) if c.get("last") else "No reading",
                     "issues": issues.get(tag_ids[t["num"]], 0),
                     "status": "No readings" if not c.get("good") else "Reading, with fault flags" if (c.get("oor") or c.get("spike")) else "Reading"})
    return {"kpis": [kpi("Sensors reporting", f"{sum(r['good'] > 0 for r in rows)} / {len(rows)}", None, None, "good" if rows and all(r["good"] for r in rows) else "warn"),
                     kpi("Out-of-range readings", sum(r["oor"] for r in rows), None, "left out of reports", "warn" if any(r["oor"] for r in rows) else "good"),
                     kpi("Open data quality issues", sum(r["issues"] for r in rows))],
            "chart": chart("bar", "sensor", [("good", "Good readings")], rows, None, "Good readings per sensor"),
            "tables": [table("Sensor health", [col("sensor", "Sensor"), col("days", "Days with data", None, True), col("good", "Good readings", None, True),
                                               col("oor", "Out of range", None, True), col("spike", "Spikes", None, True), col("last", "Last good reading (IST)"),
                                               col("issues", "Open quality issues", None, True), col("status", "Status")], rows),
                       _gap_table("Calibration and maintenance", ("Sampling schedule and coverage", "Last calibration date", "Next calibration due", "Calibration certificate", "Analyser accuracy check against a reference"))],
            "notes": ["Counts are for the chosen period. Readings are stored on change with a 15-minute heartbeat, so counts show "
                      "activity, not a fixed sampling rate."]}


@report(39, 5, "Laboratory Water Testing Report", "Record physicochemical and microbiological laboratory results", status="needs_data",
        needs="Laboratory results (physicochemical and microbiological)")
def r_q_lab(d: Data, p: dict) -> dict:
    rows = []
    for code, name, unit, limit in QUALITY_PARAMS:
        t = _param_totals(quality_daily(d, CLEAR_ANALYSER, code), code, d)
        rows.append({"param": name, "limit": limit, "lab": NOT_RECORDED, "field": NOT_RECORDED, "online": _r(t["avg"], 2), "n": t["n"]})
    chems = [{"param": x, "lab": NOT_RECORDED, "field": NOT_RECORDED} for x in ("TDS", "Fluoride", "Nitrate", "Iron", "Total coliform", "E. coli")]
    return {"kpis": [kpi("Test results recorded", 0, None, "no laboratory or field results in WaterGrid", "warn"),
                     kpi("Online parameters", f"{sum(1 for r in rows if r['n'])} / 3", None, "for context")],
            "chart": None,
            "tables": [table("Parameters with an online sensor", [col("param", "Parameter"), col("limit", "IS 10500 limit"), col("lab", "Laboratory result"),
                                                                  col("field", "Field test"), col("online", "Online average", None, True),
                                                                  col("n", "Online readings", None, True)], rows),
                       table("Parameters with no sensor", [col("param", "Parameter"), col("lab", "Laboratory result"), col("field", "Field test")], chems)],
            "notes": ["WaterGrid holds no laboratory or field test results, so nothing is compared. Online averages are shown for context only."]}


# ================================================================================================ 6. Pump Houses & IPS

def _rule_threshold(d: Data, code: str, fallback: float) -> float:
    r = d.conn.execute("select threshold from wg.alert_rule where code = %s", (code,)).fetchone()
    return float(r["threshold"]) if r and r["threshold"] is not None else fallback


def _stations(d: Data) -> list[dict]:
    """Per pump house: daily volume pumped, energy, and each pump's running hours and starts (from the stored readings only)."""
    out = []
    for s in d.sites():
        if s["site_type"] != "pump_house":
            continue
        code = s["code"]
        codes = {t["code"] for t in d.tags() if t["site"] == code}
        pumps = sorted({c.split("_")[0] for c in codes if re.fullmatch(r"P\d+_TODAY_RUN_HOURS", c)})
        vol_codes = sorted(c for c in codes if re.fullmatch(r"FM\d+_TODAY_VOLUME", c))
        if vol_codes:
            got = counter_daily(d, code, vol_codes)
            volume = {day: sum(got[c][day] for c in vol_codes if day in got[c]) for day in d.days if any(day in got[c] for c in vol_codes)}
        else:
            volume = {day: v["m3"] for day, v in supply_daily(d, [s]).get(code, {}).items() if v["m3"] is not None}
        e_codes = ["STATION_DAILY_KWH"] if "STATION_DAILY_KWH" in codes else sorted(c for c in codes if re.fullmatch(r"EM\d+_DAILY_KWH", c))
        got = counter_daily(d, code, e_codes) if e_codes else {}
        energy = {day: sum(got[c][day] for c in e_codes if day in got[c]) for day in d.days if any(day in got[c] for c in e_codes)}
        hrs = counter_daily(d, code, [f"{x}_TODAY_RUN_HOURS" for x in pumps]) if pumps else {}
        st = {x: d.tag(code, f"{x}_STATUS") for x in pumps}
        pts = d.points([t["num"] for t in st.values() if t]) if pumps else {}
        hours, starts = {}, {}
        for x in pumps:
            runs = _status_runs(pts.get(st[x]["num"], []), d.t1) if st[x] else {}
            hours[x] = {day: h for day in d.days if (h := hrs.get(f"{x}_TODAY_RUN_HOURS", {}).get(day)) is not None}
            starts[x] = {day: runs[day]["starts"] for day in d.days if day in runs}
        out.append({"site": code, "name": s["name"], "volume": volume, "energy": energy, "pumps": pumps, "hours": hours, "starts": starts,
                    "full": bool(pumps), "kind": "Pumps, flow and energy" if pumps else "Flow meter only"})
    return out


def _pump_hours_by_day(st: dict) -> dict[date, float]:
    days = {day for h in st["hours"].values() for day in h}
    return {day: sum(h.get(day, 0) for h in st["hours"].values()) for day in days}


def _ph_hours(d: Data, p: dict) -> dict:
    summ, daily = [], []
    for st in _stations(d):
        for x in st["pumps"]:
            h, s = st["hours"][x], st["starts"][x]
            summ.append({"station": st["name"], "pump": x.replace("P", "Pump "), "days": sum(1 for v in h.values() if v > 0),
                         "hours": _r(sum(h.values()), 1) if h else None, "starts": sum(s.values()) if s else None,
                         "avg": _r(sum(v for v in h.values() if v > 0) / max(1, sum(1 for v in h.values() if v > 0)), 1) if h else None})
            for day in d.days:
                if day in h or day in s:
                    daily.append({"day": _fmt_day(day), "station": st["name"], "pump": x.replace("P", "Pump "), "hours": _r(h.get(day), 2), "starts": s.get(day)})
    return {"kpis": [kpi("Pumps recorded", len(summ)), kpi("Pumps that ran", sum(1 for r in summ if (r["hours"] or 0) > 0), None, None, "good"),
                     kpi("Total running hours", total(r["hours"] for r in summ), "h"), kpi("Total starts", sum(r["starts"] or 0 for r in summ))],
            "chart": chart("bar", "pump", [("hours", "Running hours")], [{**r, "pump": f"{r['station'][:14]} {r['pump']}"} for r in summ if r["hours"]], "h",
                           "Running hours per pump"),
            "tables": [table("Pump summary", [col("station", "Pump house"), col("pump", "Pump"), col("days", "Days running", None, True),
                                              col("hours", "Running hours", "h", True), col("avg", "Average per running day", "h", True),
                                              col("starts", "Starts", None, True)], summ, None if summ else "No pump signals are recorded."),
                       table("Daily record", [col("day", "Day"), col("station", "Pump house"), col("pump", "Pump"), col("hours", "Running hours", "h", True),
                                              col("starts", "Starts", None, True)], daily)],
            "notes": ["Running hours come from each pump's daily run-hours counter. Starts are counted from changes in the pump status signal.",
                      "Pump houses with no pump signals are not listed."]}


@report(52, 6, "Pump Operating Status vs Actual Delivery Report", "Identify operating pumps that are not delivering expected water", status="partial",
        needs="Pump status and run-hours signals at Aravinda and Bugga pump houses")
def r_ph_idle(d: Data, p: dict) -> dict:
    rows, checked = [], 0
    for st in _stations(d):
        if not st["full"]:
            continue
        checked += 1
        hrs = _pump_hours_by_day(st)
        for day in d.days:
            h, v = hrs.get(day), st["volume"].get(day)
            if h is None and v is None:
                continue
            finding = ("Pumps ran but the flow meter read zero" if h and h > 0 and v is not None and v <= 0 else
                       "Pumps ran but there is no flow reading" if h and h > 0 and v is None else
                       "Flow measured but the pumps show no running hours" if v and v > 0 and h is not None and h <= 0 else None)
            if finding:
                rows.append({"day": _fmt_day(day), "station": st["name"], "hours": _r(h, 1), "m3": _r(v), "finding": finding})
    return {"kpis": [kpi("Stations checked", f"{checked}", None, "with pump and flow signals"),
                     kpi("Days with a mismatch", len(rows), None, None, "bad" if rows else "good"),
                     kpi("Stations affected", len({r["station"] for r in rows}))],
            "chart": chart("bar", "station", [("n", "Days")], [{"station": k, "n": v} for k, v in Counter(r["station"] for r in rows).items()], None, "Mismatch days by station") if rows else None,
            "tables": [table("Days where pumps and flow disagree", [col("day", "Day"), col("station", "Pump house"), col("hours", "Pump hours", "h", True),
                                                                   col("m3", "Water pumped", "m³", True), col("finding", "Finding")], rows,
                             None if rows else "Pump hours and flow agree on every day with readings."),
                       _gap_table("Not available for every pump house", ("Aravinda: pump status and run hours", "Bugga: pump status and run hours"))],
            "notes": ["A mismatch points to a faulty flow meter, a closed valve or a faulty run-hours counter; the report does not say which.",
                      "Only pump houses with both pump and flow signals are checked."]}


@report(46, 6, "Pump Trip & Shutdown Report", "Track pump trips and unexpected shutdowns", status="partial",
        needs="Pump trip signals at the pump houses (recorded only at the WTP)")
def r_ph_faults(d: Data, p: dict) -> dict:
    alerts = _alerts(d, rules=("PUMP_TRIP", "POWER_NO_FLOW", "ENERGY_PER_M3_HIGH", "SUMP_LOW"))
    trips = [{"pump": f"WTP pump {n}", "trips": sum((v["trips"] or 0) for v in days.values()), "days": sum(1 for v in days.values() if (v["trips"] or 0) > 0)}
             for n, days in _cwph(d).items() if days]
    by = Counter(a["rule"] for a in alerts)
    return {"kpis": [kpi("Pump-related alerts", len(alerts), None, None, "bad" if alerts else "good"),
                     kpi("Still active", sum(a["status"] != "cleared" for a in alerts)), kpi("WTP pump trips", sum(t["trips"] for t in trips), None, "only the WTP has trip signals")],
            "chart": chart("bar", "rule", [("n", "Alerts")], [{"rule": k, "n": v} for k, v in by.items()], None, "Alerts by rule") if by else None,
            "tables": [table("Alerts", ALERT_COLS, _alert_rows(alerts), None if alerts else "No pump alert in this period."),
                       table("WTP pump trips", [col("pump", "Pump"), col("trips", "Trips", None, True), col("days", "Days with a trip", None, True)], trips,
                             None if trips else "No WTP pump signals in this period."),
                       _gap_table("Trip signals not recorded", ("Pump house trip signals", "Motor overload and phase failure"))],
            "notes": ["Alerts come from the WaterGrid alert rules for pump trips, power with no flow, high energy per m³ and low sump level."]}


@report(49, 6, "Pump Hydraulic Efficiency Report", "Evaluate pumping efficiency where measurements permit", status="needs_data",
        needs="Motor current, voltage, discharge head, pump curves and rated duty")
def r_ph_efficiency(d: Data, p: dict) -> dict:
    sts = _stations(d)
    rows = []
    for st in sts:
        both = [day for day in d.days if st["energy"].get(day) is not None and (st["volume"].get(day) or 0) > 0]
        rows.append({"station": st["name"], "kwh_m3": round(sum(st["energy"][x] for x in both) / sum(st["volume"][x] for x in both), 3) if both else None,
                     "eff": NOT_RECORDED, "curve": NOT_RECORDED})
    return {"kpis": [kpi("Pumps with an efficiency figure", 0, None, "needs current, voltage and head", "warn"),
                     kpi("Stations with kWh per m³", sum(1 for r in rows if r["kwh_m3"] is not None), f"of {len(rows)}")],
            "chart": None,
            "tables": [table("Pump house performance", [col("station", "Pump house"), col("kwh_m3", "Measured kWh per m³", None, True), col("eff", "Pump efficiency"), col("curve", "Duty point on curve")], rows),
                       _gap_table("Inputs needed", ("Motor current and voltage", "Power factor", "Discharge head (from pressure at the pump)", "Rated flow, head and efficiency", "Manufacturer pump curve"))],
            "notes": ["Efficiency needs electrical and hydraulic inputs that WaterGrid does not record, so none is calculated. Measured kWh per m³ is shown "
                      "as the nearest real indicator."]}


# ================================================================================================ 7. Reservoirs & Storage Tanks

RESERVOIR_TYPES = ("glbr", "glsr")


def _overflow_limits(d: Data) -> dict[str, float]:
    """Overflow levels per site, from the 'level above' alert rules that name a device (for example GLBR_OVERFLOW_S1)."""
    return {r["site"]: float(r["threshold"]) for r in d.conn.execute(
        """select s.code site, r.threshold from wg.alert_rule r join wg.device dv on dv.vendor_device_id = r.device_code
           join wg.site s on s.id = dv.site_id where r.kind = 'above' and r.quantity = 'level' and r.threshold is not null""").fetchall()}


def _reservoirs(d: Data) -> list[dict]:
    out = []
    for s in d.sites():
        if s["site_type"] in RESERVOIR_TYPES:
            t = next((x for x in d.tags() if x["site"] == s["code"] and x["quantity"] == "level"), None)
            out.append({"site": s["code"], "name": s["name"], "type": s["site_type"].upper(), "tag": t})
    return out


def _is_stuck(r: dict | None) -> bool:
    return bool(r) and int(r["n"]) >= 20 and float(r["hi"]) - float(r["lo"]) <= 0.01


def _res_daily(d: Data) -> tuple[list[dict], dict]:
    rs = _reservoirs(d)
    return rs, d.daily([r["tag"]["num"] for r in rs if r["tag"]], "avg")


def _res_total(days: dict[date, dict]) -> dict | None:
    if not days:
        return None
    n = sum(int(r["n"]) for r in days.values())
    return {"n": n, "lo": min(float(r["lo"]) for r in days.values()), "hi": max(float(r["hi"]) for r in days.values()),
            "avg": sum(float(r["mean"]) * int(r["n"]) for r in days.values()) / n if n else None, "days": len(days)}


def _rs_status(d: Data, p: dict) -> dict:
    rs, daily = _res_daily(d)
    nums = [r["tag"]["num"] for r in rs if r["tag"]]
    latest = {r["tag_num"]: r for r in d.conn.execute(
        """select distinct on (tag_num) tag_num, ts, value from wg.observation where tag_num = any(%s) and ts >= %s and ts < %s and quality & %s = 0
           order by tag_num, ts desc""", (nums, d.t0, d.t1, d.bad)).fetchall()} if nums else {}
    rows = []
    for r in rs:
        days = daily.get(r["tag"]["num"], {}) if r["tag"] else {}
        t = _res_total(days)
        last = latest.get(r["tag"]["num"]) if r["tag"] else None
        stuck = _is_stuck(t and {"n": t["n"], "lo": t["lo"], "hi": t["hi"]})
        rows.append({"name": r["name"], "type": r["type"], "latest": _r(last["value"], 2) if last else None, "at": _ist(last["ts"]) if last else None,
                     "lo": _r(t["lo"], 2) if t else None, "avg": _r(t["avg"], 2) if t else None, "hi": _r(t["hi"], 2) if t else None, "n": t["n"] if t else 0,
                     "status": "No readings in this period" if not t else "Suspected stuck sensor: level never changed - verification pending" if stuck else "Reporting"})
    ok = [r for r in rows if r["status"] == "Reporting"]
    return {"kpis": [kpi("Reservoirs reporting", f"{len(ok)} / {len(rows)}", None, None, "good" if rows and len(ok) == len(rows) else "warn"),
                     kpi("Suspected stuck sensors", sum(r["status"].startswith("Suspected stuck") for r in rows), None, None, "bad" if any(r["status"].startswith("Suspected stuck") for r in rows) else "good"),
                     kpi("No readings", sum(r["status"].startswith("No readings") for r in rows), None, None, "warn" if any(r["status"].startswith("No readings") for r in rows) else "good")],
            "chart": chart("bar", "name", [("avg", "Average level (m)")], [r for r in rows if r["avg"] is not None], "m", "Average level by reservoir"),
            "tables": [table("Reservoir levels", [col("name", "Reservoir"), col("type", "Type"), col("latest", "Latest level", "m", True), col("at", "At (IST)"),
                                                  col("lo", "Min", "m", True), col("avg", "Average", "m", True), col("hi", "Max", "m", True),
                                                  col("n", "Readings", None, True), col("status", "Status")], rows, None if rows else "No reservoir is registered.")],
            "notes": ["Level is the water depth read by the reservoir's level sensor. A level that never changes (for example fixed at 0.01 m) "
                      "is treated as a suspected stuck sensor pending verification, not as an empty tank.", "Capacity is not recorded, so no percentage full is shown (see R058)."]}


def _rs_daily(d: Data, p: dict) -> dict:
    rs, daily = _res_daily(d)
    rows, pivot = [], defaultdict(dict)
    for r in rs:
        for day in d.days:
            x = daily.get(r["tag"]["num"], {}).get(day) if r["tag"] else None
            if x:
                rows.append({"day": _fmt_day(day), "name": r["name"], "lo": _r(float(x["lo"]), 2), "avg": _r(float(x["mean"]), 2), "hi": _r(float(x["hi"]), 2), "n": int(x["n"])})
                pivot[_fmt_day(day)][r["name"]] = _r(float(x["mean"]), 2)
    shown = [r["name"] for r in rs if any(r["name"] in v for v in pivot.values())]
    return {"kpis": [kpi("Reservoirs with readings", len(shown), f"of {len(rs)}", None, "good" if shown else "warn"),
                     kpi("Days with readings", len(pivot), f"of {len(d.days)}"), kpi("Highest level", max((r["hi"] for r in rows), default=None), "m")],
            "chart": chart("line", "day", [(n, n) for n in shown[:6]], [{"day": k, **v} for k, v in pivot.items()], "m", "Average daily level") if pivot else None,
            "tables": [table("Daily level by reservoir", [col("day", "Day"), col("name", "Reservoir"), col("lo", "Min", "m", True), col("avg", "Average", "m", True),
                                                          col("hi", "Max", "m", True), col("n", "Readings", None, True)], rows, None if rows else "No reservoir level readings in this period.")],
            "notes": ["Daily values use the good readings of each IST day. Out-of-range and spike readings are left out. The chart shows up to 6 reservoirs."]}


@report(59, 7, "Reservoir Filling & Depletion Report", "Analyse filling and emptying behaviour")
def r_rs_pattern(d: Data, p: dict) -> dict:
    rs = [r for r in _reservoirs(d) if r["tag"]]
    hourly = _hourly_avg(d, [r["tag"]["num"] for r in rs])
    hours = sorted({h for v in hourly.values() for h in v})
    rows = [{"hour": h.astimezone(IST).strftime("%d %b %H:00"), **{r["name"]: _r(hourly.get(r["tag"]["num"], {}).get(h), 2) for r in rs}} for h in hours]
    summ = []
    for r in rs:
        v = hourly.get(r["tag"]["num"], {})
        hs = sorted(v)
        steps = [(v[b] - v[a]) / ((b - a).total_seconds() / 3600) for a, b in zip(hs, hs[1:]) if b - a <= timedelta(hours=2)]
        up, dn = [s for s in steps if s > 0.005], [s for s in steps if s < -0.005]
        if v:
            summ.append({"name": r["name"], "hours": len(hs), "up": len(up), "down": len(dn), "steady": len(steps) - len(up) - len(dn),
                         "rise": _r(sum(up) / len(up), 3) if up else None, "fall": _r(sum(dn) / len(dn), 3) if dn else None})
    return {"kpis": [kpi("Reservoirs with hourly data", len(summ), f"of {len(rs)}", None, "good" if summ else "warn"),
                     kpi("Hours rising", sum(r["up"] for r in summ)), kpi("Hours falling", sum(r["down"] for r in summ))],
            "chart": chart("line", "hour", [(r["name"], r["name"]) for r in rs if any(r["name"] in x and x[r["name"]] is not None for x in rows)][:6], rows, "m", "Hourly average level") if rows else None,
            "tables": [table("Filling and drawdown", [col("name", "Reservoir"), col("hours", "Hours with data", None, True), col("up", "Hours rising", None, True),
                                                      col("down", "Hours falling", None, True), col("steady", "Hours steady", None, True),
                                                      col("rise", "Avg rise", "m/h", True), col("fall", "Avg fall", "m/h", True)], summ,
                             None if summ else "No hourly level readings in this period."),
                       table("Hourly average level (m)", [col("hour", "Hour (IST)")] + [col(r["name"], r["name"], "m", True) for r in rs], rows)],
            "notes": ["Rising or falling means the hourly average moved by more than 5 mm between consecutive hours (gaps over 2 hours are skipped). "
                      f"Hourly reports cover at most {MAX_DAYS_HOURLY} days. Inflow and outflow volumes cannot be separated (see R059)."]}


@report(55, 7, "Reservoir Capacity Utilisation Report", "Compare actual storage with tank capacity", status="needs_data",
        needs="Tank capacity and dimensions for each reservoir")
def r_rs_capacity(d: Data, p: dict) -> dict:
    rs, daily = _res_daily(d)
    rows = []
    for r in rs:
        t = _res_total(daily.get(r["tag"]["num"], {})) if r["tag"] else None
        rows.append({"name": r["name"], "type": r["type"], "cap": NOT_RECORDED, "dim": NOT_RECORDED, "avg": _r(t["avg"], 2) if t else None, "vol": NOT_RECORDED, "util": NOT_RECORDED})
    return {"kpis": [kpi("Reservoirs with a capacity", 0, f"of {len(rows)}", "capacity is not recorded", "warn"), kpi("Reservoirs with level readings", sum(r["avg"] is not None for r in rows), f"of {len(rows)}")],
            "chart": None,
            "tables": [table("Reservoir storage", [col("name", "Reservoir"), col("type", "Type"), col("cap", "Capacity"), col("dim", "Plan area / dimensions"),
                                                   col("avg", "Average level (measured)", "m", True), col("vol", "Volume stored"), col("util", "Utilisation")], rows)],
            "notes": ["A level in metres cannot be turned into litres without the tank's size, so volume and utilisation are not calculated or guessed."]}


@report(56, 7, "Reservoir Inflow & Outflow Report", "Compare incoming and outgoing water", status="needs_data",
        needs="Inlet and outlet flow meters on each reservoir")
def r_rs_balance(d: Data, p: dict) -> dict:
    rs, daily = _res_daily(d)
    pts = d.points([r["tag"]["num"] for r in rs if r["tag"]])
    rows = []
    for r in rs:
        v = pts.get(r["tag"]["num"], []) if r["tag"] else []
        rows.append({"name": r["name"], "inlet": "No meter", "outlet": "No meter", "first": _r(v[0][1], 2) if v else None, "last": _r(v[-1][1], 2) if v else None,
                     "change": _r(v[-1][1] - v[0][1], 2) if len(v) > 1 else None, "vol": NOT_RECORDED})
    return {"kpis": [kpi("Reservoirs with inlet and outlet meters", 0, f"of {len(rows)}", None, "warn"), kpi("Storage change in m³", NOT_RECORDED)],
            "chart": None,
            "tables": [table("Reservoir balance", [col("name", "Reservoir"), col("inlet", "Inlet flow"), col("outlet", "Outlet flow"), col("first", "First level", "m", True),
                                                   col("last", "Last level", "m", True), col("change", "Level change", "m", True), col("vol", "Storage change")], rows)],
            "notes": ["No reservoir has an inlet or outlet meter, so inflow and outflow are not known. Level change is measured; turning it into volume needs tank size."]}


# ================================================================================================ 8. Distribution, Pipeline & Leakage

BULK_LABEL = {"trunk_main": "Trunk main", "branch_line": "Branch line", "municipal_supply": "Municipal supply", "bulk_industrial": "Bulk industrial",
              "housing": "Housing", "office": "Office"}
CONSUMER_TYPES = ("branch_line", "municipal_supply", "bulk_industrial", "housing", "office")   # trunk main only carries water onward
NIGHT_HOURS = range(0, 5)   # 00:00 to 05:00 IST


def _bulk(d: Data, types: tuple[str, ...] = tuple(BULK_LABEL)) -> tuple[list[dict], dict]:
    pts = [x for x in d.supply_points() if x["site_type"] in types]
    return pts, supply_daily(d, pts)


def _hourly_vol(d: Data, pts: list[dict]) -> dict[str, dict[datetime, float]]:
    codes = {x["code"] for x in pts}
    tags = [t for t in d.tags() if t["site"] in codes]
    hv = {t["site"]: t["num"] for t in tags if t["code"] == "HOURLY_VOLUME"}
    fr = {t["site"]: t["num"] for t in tags if t["code"] == "FLOW_RATE"}
    h, f = d.hourly(list(hv.values())), d.flow(list(fr.values()), "hour")
    out = {}
    for x in pts:
        c = x["code"]
        if c in hv and h.get(hv[c]):
            out[c] = dict(h[hv[c]])
        elif c in fr and f.get(fr[c]):
            out[c] = {k: v["vol"] for k, v in f[fr[c]].items()}
    return out


def _consumer_balance(d: Data) -> tuple[list[dict], list[dict], list[dict], int]:
    """Daily WTP output against the sum of the consumer meters that reported."""
    pts, daily = _bulk(d, CONSUMER_TYPES)
    prod = _real_production(d)
    rows = []
    for day in d.days:
        got = [daily[x["code"]][day]["m3"] for x in pts if day in daily[x["code"]]]
        a = prod.get(day)
        if a is None and not got:
            continue
        sold = sum(got) if got else None
        full = len(got) == len(pts)
        diff = a - sold if a is not None and sold is not None else None
        rows.append({"day": _fmt_day(day), "prod": _r(a), "sold": _r(sold), "n": len(got), "of": len(pts), "diff": _r(diff), "diff_pct": pct(diff, a), "full": full,
                     "status": ("Treated water reading missing" if a is None else "No delivery meter reported" if sold is None else
                                "Incomplete: only " f"{len(got)} of {len(pts)} meters reported" if not full else "All meters reported")})
    return pts, daily, rows, len(pts)


def _ds_summary(d: Data, p: dict) -> dict:
    pts, daily = _bulk(d)
    last = d.last_readings()
    rows = []
    for x in pts:
        v = daily[x["code"]]
        peak = max(v.items(), key=lambda kv: kv[1]["m3"] or 0) if v else None
        m3 = sum(r["m3"] for r in v.values() if r["m3"] is not None)
        rows.append({"name": x["name"], "type": BULK_LABEL[x["site_type"]], "days": len(v), "m3": _r(m3) if v else None, "avg": _r(m3 / len(v)) if v else None,
                     "peak": _fmt_day(peak[0]) if peak else None, "method": next(iter(v.values()))["method"] if v else None,
                     "last": _ist(last[x["code"]]) if x["code"] in last else "No reading",
                     "status": "Reporting" if v else "No readings in this period"})
    delivered = total(r["m3"] for r, x in zip(rows, pts) if x["site_type"] in CONSUMER_TYPES)
    ok = [r for r in rows if r["status"] == "Reporting"]
    return {"kpis": [kpi("Meters reporting", f"{len(ok)} / {len(rows)}", None, None, "good" if rows and len(ok) == len(rows) else "warn"),
                     kpi("Delivered to consumers", delivered, "m³", "excludes the trunk main, which carries water onward"),
                     kpi("Largest meter", max(ok, key=lambda r: r["m3"] or 0)["name"] if ok else None)],
            "chart": chart("bar", "name", [("m3", "Water (m³)")], [r for r in rows if r["m3"]], "m³", "Water through each meter"),
            "tables": [table("Meters", [col("name", "Meter"), col("type", "Type"), col("days", "Days", None, True), col("m3", "Water", "m³", True), col("avg", "Average per day", "m³", True),
                                        col("peak", "Peak day"), col("method", "Method"), col("last", "Last reading (IST)"), col("status", "Status")], rows,
                             None if rows else "No bulk or trunk meter is registered.")],
            "notes": ["Daily volume uses the best meter available: the Mirrant daily total, else the sum of hourly totals, else the flow rate integrated over time.",
                      "The trunk main is listed but is not added to the delivered total, because the water it carries is delivered by the other meters."]}


def _ds_types(d: Data, p: dict) -> dict:
    pts, daily = _bulk(d, CONSUMER_TYPES)
    classes = sorted({BULK_LABEL[x["site_type"]] for x in pts})
    by_day = []
    for day in d.days:
        r, hit = {"day": _fmt_day(day)}, False
        for c in classes:
            vs = [daily[x["code"]][day]["m3"] for x in pts if BULK_LABEL[x["site_type"]] == c and day in daily[x["code"]]]
            r[c] = _r(sum(vs)) if vs else None
            hit = hit or bool(vs)
        if hit:
            r["total"] = total(r[c] for c in classes)
            by_day.append(r)
    summ = [{"cls": c, "meters": sum(1 for x in pts if BULK_LABEL[x["site_type"]] == c), "m3": total(r[c] for r in by_day)} for c in classes]
    grand = sum(r["m3"] or 0 for r in summ)
    for r in summ:
        r["share"] = pct(r["m3"], grand) if grand else None
    return {"kpis": [kpi("Delivered to consumers", total(r["m3"] for r in summ), "m³", None, "good" if grand else "warn"),
                     kpi("Largest consumer type", max(summ, key=lambda r: r["m3"] or 0)["cls"] if grand else None),
                     kpi("Days with deliveries", len(by_day), f"of {len(d.days)}")],
            "chart": chart("stacked", "day", [(c, c) for c in classes], by_day, "m³", "Daily delivery by consumer type") if by_day else None,
            "tables": [table("Share by consumer type", [col("cls", "Consumer type"), col("meters", "Meters", None, True), col("m3", "Water", "m³", True), col("share", "Share", "%", True)], summ),
                       table("Daily delivery (m³)", [col("day", "Day")] + [col(c, c, "m³", True) for c in classes] + [col("total", "Total", "m³", True)], by_day,
                             None if by_day else "No consumer meter readings in this period.")],
            "notes": ["Consumer types follow the site type (branch line, municipal, bulk industrial, housing, office). Blank means the meter had no reading that day, not zero."]}


def _line_report(d: Data, types: tuple[str, ...], what: str) -> dict:
    pts, daily = _bulk(d, types)
    tags = {t["site"]: t for t in d.tags() if t["code"] == "FLOW_RATE" and t["site"] in {x["code"] for x in pts}}
    flows = d.points([t["num"] for t in tags.values()])
    rate = d.flow([t["num"] for t in tags.values()], "day")
    rows, stops = [], []
    for x in pts:
        t = tags.get(x["code"])
        ints = interruptions(flows.get(t["num"], []), d.t0, d.t1) if t else []
        for i in ints:
            stops.append({"name": x["name"], "start": _ist(i["start"]), "end": _ist(i["end"]), "hours": _r(i["hours"], 2), "cause": i["cause"], "_s": i["start"]})
        for day in d.days:
            v = daily[x["code"]].get(day)
            if v:
                n = [i for i in ints if i["start"].astimezone(IST).date() == day]
                r = rate.get(t["num"], {}).get(day) if t else None
                rows.append({"day": _fmt_day(day), "name": x["name"], "m3": _r(v["m3"]), "avg": _r(float(r["vol"]) / (float(r["covered"]) / 3600), 1) if r and r.get("covered") else None,
                             "stops": len(n), "stop_h": _r(sum(i["hours"] for i in n), 2)})
    stops.sort(key=lambda r: r["_s"])
    for r in stops:
        r.pop("_s")
    return {"kpis": [kpi(f"{what} metered", len(pts), None, None, "good" if pts else "warn"), kpi("Water delivered", total(r["m3"] for r in rows), "m³"),
                     kpi("Interruptions", len(stops), None, "no flow for 30 min or more", "bad" if stops else "good"), kpi("Hours without flow", total(r["hours"] for r in stops), "h")],
            "chart": chart("bar", "day", [("m3", "Water (m³)")], rows, "m³", "Daily volume") if len({r["name"] for r in rows}) == 1 else
            chart("bar", "name", [("m3", "Water (m³)")], [{"name": n, "m3": sum(r["m3"] or 0 for r in rows if r["name"] == n)} for n in dict.fromkeys(r["name"] for r in rows)], "m³", "Water by meter") if rows else None,
            "tables": [table("Daily flow", [col("day", "Day"), col("name", "Meter"), col("m3", "Water", "m³", True), col("avg", "Avg flow while flowing", "m³/h", True),
                                            col("stops", "Interruptions", None, True), col("stop_h", "Hours without flow", "h", True)], rows,
                             None if rows else f"No {what.lower()} readings in this period."),
                       table("Interruptions", [col("name", "Meter"), col("start", "From (IST)"), col("end", "To (IST)"), col("hours", "Duration", "h", True), col("cause", "Cause")], stops,
                             None if stops else "No interruption in this period.")],
            "notes": ["An interruption is flow at or below 1 m³/h for 30 minutes or more, or no readings for more than 15 minutes (shown as 'no data'). "
                      "A 'no data' period may be a communication gap, not a real stop."]}


@report(62, 8, "Branch Pipeline Flow Report", "Analyse water movement across distribution branches")
def r_ds_branch(d: Data, p: dict) -> dict:
    return _line_report(d, ("branch_line",), "Branch lines")


def _ds_balance(d: Data, p: dict) -> dict:
    pts, daily, rows, n = _consumer_balance(d)
    full = [r for r in rows if r["full"] and r["diff"] is not None]
    return {"kpis": [kpi("Treated water produced", total(r["prod"] for r in rows), "m³"), kpi("Delivered through meters", total(r["sold"] for r in rows), "m³"),
                     kpi("Days with every meter reporting", f"{len(full)} / {len(rows)}", None, None, "good" if rows and len(full) == len(rows) else "warn")],
            "chart": chart("bar", "day", [("prod", "Produced (m³)"), ("sold", "Delivered (m³)")], rows, "m³", "Produced vs delivered"),
            "tables": [table("Daily balance", [col("day", "Day"), col("prod", "Treated water produced", "m³", True), col("sold", "Delivered (metered)", "m³", True),
                                               col("n", "Meters reporting", None, True), col("of", "Of", None, True), col("diff", "Difference", "m³", True),
                                               col("diff_pct", "Difference", "%", True), col("status", "Status")], rows, None if rows else "No production or delivery readings in this period."),
                       table("Meters counted as deliveries", [col("name", "Meter"), col("type", "Type")], [{"name": x["name"], "type": BULK_LABEL[x["site_type"]]} for x in pts])],
            "notes": ["Produced = the WTP clear water outlet counter. Delivered = the sum of the branch line, municipal, industrial, housing and office meters.",
                      "The difference also contains unmetered use, storage change, meter error and any leakage. Whether a branch line feeds a meter that is also "
                      "counted is not recorded, so double counting cannot be ruled out. Do not read the difference as leakage."]}


def _ds_unaccounted(d: Data, p: dict) -> dict:
    pts, daily, rows, n = _consumer_balance(d)
    full = [r for r in rows if r["full"] and r["diff"] is not None and r["prod"]]
    prod, sold = sum(r["prod"] for r in full), sum(r["sold"] for r in full)
    per = [{"name": x["name"], "type": BULK_LABEL[x["site_type"]], "days": len(daily[x["code"]]), "m3": total(v["m3"] for v in daily[x["code"]].values()),
            "share": pct(sum(v["m3"] or 0 for v in daily[x["code"]].values()), sold) if sold else None} for x in pts]
    return {"kpis": [kpi("Unaccounted water (complete days)", _r(prod - sold) if full else None, "m³", f"{len(full)} days with every meter", "neutral" if full else "warn"),
                     kpi("As share of production", pct(prod - sold, prod) if full else None, "%"),
                     kpi("Days usable", f"{len(full)} / {len(rows)}", None, "every meter reported", "good" if rows and len(full) == len(rows) else "warn")],
            "chart": chart("line", "day", [("diff_pct", "Unaccounted (%)")], [r for r in full], "%", "Unaccounted water share, complete days"),
            "tables": [table("Complete days", [col("day", "Day"), col("prod", "Produced", "m³", True), col("sold", "Delivered", "m³", True), col("diff", "Unaccounted", "m³", True),
                                               col("diff_pct", "Of production", "%", True)], full, None if full else "No day had every consumer meter reporting."),
                       table("Meter contribution (complete days only is not applied here)", [col("name", "Meter"), col("type", "Type"), col("days", "Days", None, True),
                                                                                           col("m3", "Water", "m³", True), col("share", "Share of delivered", "%", True)], per),
                       _gap_table("Needed for a leakage estimate", ("Unmetered consumption", "Number of connections", "Storage change", "Meter accuracy tests"))],
            "notes": ["Only days when every consumer meter reported are used, so a missing meter is not mistaken for lost water.",
                      "'Unaccounted' is production minus metered delivery. It is an indicator that needs review, not a measured leak, and includes unmetered use, "
                      "storage change and meter error."]}


@report(67, 8, "Minimum Night Flow Analysis Report", "Investigate abnormal night-time flow", status="partial",
        needs="Number of connections and legitimate night use at each meter")
def r_ds_night(d: Data, p: dict) -> dict:
    pts, _ = _bulk(d, CONSUMER_TYPES)
    hv = _hourly_vol(d, pts)
    rows = []
    for x in pts:
        v = hv.get(x["code"], {})
        for day in d.days:
            hrs = {h.astimezone(IST).hour: val for h, val in v.items() if h.astimezone(IST).date() == day}
            night = [hrs[h] for h in NIGHT_HOURS if h in hrs]
            if len(night) >= 3 and len(hrs) >= 18:
                avg = sum(hrs.values()) / len(hrs)
                rows.append({"day": _fmt_day(day), "name": x["name"], "type": BULK_LABEL[x["site_type"]], "night": _r(min(night), 2), "avg": _r(avg, 2),
                             "ratio": pct(min(night), avg), "hrs": len(hrs)})
    by_meter = defaultdict(list)
    for r in rows:
        by_meter[r["name"]].append(r["ratio"] or 0)
    summ = [{"name": k, "days": len(v), "ratio": _r(sum(v) / len(v))} for k, v in by_meter.items()]
    return {"kpis": [kpi("Meters analysed", len(summ), f"of {len(pts)}", None, "good" if summ else "warn"), kpi("Meter-days analysed", len(rows)),
                     kpi("Highest night-to-average ratio", max((r["ratio"] for r in rows if r["ratio"] is not None), default=None), "%")],
            "chart": chart("bar", "name", [("ratio", "Night min as % of average hour")], summ, "%", "Night flow ratio by meter") if summ else None,
            "tables": [table("Night flow by meter", [col("name", "Meter"), col("days", "Days analysed", None, True), col("ratio", "Avg night ÷ avg hour", "%", True)], summ,
                             None if summ else "No consumer meter has enough hourly readings for night flow in this period."),
                       table("Daily night flow", [col("day", "Day"), col("name", "Meter"), col("type", "Type"), col("night", "Lowest night hour", "m³", True),
                                                  col("avg", "Average hour", "m³", True), col("ratio", "Night ÷ average", "%", True), col("hrs", "Hours with data", None, True)], rows)],
            "notes": ["Night flow = the lowest hourly volume between 00:00 and 05:00 IST. A day is used only with at least 3 night hours and 18 hours in all.",
                      "A high ratio can mean leakage, but also legitimate night use (industry, tank filling). WaterGrid cannot tell which, so no leak is declared."]}


@report(63, 8, "Pipeline Pressure Monitoring Report", "Identify high-pressure and low-pressure conditions", status="needs_data",
        needs="Pressure sensors on the distribution network and their locations")
def r_ds_pressure(d: Data, p: dict) -> dict:
    tags = [t for t in d.tags() if t["quantity"] == "pressure"]
    pr = _daily_pos(d, [t["num"] for t in tags])
    rows = []
    for t in tags:
        v = [r for (n, day), r in pr.items() if n == t["num"]]
        rows.append({"point": f"{t['site_name']}: {t['device_name']}", "where": "Pump discharge" if t["site_type"] in ("pump_house", "wtp") else "Plant / intake", "days": len(v),
                     "avg": _r(sum(float(r["av"]) * int(r["n"]) for r in v) / sum(int(r["n"]) for r in v), 2) if v else None, "max": _r(max((float(r["mx"]) for r in v), default=None), 2)})
    net = [{"point": x, "avg": NOT_RECORDED, "max": NOT_RECORDED} for x in ("Distribution mains", "Branch line ends", "Reservoir outlets", "Village tail ends")]
    return {"kpis": [kpi("Network pressure points", 0, None, "pressure is measured only at pumps", "warn"), kpi("Pump and plant pressure points", len([r for r in rows if r["days"]]), f"of {len(rows)}")],
            "chart": None,
            "tables": [table("Network pressure", [col("point", "Location"), col("avg", "Average"), col("max", "Max")], net),
                       table("Pressure measured at pumps and the plant", [col("point", "Sensor"), col("where", "Position"), col("days", "Days", None, True),
                                                                          col("avg", "Average while above zero", "bar", True), col("max", "Max", "bar", True)], rows)],
            "notes": ["The distribution network has no pressure sensors, so no pressure profile can be drawn. Pressures at pump discharges are real but do not "
                      "describe what customers receive."]}


@report(70, 8, "Leakage Repair & Water Recovery Report", "Measure improvements after confirmed leakage repairs", status="needs_data",
        needs="Leak and burst reports, repair work orders and the asset register")
def r_ds_leaks(d: Data, p: dict) -> dict:
    inc = d.conn.execute(
        """select i.ref, i.title, i.category, i.status, i.created_at, s.name site from wg.incident i left join wg.site s on s.id = i.site_id
           where i.created_at >= %s and i.created_at < %s
             and (i.title ilike any(array['%%leak%%', '%%burst%%', '%%pipeline%%']) or i.description ilike any(array['%%leak%%', '%%burst%%', '%%pipeline%%']))
           order by i.created_at""",
        (d.t0, d.t1)).fetchall()
    rows = [{"ref": i["ref"], "title": i["title"], "site": i["site"] or "-", "category": i["category"], "status": i["status"], "at": _ist(i["created_at"])} for i in inc]
    return {"kpis": [kpi("Leak records", len(rows), None, "incidents mentioning a leak, burst or pipeline", "neutral" if rows else "warn"), kpi("Repair work orders", NOT_RECORDED),
                     kpi("Pipeline length and age", NOT_RECORDED)],
            "chart": None,
            "tables": [table("Incidents about leaks or pipelines", [col("ref", "Incident"), col("title", "Title"), col("site", "Site"), col("category", "Category"),
                                                                    col("status", "Status"), col("at", "Opened (IST)")], rows, None if rows else "No leak, burst or pipeline incident was opened in this period."),
                       _gap_table("Not recorded in WaterGrid", ("Leak location and size", "Repair date and cost", "Valve operations", "Pipeline length, diameter and material", "Hydrant register"))],
            "notes": ["WaterGrid has no leak detection or asset records. Only incidents that staff opened and described as a leak, burst or pipeline problem are listed."]}





# ================================================================================================ official catalogue (Master Reports Module PDF), categories 5-8

# ---- 5. Water Quality & Safety
@report(33, 5, "Raw Water Quality Report", "Monitor raw water quality parameters")
def r_q_rawwater(d: Data, p: dict) -> dict:
    return _q_raw(d, p)


@report(34, 5, "Treated Water Quality Report", "Monitor quality at the treatment outlet")
def r_q_treated(d: Data, p: dict) -> dict:
    q = {code: quality_daily(d, CLEAR_ANALYSER, code) for code, *_ in QUALITY_PARAMS}

    def stat(code, day):
        r = q[code].get(day)
        if not r:
            return None, None, None
        return (r.get("plo"), r.get("pavg"), r.get("phi")) if code == "CHLORINE" else (r["lo"], r["mean"], r["hi"])

    rows = []
    for day in d.days:
        if any(day in q[c] for c in q):
            row = {"day": _fmt_day(day)}
            for code, k in (("PH", "ph"), ("TURBIDITY", "t"), ("CHLORINE", "c")):
                lo, av, hi = stat(code, day)
                row.update({f"{k}_lo": _r(lo, 2), f"{k}_av": _r(av, 2), f"{k}_hi": _r(hi, 2)})
            rows.append(row)
    tot = {c: _param_totals(q[c], c, d) for c in q}
    return {"kpis": [kpi("Average treated pH", _r(tot["PH"]["avg"], 2)), kpi("Average treated turbidity", _r(tot["TURBIDITY"]["avg"], 2), "NTU"),
                     kpi("Average residual chlorine", _r(tot["CHLORINE"]["avg"], 2), "mg/L"),
                     kpi("Days with readings", len(rows), f"of {len(d.days)}", None, "good" if rows else "warn")],
            "chart": chart("line", "day", [("t_av", "Turbidity average (NTU)"), ("c_av", "Chlorine average (mg/L)")], rows, None, "Treated turbidity and chlorine"),
            "tables": [table("Daily treated water quality", [col("day", "Day")] + [col(f"{k}_{s}", f"{n} {l}", u, True)
                                                                                    for k, n, u in (("ph", "pH", None), ("t", "Turbidity", "NTU"), ("c", "Chlorine", "mg/L"))
                                                                                    for s, l in (("lo", "min"), ("av", "avg"), ("hi", "max"))], rows,
                             None if rows else "No clear water analyser readings in this period.")],
            "notes": ["Source: the clear water analyser at the WTP outlet. Compliance against limits is in R038.",
                      f"Chlorine readings above {CHLORINE_PLAUSIBLE_MAX:g} mg/L are implausible and are left out, pending verification by the water-quality team."]}


@report(37, 5, "Residual Chlorine Monitoring Report", "Monitor residual chlorine readings")
def r_q_chlorine(d: Data, p: dict) -> dict:
    return r_wtp_chlorine(d, p)


@report(38, 5, "Water Quality Parameter Compliance Report", "Compare validated readings against approved limits")
def r_q_compliance(d: Data, p: dict) -> dict:
    res, ep = _q_summary(d, p), _q_episodes(d, p)
    res["tables"].append(ep["tables"][0])
    res["notes"].append(ep["notes"][1])
    return res


@report(40, 5, "Water Contamination Risk & Incident Report", "Track suspected contamination and confirmed incidents", status="partial",
        needs="Laboratory confirmation of contamination and the villages affected")
def r_q_contam(d: Data, p: dict) -> dict:
    res, ep = _q_alerts(d, p), _q_episodes(d, p)
    e = ep["tables"][0]
    res["tables"] += [table("Treated water outside the limits (suspected risk)", e["columns"], e["rows"], e["note"]),
                      _gap_table("Confirmed contamination", ("Laboratory confirmation", "Villages affected", "Corrective action and approval"))]
    res["kpis"] = res["kpis"][:3] + [kpi("Suspected-risk periods", len(e["rows"]), None, "treated water outside a limit", "bad" if e["rows"] else "good")]
    res["notes"].append("A suspected risk is a period when treated pH, turbidity or chlorine was outside its limit. It is not a confirmed contamination: "
                        "confirmation needs laboratory evidence, which is not recorded.")
    return res


@report(41, 5, "Water Quality Retesting & Restoration Report", "Document retesting and authorised restoration approvals", status="needs_data",
        needs="Retest results and restoration approvals for water quality incidents")
def r_q_retest(d: Data, p: dict) -> dict:
    inc = d.conn.execute(
        """select i.ref, i.title, i.status, i.created_at, i.closed_at, i.approved_by, s.name site from wg.incident i left join wg.site s on s.id = i.site_id
           where i.category = 'water_quality' and i.created_at >= %s and i.created_at < %s order by i.created_at""", (d.t0, d.t1)).fetchall()
    rows = [{"ref": i["ref"], "title": i["title"], "site": i["site"] or "-", "status": i["status"], "opened": _ist(i["created_at"]),
             "closed": _ist(i["closed_at"]) if i["closed_at"] else "Open", "approved": i["approved_by"] or "Not approved", "retest": NOT_RECORDED} for i in inc]
    return {"kpis": [kpi("Water quality incidents", len(rows)), kpi("Closed", sum(r["closed"] != "Open" for r in rows)),
                     kpi("With an approver recorded", sum(r["approved"] != "Not approved" for r in rows)), kpi("Retest results recorded", 0, None, None, "warn")],
            "chart": None,
            "tables": [table("Water quality incidents", [col("ref", "Incident"), col("title", "Title"), col("site", "Site"), col("status", "Status"), col("opened", "Opened (IST)"),
                                                         col("closed", "Closed (IST)"), col("approved", "Approved by"), col("retest", "Retest result")], rows,
                             None if rows else "No water quality incident was opened in this period."),
                       _gap_table("Not recorded in WaterGrid", ("Retest sample date and result", "Retest laboratory", "Restoration approval for supply"))],
            "notes": ["Incident status, closing time and approver are real records. Retest results and restoration approvals are not stored, so none is shown."]}


# ---- 6. Pump Houses & IPS
@report(43, 6, "Pump-wise Operating Status Report", "Pump ON/OFF and operating availability")
def r_ph_status(d: Data, p: dict) -> dict:
    sts = _stations(d)
    tags = {(s["site"], x): d.tag(s["site"], f"{x}_STATUS") for s in sts for x in s["pumps"]}
    pts = d.points([t["num"] for t in tags.values() if t])
    rows = []
    for s in sts:
        for x in s["pumps"]:
            t, h = tags[(s["site"], x)], s["hours"][x]
            last = (pts.get(t["num"]) or [None])[-1] if t else None
            rows.append({"station": s["name"], "pump": x.replace("P", "Pump "), "state": ("ON" if last[1] > 0 else "OFF") if last else "No reading",
                         "at": _ist(last[0]) if last else None, "hours": _r(sum(h.values()), 1) if h else None, "days": len(h),
                         "share": pct(sum(h.values()), 24 * len(h)) if h else None})
    on = sum(r["state"] == "ON" for r in rows)
    shares = [r["share"] for r in rows if r["share"] is not None]
    return {"kpis": [kpi("Pumps with a status signal", sum(r["state"] != "No reading" for r in rows), f"of {len(rows)}", None, "good" if rows else "warn"),
                     kpi("ON at the end of the period", on), kpi("Average share of time running", _r(sum(shares) / len(shares)) if shares else None, "%")],
            "chart": chart("bar", "pump", [("share", "Share of time running (%)")], [{**r, "pump": f"{r['station'][:12]} {r['pump']}"} for r in rows if r["share"] is not None], "%",
                           "Share of time each pump ran"),
            "tables": [table("Pump status", [col("station", "Pump house"), col("pump", "Pump"), col("state", "Last state"), col("at", "Last change seen (IST)"),
                                             col("hours", "Running hours", "h", True), col("days", "Days with counter", None, True),
                                             col("share", "Share of time running", "%", True)], rows, None if rows else "No pump status signals are recorded.")],
            "notes": ["Last state = the newest good reading of the pump status signal in the period. Share of time running = running hours ÷ 24 h for each day "
                      "that has a run-hours reading; it is an on-time share, not a guarantee the pump was healthy.",
                      "Pump houses with no pump signals (Aravinda, Bugga) are not listed."]}


@report(44, 6, "Pump Running Hours Report", "Daily, monthly and cumulative operating hours")
def r_ph_hours_report(d: Data, p: dict) -> dict:
    res = _ph_hours(d, p)
    life = {(r["site"], r["code"]): r["v"] for r in d.conn.execute(
        """select distinct on (t.num) s.name site, t.code, o.value v from wg.tag t join wg.device dv on dv.id = t.device_id join wg.site s on s.id = dv.site_id
           join wg.observation o on o.tag_num = t.num where s.site_type = 'pump_house' and t.code ~ '^P[0-9]+_RUN_HOURS$' and t.kind = 'counter' and o.ts < %s and o.quality & %s = 0
           order by t.num, o.ts desc""", (d.t1, d.bad)).fetchall()}
    for r in res["tables"][0]["rows"]:
        r["life"] = _r(life.get((r["station"], "P" + r["pump"].split()[1] + "_RUN_HOURS")), 1)
    res["tables"][0]["columns"].append(col("life", "Cumulative (pump's own counter)", "h", True))
    agg: dict = {}
    for r in res["tables"][1]["rows"]:
        a = agg.setdefault((r["station"], r["pump"], r["day"][3:]), {"station": r["station"], "pump": r["pump"], "month": r["day"][3:], "hours": 0.0, "starts": 0})
        a["hours"] += r["hours"] or 0
        a["starts"] += r["starts"] or 0
    months = [{**a, "hours": _r(a["hours"], 1)} for a in agg.values()]
    res["tables"].insert(1, table("Monthly running hours", [col("station", "Pump house"), col("pump", "Pump"), col("month", "Month"), col("hours", "Running hours", "h", True),
                                                          col("starts", "Starts", None, True)], months))
    res["notes"].append("Cumulative hours are each pump's lifetime run-hours counter at the end of the period, where the pump records one.")
    return res


@report(45, 6, "Pump Start & Stop Frequency Report", "Identify excessive switching")
def r_ph_starts(d: Data, p: dict) -> dict:
    summ, daily = [], []
    for st in _stations(d):
        for x in st["pumps"]:
            s, h = st["starts"][x], st["hours"][x]
            if not s:
                continue
            tot, hrs = sum(s.values()), sum(h.values()) if h else None
            summ.append({"station": st["name"], "pump": x.replace("P", "Pump "), "days": len(s), "starts": tot, "avg": _r(tot / len(s), 1), "max": max(s.values()),
                         "per_start": _r(hrs / tot, 2) if hrs and tot else None})
            daily += [{"day": _fmt_day(day), "station": st["name"], "pump": x.replace("P", "Pump "), "starts": n} for day, n in sorted(s.items())]
    summ.sort(key=lambda r: -r["avg"])
    return {"kpis": [kpi("Pumps with a status signal", len(summ), None, None, "good" if summ else "warn"), kpi("Total starts", sum(r["starts"] for r in summ)),
                     kpi("Most frequent", f"{summ[0]['station'][:18]} {summ[0]['pump']}" if summ else None, None, f"{summ[0]['avg']} starts/day" if summ else None)],
            "chart": chart("bar", "pump", [("avg", "Starts per day")], [{**r, "pump": f"{r['station'][:12]} {r['pump']}"} for r in summ], None, "Average starts per day"),
            "tables": [table("Switching by pump", [col("station", "Pump house"), col("pump", "Pump"), col("days", "Days", None, True), col("starts", "Starts", None, True),
                                                   col("avg", "Average per day", None, True), col("max", "Most in a day", None, True),
                                                   col("per_start", "Hours per start", "h", True)], summ, None if summ else "No pump status signals are recorded."),
                       table("Daily starts", [col("day", "Day"), col("station", "Pump house"), col("pump", "Pump"), col("starts", "Starts", None, True)], daily)],
            "notes": ["Starts are counted from OFF to ON changes in the pump status signal. WaterGrid holds no limit for starts per hour or per day, "
                      "so no pump is declared excessive; compare against the motor maker's limit. A low 'hours per start' means short runs."]}


@report(47, 6, "Pump Discharge Flow Report", "Measure actual water delivery")
def r_ph_flow(d: Data, p: dict) -> dict:
    tags = [t for t in d.tags() if t["site_type"] == "pump_house" and re.fullmatch(r"(FM\d+_)?FLOW_RATE", t["code"])]
    fl = _daily_pos(d, [t["num"] for t in tags], FLOW_ON)
    rows = []
    for st in _stations(d):
        for day in d.days:
            vol = st["volume"].get(day)
            fv = [fl[(t["num"], day)] for t in tags if t["site"] == st["site"] and (t["num"], day) in fl]
            if vol is not None or fv:
                rows.append({"day": _fmt_day(day), "station": st["name"], "m3": _r(vol), "f_avg": _r(sum(float(x["av"]) for x in fv), 1) if fv else None,
                             "f_max": _r(max(float(x["mx"]) for x in fv), 1) if fv else None})
    summ = []
    for name in dict.fromkeys(r["station"] for r in rows):
        rs = [r for r in rows if r["station"] == name]
        fa = [r["f_avg"] for r in rs if r["f_avg"] is not None]
        summ.append({"station": name, "days": len(rs), "m3": total(r["m3"] for r in rs), "f_avg": _r(sum(fa) / len(fa), 1) if fa else None,
                     "f_max": max((r["f_max"] for r in rs if r["f_max"] is not None), default=None)})
    return {"kpis": [kpi("Stations with flow", len(summ), None, None, "good" if summ else "warn"), kpi("Water delivered", total(r["m3"] for r in summ), "m³"),
                     kpi("Highest flow rate", max((r["f_max"] for r in summ if r["f_max"] is not None), default=None), "m³/h")],
            "chart": chart("bar", "station", [("m3", "Water pumped (m³)")], [r for r in summ if r["m3"]], "m³", "Water pumped by station"),
            "tables": [table("Summary by pump house", [col("station", "Pump house"), col("days", "Days", None, True), col("m3", "Water pumped", "m³", True),
                                                       col("f_avg", "Avg flow while pumping", "m³/h", True), col("f_max", "Max flow", "m³/h", True)], summ,
                             None if summ else "No pump house flow readings in this period."),
                       table("Daily record", [col("day", "Day"), col("station", "Pump house"), col("m3", "Water pumped", "m³", True), col("f_avg", "Avg flow", "m³/h", True),
                                              col("f_max", "Max flow", "m³/h", True)], rows)],
            "notes": ["Water pumped = the highest reading of each flow meter's daily volume counter, added across the station's meters (flow-only stations use their "
                      "daily total). Average flow uses readings above 1 m³/h only, so idle time does not lower it."]}


@report(48, 6, "Pump Suction & Discharge Pressure Report", "Compare pumping pressure measurements", status="partial",
        needs="Pump suction pressure transmitters (only discharge pressure is recorded)")
def r_ph_pressure_report(d: Data, p: dict) -> dict:
    pt = {t["num"]: t for t in d.tags() if t["site_type"] == "pump_house" and re.fullmatch(r"PT\d+", t["code"])}
    pr, names = _daily_pos(d, list(pt)), d.site_names()
    daily = []
    for site in sorted({t["site"] for t in pt.values()}):
        for day in d.days:
            v = [pr[(n, day)] for n, t in pt.items() if t["site"] == site and (n, day) in pr]
            if v:
                daily.append({"day": _fmt_day(day), "station": names[site], "avg": _r(sum(float(x["av"]) for x in v) / len(v), 2), "max": _r(max(float(x["mx"]) for x in v), 2),
                              "n": sum(int(x["n"]) for x in v), "suction": NOT_RECORDED})
    summ = []
    for name in dict.fromkeys(r["station"] for r in daily):
        rs = [r for r in daily if r["station"] == name]
        summ.append({"station": name, "days": len(rs), "avg": _r(sum(r["avg"] for r in rs) / len(rs), 2), "max": max(r["max"] for r in rs), "suction": NOT_RECORDED})
    return {"kpis": [kpi("Stations with discharge pressure", len(summ), None, None, "good" if summ else "warn"),
                     kpi("Highest discharge pressure", max((r["max"] for r in summ), default=None), "bar"), kpi("Stations with suction pressure", 0, None, None, "warn")],
            "chart": chart("bar", "station", [("avg", "Average discharge pressure (bar)")], summ, "bar", "Discharge pressure while pumping"),
            "tables": [table("Pressure by pump house", [col("station", "Pump house"), col("days", "Days", None, True), col("avg", "Discharge avg", "bar", True),
                                                        col("max", "Discharge max", "bar", True), col("suction", "Suction pressure")], summ,
                             None if summ else "No pump house pressure readings in this period."),
                       table("Daily discharge pressure", [col("day", "Day"), col("station", "Pump house"), col("avg", "Average", "bar", True), col("max", "Max", "bar", True),
                                                          col("n", "Readings", None, True), col("suction", "Suction")], daily)],
            "notes": ["Discharge pressure averages use readings above zero, so idle periods are left out. No suction pressure sensor is recorded, so suction and the "
                      "pressure rise across the pump are not calculated."]}


@report(50, 6, "Pump Vibration & Condition Monitoring Report", "Identify abnormal equipment behaviour", status="needs_data",
        needs="Vibration sensors and condition-monitoring readings on the pumps")
def r_ph_vibration(d: Data, p: dict) -> dict:
    rows = [{"station": st["name"], "pump": x.replace("P", "Pump "), "vib": NOT_RECORDED, "limit": NOT_RECORDED, "hours": _r(sum(st["hours"][x].values()), 1) if st["hours"][x] else None,
             "starts": sum(st["starts"][x].values()) if st["starts"][x] else None} for st in _stations(d) for x in st["pumps"]]
    return {"kpis": [kpi("Pumps with vibration data", 0, f"of {len(rows)}", None, "warn"), kpi("Total running hours", total(r["hours"] for r in rows), "h")],
            "chart": None,
            "tables": [table("Pump condition", [col("station", "Pump house"), col("pump", "Pump"), col("vib", "Vibration"), col("limit", "Alarm limit"),
                                                col("hours", "Running hours (measured)", "h", True), col("starts", "Starts (measured)", None, True)], rows)],
            "notes": ["No vibration or condition sensor is installed, so abnormal behaviour cannot be identified. Running hours and starts are shown as the only "
                      "real wear indicators."]}


@report(51, 6, "Motor & Bearing Temperature Report", "Monitor equipment temperature trends", status="needs_data",
        needs="Motor winding and bearing temperature sensors")
def r_ph_temperature(d: Data, p: dict) -> dict:
    tags = [t for t in d.tags() if t["quantity"] == "temperature"]
    daily = d.daily([t["num"] for t in tags], "avg") if tags else {}
    rows = [{"day": _fmt_day(day), "sensor": f"{t['site_name']}: {t['name']}", "avg": _r(float(r["mean"]), 1), "max": _r(float(r["hi"]), 1)}
            for t in tags for day, r in sorted(daily.get(t["num"], {}).items())]
    gaps = [{"item": x, "value": NOT_RECORDED} for x in ("Motor winding temperature", "Drive-end bearing temperature", "Non-drive-end bearing temperature")]
    return {"kpis": [kpi("Temperature sensors", len(tags), None, "on pumps or motors: none" if not tags else None, "warn" if not tags else "good"),
                     kpi("Motor and bearing channels", 0, "of 3", None, "warn")],
            "chart": None,
            "tables": [table("Motor and bearing temperature", [col("item", "Item"), col("value", "Value")], gaps),
                       table("Temperature sensors found", [col("day", "Day"), col("sensor", "Sensor"), col("avg", "Average", "°C", True), col("max", "Max", "°C", True)], rows,
                             None if rows else "WaterGrid has no temperature sensor in this period.")],
            "notes": ["No motor or bearing temperature is recorded, so no trend or alarm is shown."]}


# ---- 7. Reservoirs & Storage Tanks
@report(53, 7, "Reservoir Water Level Report", "Monitor GLSR, GLBR, OHSR and other storage levels")
def r_rs_level(d: Data, p: dict) -> dict:
    a, b = _rs_status(d, p), _rs_daily(d, p)
    return {"kpis": a["kpis"], "chart": b["chart"] or a["chart"], "tables": [a["tables"][0], b["tables"][0]], "notes": a["notes"] + b["notes"]}


@report(54, 7, "Reservoir Storage Volume Report", "Calculate stored water using approved tank geometry", status="needs_data",
        needs="Approved tank geometry (shape, dimensions or a level-to-volume table) for each reservoir")
def r_rs_volume(d: Data, p: dict) -> dict:
    rs, daily = _res_daily(d)
    rows = []
    for r in rs:
        t = _res_total(daily.get(r["tag"]["num"], {})) if r["tag"] else None
        rows.append({"name": r["name"], "type": r["type"], "shape": NOT_RECORDED, "dims": NOT_RECORDED, "avg": _r(t["avg"], 2) if t else None,
                     "hi": _r(t["hi"], 2) if t else None, "vol": NOT_RECORDED})
    return {"kpis": [kpi("Reservoirs with approved geometry", 0, f"of {len(rows)}", None, "warn"), kpi("Reservoirs with level readings", sum(r["avg"] is not None for r in rows), f"of {len(rows)}")],
            "chart": None,
            "tables": [table("Stored volume", [col("name", "Reservoir"), col("type", "Type"), col("shape", "Tank shape"), col("dims", "Dimensions"),
                                               col("avg", "Average level (measured)", "m", True), col("hi", "Highest level (measured)", "m", True), col("vol", "Stored volume")], rows)],
            "notes": ["Stored volume needs the approved tank geometry. WaterGrid holds none, so no volume is calculated or guessed. Measured levels are shown."]}


@report(57, 7, "Reservoir Overflow Report", "Identify overflow and associated water loss", status="partial",
        needs="Overflow levels for every reservoir, and a measure of the water lost")
def r_rs_overflow(d: Data, p: dict) -> dict:
    overflow = _overflow_limits(d)
    rs, daily = _res_daily(d)
    pts = d.points([r["tag"]["num"] for r in rs if r["tag"]])
    rows, status = [], []
    for r in rs:
        t = _res_total(daily.get(r["tag"]["num"], {})) if r["tag"] else None
        lim = overflow.get(r["site"])
        stuck = bool(t) and _is_stuck({"n": t["n"], "lo": t["lo"], "hi": t["hi"]})
        status.append({"name": r["name"], "limit": f"{lim:g} m" if lim else NOT_RECORDED, "hi": _r(t["hi"], 2) if t else None,
                       "status": "No overflow level set" if not lim else "No readings in this period" if not t else "Suspected stuck sensor: not assessed" if stuck else "Assessed"})
        if lim and t and not stuck:
            for e in _episodes(pts.get(r["tag"]["num"], []), lambda v: v > lim, lambda v: v - lim, d.t1):
                rows.append({"name": r["name"], "start": _ist(e["start"]), "end": _ist(e["end"]), "hours": _r(e["hours"], 2), "peak": _r(e["worst"], 2), "loss": NOT_RECORDED, "_s": e["start"]})
    rows.sort(key=lambda r: r["_s"])
    for r in rows:
        r.pop("_s")
    return {"kpis": [kpi("Overflow events", len(rows), None, None, "bad" if rows else "good"), kpi("Reservoirs with an overflow level", len(overflow), f"of {len(rs)}", None, "warn" if len(overflow) < len(rs) else "good"),
                     kpi("Water lost to overflow", NOT_RECORDED)],
            "chart": None,
            "tables": [table("Overflow events", [col("name", "Reservoir"), col("start", "From (IST)"), col("end", "To (IST)"), col("hours", "Duration", "h", True),
                                                 col("peak", "Peak level", "m", True), col("loss", "Water lost")], rows, None if rows else "No overflow in this period."),
                       table("Overflow levels used", [col("name", "Reservoir"), col("limit", "Overflow level"), col("hi", "Highest level", "m", True), col("status", "Status")], status)],
            "notes": ["The overflow level comes from the 'level above' alert rule tied to a device (today only GLBR Balappakona, 2.9 m). Other reservoirs are not assessed.",
                      "Water lost cannot be measured without tank size and an overflow meter. A reservoir whose sensor never changes level is not assessed."]}


@report(58, 7, "Low Water Level & Dry Tank Report", "Identify critically low storage conditions")
def r_rs_low(d: Data, p: dict) -> dict:
    low = _rule_threshold(d, "RESERVOIR_LOW", 0.3)
    rs, daily = _res_daily(d)
    pts = d.points([r["tag"]["num"] for r in rs if r["tag"]])
    rows, summ = [], []
    for r in rs:
        t = _res_total(daily.get(r["tag"]["num"], {})) if r["tag"] else None
        stuck = bool(t) and _is_stuck({"n": t["n"], "lo": t["lo"], "hi": t["hi"]})
        eps = [] if not t or stuck else _episodes(pts.get(r["tag"]["num"], []), lambda v: v < low, lambda v: low - v, d.t1)
        summ.append({"name": r["name"], "lowest": _r(t["lo"], 2) if t else None, "events": len(eps), "hours": _r(sum(e["hours"] for e in eps), 2),
                     "status": "No readings in this period" if not t else "Suspected stuck sensor: not assessed" if stuck else "Below the low-level limit" if eps else "Above the low-level limit"})
        rows += [{"name": r["name"], "start": _ist(e["start"]), "end": _ist(e["end"]), "hours": _r(e["hours"], 2), "lowest": _r(e["worst"], 2), "_s": e["start"]} for e in eps]
    rows.sort(key=lambda r: r["_s"])
    for r in rows:
        r.pop("_s")
    return {"kpis": [kpi("Low-level events", len(rows), None, f"below {low:g} m", "bad" if rows else "good"), kpi("Reservoirs affected", sum(1 for s in summ if s["events"]), f"of {len(rs)}"),
                     kpi("Reservoirs not assessed", sum(s["status"].startswith(("Suspected", "No readings")) for s in summ), None, "suspected stuck or silent sensor", "warn")],
            "chart": chart("bar", "name", [("hours", "Hours below limit")], [s for s in summ if s["events"]], "h", "Hours below the low-level limit") if rows else None,
            "tables": [table("Low-level events", [col("name", "Reservoir"), col("start", "From (IST)"), col("end", "To (IST)"), col("hours", "Duration", "h", True),
                                                  col("lowest", "Lowest level", "m", True)], rows, None if rows else "No reservoir fell below the low-level limit."),
                       table("By reservoir", [col("name", "Reservoir"), col("lowest", "Lowest level", "m", True), col("events", "Events", None, True), col("hours", "Hours below limit", "h", True),
                                              col("status", "Status")], summ)],
            "notes": [f"Low level = below the RESERVOIR_LOW alert threshold ({low:g} m). WaterGrid has no separate 'dry tank' level, so a dry tank cannot be told apart from a low one.",
                      "A reservoir whose sensor never changes level is not assessed: a constant reading would look like a continuous event."]}


@report(60, 7, "Reservoir Water Balance Report", "Reconcile inflow, outflow and storage changes", status="needs_data",
        needs="Inlet and outlet meters and tank geometry for each reservoir")
def r_rs_waterbalance(d: Data, p: dict) -> dict:
    rs, _ = _res_daily(d)
    pts = d.points([r["tag"]["num"] for r in rs if r["tag"]])
    rows = []
    for r in rs:
        v = pts.get(r["tag"]["num"], []) if r["tag"] else []
        rows.append({"name": r["name"], "inflow": NOT_RECORDED, "outflow": NOT_RECORDED, "change_m": _r(v[-1][1] - v[0][1], 2) if len(v) > 1 else None,
                     "change_vol": NOT_RECORDED, "diff": NOT_RECORDED})
    return {"kpis": [kpi("Reservoirs that can be balanced", 0, f"of {len(rows)}", None, "warn")],
            "chart": None,
            "tables": [table("Water balance", [col("name", "Reservoir"), col("inflow", "Inflow"), col("outflow", "Outflow"), col("change_m", "Level change (measured)", "m", True),
                                               col("change_vol", "Storage change"), col("diff", "Unexplained difference")], rows)],
            "notes": ["A balance needs inflow, outflow and the storage change in m³. Only the level change is measured, so no balance or difference is calculated."]}


# ---- 8. Distribution, Pipeline & Leakage
@report(61, 8, "Bulk Water Distribution Report", "Monitor water distributed through major pipelines")
def r_ds_bulk(d: Data, p: dict) -> dict:
    a, b = _ds_summary(d, p), _ds_types(d, p)
    a["kpis"][2] = kpi("Largest consumer type", b["kpis"][1]["value"])
    a["tables"] = [a["tables"][0], b["tables"][0], b["tables"][1]]
    a["notes"] += b["notes"]
    return a


@report(64, 8, "Flow Meter Performance Report", "Monitor flow rate, totaliser and measurement availability")
def r_ds_meters(d: Data, p: dict) -> dict:
    flows = [t for t in d.tags() if re.fullmatch(r"(FM\d+_)?FLOW_RATE", t["code"])]
    nums = [t["num"] for t in flows]
    stats = {r["tag_num"]: r for r in d.conn.execute(
        """select tag_num, count(*) n, count(distinct (ts at time zone 'Asia/Kolkata')::date) days, count(*) filter (where value <= %s) zero, max(value) mx, max(ts) last
           from wg.observation where tag_num = any(%s) and ts >= %s and ts < %s and quality & %s = 0 group by 1""", (FLOW_ON, nums, d.t0, d.t1, d.bad)).fetchall()} if nums else {}
    tots = {(t["site"], t["code"][:-len("TOTALIZER")]): t["num"] for t in d.tags()
            if re.fullmatch(r"(FM\d+_)?TOTALIZER", t["code"]) and t["kind"] == "counter"}  # hourly amounts rise and fall normally
    falls = {r["tag_num"]: r["falls"] for r in d.conn.execute(
        """select tag_num, count(*) filter (where value < prev) falls from (select tag_num, value, lag(value) over (partition by tag_num order by ts) prev from wg.observation
           where tag_num = any(%s) and ts >= %s and ts < %s and quality & %s = 0) x group by 1""", (list(tots.values()), d.t0, d.t1, d.bad)).fetchall()} if tots else {}
    rows = []
    for t in flows:
        s = stats.get(t["num"])
        key, tn = (t["site"], t["code"][:-len("FLOW_RATE")]), None
        tn = tots.get(key)
        f = falls.get(tn) if tn else None
        rows.append({"meter": f"{t['site_name']}" + (f" ({t['code'].split('_')[0]})" if t["code"] != "FLOW_RATE" else ""), "days": int(s["days"]) if s else 0,
                     "avail": pct(int(s["days"]), len(d.days)) if s else 0.0, "n": int(s["n"]) if s else 0, "zero": pct(int(s["zero"]), int(s["n"])) if s else None,
                     "mx": _r(float(s["mx"]), 1) if s else None, "last": _ist(s["last"]) if s else "No reading", "falls": f if tn else None,
                     "status": "No readings in this period" if not s else f"Totaliser fell {f} time(s): reset, rollover or suspected fault - verification pending" if f else "Reading"})
    ok = [r for r in rows if r["n"]]
    return {"kpis": [kpi("Flow meters reporting", f"{len(ok)} / {len(rows)}", None, None, "good" if rows and len(ok) == len(rows) else "warn"),
                     kpi("Average availability", _r(sum(r["avail"] for r in rows) / len(rows)) if rows else None, "%", "days with a reading"),
                     kpi("Totaliser decreases", sum(1 for r in rows if r["falls"]), None, "reset, rollover or suspected fault", "bad" if any(r["falls"] for r in rows) else "good")],
            "chart": chart("bar", "meter", [("avail", "Availability (%)")], rows, "%", "Measurement availability by meter"),
            "tables": [table("Flow meters", [col("meter", "Meter"), col("days", "Days with readings", None, True), col("avail", "Availability", "%", True), col("n", "Readings", None, True),
                                             col("zero", "Zero-flow readings", "%", True), col("mx", "Max flow", "m³/h", True), col("last", "Last reading (IST)"),
                                             col("falls", "Totaliser decreases", None, True), col("status", "Status")], rows, None if rows else "No flow meter is registered.")],
            "notes": ["Availability = days with at least one good reading ÷ days in the period. Zero-flow readings are flow at or below 1 m³/h, which can be a real stop or a suspected fault pending verification.",
                      "A totaliser should only increase; a decrease means a reset, rollover or suspected fault that is not yet verified. Accuracy against a reference meter is not recorded."]}


@report(65, 8, "Transmission & Distribution Water Balance Report", "Calculate unexplained differences between measured boundaries", status="partial",
        needs="Meters on every delivery point and the pipeline topology (which meter feeds which)")
def r_ds_td_balance(d: Data, p: dict) -> dict:
    prod = _real_production(d)
    tm_pts, tm = _bulk(d, ("trunk_main",))
    trans = []
    for day in d.days:
        a = prod.get(day)
        vs = [tm[x["code"]][day]["m3"] for x in tm_pts if day in tm[x["code"]] and tm[x["code"]][day]["m3"] is not None]
        b = sum(vs) if vs else None
        if a is None and b is None:
            continue
        diff = a - b if a is not None and b is not None else None
        trans.append({"day": _fmt_day(day), "prod": _r(a), "trunk": _r(b), "diff": _r(diff), "diff_pct": pct(diff, a)})
    pts, _, dist, _n = _consumer_balance(d)
    full = [r for r in dist if r["full"] and r["diff"] is not None]
    return {"kpis": [kpi("Treated water produced", total(r["prod"] for r in dist), "m³"), kpi("Through the trunk main", total(r["trunk"] for r in trans), "m³"),
                     kpi("Delivered through meters", total(r["sold"] for r in dist), "m³"),
                     kpi("Days with every delivery meter", f"{len(full)} / {len(dist)}", None, None, "good" if dist and len(full) == len(dist) else "warn")],
            "chart": chart("bar", "day", [("prod", "Produced (m³)"), ("sold", "Delivered (m³)")], dist, "m³", "Produced vs delivered"),
            "tables": [table("Transmission: WTP outlet to trunk main", [col("day", "Day"), col("prod", "WTP outlet", "m³", True), col("trunk", "Trunk main", "m³", True),
                                                                      col("diff", "Difference", "m³", True), col("diff_pct", "Difference", "%", True)], trans,
                             None if trans else "No WTP or trunk main readings in this period."),
                       table("Distribution: WTP outlet to consumer meters", [col("day", "Day"), col("prod", "Produced", "m³", True), col("sold", "Delivered (metered)", "m³", True),
                                                                            col("n", "Meters reporting", None, True), col("of", "Of", None, True), col("diff", "Difference", "m³", True),
                                                                            col("diff_pct", "Difference", "%", True), col("status", "Status")], dist,
                             None if dist else "No production or delivery readings in this period.")],
            "notes": ["Boundaries: WTP clear water outlet, trunk main meter, and the branch line, municipal, industrial, housing and office meters. Which meter feeds which is not "
                      "recorded, so the trunk main may carry only part of the plant output.",
                      "The difference includes unmetered use, storage change, meter error and any leakage. It is an unexplained difference, not a measured loss."]}


@report(66, 8, "Suspected Pipeline Leakage Report", "Identify potential leakage locations", status="partial",
        needs="Pressure and acoustic leak data, network topology and field verification to locate a leak")
def r_ds_leakage(d: Data, p: dict) -> dict:
    u, n = _ds_unaccounted(d, p), r_ds_night(d, p)
    return {"kpis": [u["kpis"][0], u["kpis"][1], n["kpis"][2]],
            "chart": n["chart"],
            "tables": [u["tables"][0], n["tables"][0], _gap_table("Needed to locate a leak", ("Network pressure along the pipeline", "Acoustic or correlator survey", "Valve and pipe asset register", "Field verification"))],
            "notes": ["Two indicators are shown: unaccounted water on days when every consumer meter reported, and the night-to-average flow ratio at each meter.",
                      "Neither says where a leak is. They are reasons to inspect a section, and a high night flow can also be legitimate night use."]}


@report(68, 8, "Valve Operation & Condition Report", "Track valve status and operational exceptions", status="needs_data",
        needs="Valve register, valve position or status signals and operation records")
def r_ds_valves(d: Data, p: dict) -> dict:
    stops = _line_report(d, ("branch_line", "trunk_main"), "Pipeline meters")["tables"][1]
    return {"kpis": [kpi("Valves with status data", 0, None, "no valve is monitored", "warn"), kpi("Pipeline interruptions (measured)", len(stops["rows"]))],
            "chart": None,
            "tables": [_gap_table("Valve records", ("Valve register", "Open / closed status", "Last operation", "Condition", "Operational exceptions")),
                       table("Interruptions seen on pipeline meters (context only)", stops["columns"], stops["rows"], stops["note"])],
            "notes": ["No valve is recorded or monitored in WaterGrid. Interruptions are real flow stops, but they are not evidence of a valve operation."]}


@report(69, 8, "Tail-End Water Supply Report", "Verify water availability at remote distribution points", status="needs_data",
        needs="Designation of tail-end points and pressure or tap-level verification there")
def r_ds_tail(d: Data, p: dict) -> dict:
    pts, daily = _bulk(d, CONSUMER_TYPES)
    rows = [{"name": x["name"], "type": BULK_LABEL[x["site_type"]], "days": len(daily[x["code"]]), "m3": total(v["m3"] for v in daily[x["code"]].values()),
             "tail": NOT_RECORDED, "verify": NOT_RECORDED} for x in pts]
    return {"kpis": [kpi("Tail-end points designated", 0, None, None, "warn"), kpi("Delivery points with a meter", len(rows)),
                     kpi("Water delivered at those meters", total(r["m3"] for r in rows), "m³")],
            "chart": None,
            "tables": [table("Delivery points", [col("name", "Delivery point"), col("type", "Type"), col("days", "Days with flow data", None, True), col("m3", "Water delivered", "m³", True),
                                                 col("tail", "Tail-end point?"), col("verify", "Pressure / tap verification")], rows, None if rows else "No delivery meter is registered.")],
            "notes": ["WaterGrid does not record which points are tail ends, nor any pressure or tap check there. Delivery at the metered points is shown for context only; "
                      "it does not show that water reaches a tail end."]}


# ================================================================================================ 9-11 shared helpers

COMM_GAP_MIN = 60      # minutes without a reading from every sensor of a device = communication failure (devices send at least every 15 min)
ACTIVE_HOURS = 24      # a device is Active if it sent a good reading in the last 24 hours of the period
FLAG_OUT_OF_RANGE, FLAG_SPIKE = 1, 8


def _clean_error(text: str | None, n: int = 160) -> str | None:
    """Strip connection strings and passwords from an error before it is shown."""
    if not text:
        return text
    text = re.sub(r"\w+://\S+", "<url>", text)
    return re.sub(r"(?i)(password|passwd|secret|token)\s*[=:]\s*\S+", r"\1=<hidden>", text)[:n]


def _end(d: Data) -> datetime:
    return min(d.t1, d.data_end)           # time after the newest stored reading is not counted as an outage


def _devices(d: Data) -> list[dict]:
    return d.conn.execute(
        """select dv.id, dv.code, dv.name, dv.vendor, dv.vendor_device_id vid, dv.vendor_device_type vtype, dv.status, dv.added_on,
                  dv.last_calibration_on lastcal, dv.calibration_interval_days intv, s.code site, s.name site_name, s.site_type,
                  extensions.st_y(s.location::extensions.geometry) lat, extensions.st_x(s.location::extensions.geometry) lon,
                  (select count(*) from wg.tag t where t.device_id = dv.id) tags,
                  (select string_agg(distinct t.quantity, ', ' order by t.quantity) from wg.tag t where t.device_id = dv.id) measures
           from wg.device dv join wg.site s on s.id = dv.site_id where dv.merged_into is null and s.merged_into is null order by s.name, dv.name""").fetchall()


def _dev_last(d: Data) -> dict:
    end = _end(d)
    return {r["device_id"]: r for r in d.conn.execute(
        """select t.device_id, min(o.ts) first_ts, max(o.ts) last_ts, count(*) filter (where o.ts >= %s) n from wg.observation o join wg.tag t on t.num = o.tag_num
           where o.quality & %s = 0 and o.ts <= %s group by 1""", (d.t0, d.bad, end)).fetchall()}


def _dev_gaps(d: Data) -> dict:
    """Communication failures per device: every stretch over COMM_GAP_MIN minutes with no good reading from any of its sensors."""
    end, t0, gap = _end(d), d.t0, timedelta(minutes=COMM_GAP_MIN)
    out = {dv["id"]: {"gaps": [], "readings": False} for dv in _devices(d)}
    if end <= t0:
        return out
    base = (t0 - timedelta(days=1), end, d.bad)
    ext = {r["device_id"]: r for r in d.conn.execute(
        """select t.device_id, min(o.ts) first_all, min(o.ts) filter (where o.ts >= %s) first_in, max(o.ts) last_ts from wg.observation o join wg.tag t on t.num = o.tag_num
           where o.ts >= %s and o.ts <= %s and o.quality & %s = 0 group by 1""", (t0, *base)).fetchall()}
    for r in d.conn.execute(
            """with x as (select distinct t.device_id, o.ts from wg.observation o join wg.tag t on t.num = o.tag_num where o.ts >= %s and o.ts <= %s and o.quality & %s = 0),
                    y as (select device_id, ts, lag(ts) over (partition by device_id order by ts) prev from x)
               select device_id, prev, ts from y where prev is not null and ts - prev > make_interval(mins => %s) order by device_id, ts""", (*base, COMM_GAP_MIN)).fetchall():
        s, e = max(r["prev"], t0), min(r["ts"], end)
        if e > s:
            out[r["device_id"]]["gaps"].append((s, e))
    for dev, r in ext.items():
        o = out.setdefault(dev, {"gaps": [], "readings": False})
        o["readings"] = r["first_in"] is not None or r["last_ts"] >= t0
        if r["first_all"] >= t0 and r["first_in"] - t0 > gap:
            o["gaps"].append((t0, r["first_in"]))
        if end - r["last_ts"] > gap:
            o["gaps"].append((max(r["last_ts"], t0), end))
    for dev, o in out.items():
        if not o["readings"] and not o["gaps"]:
            o["gaps"].append((t0, end))
        o["down"] = sum((e - s).total_seconds() for s, e in o["gaps"])
    return out


# ================================================================================================ 9. Electricity & Energy

def _energy_assets(d: Data) -> list[dict]:
    """Every site with energy meters: daily kWh (station counter, else the sum of its meters) and each meter's own daily values."""
    codes: dict[str, set] = defaultdict(set)
    for t in d.tags():
        codes[t["site"]].add(t["code"])
    out = []
    for s in d.sites():
        ec = ["STATION_DAILY_KWH"] if "STATION_DAILY_KWH" in codes[s["code"]] else sorted(c for c in codes[s["code"]] if re.fullmatch(r"EM\d+_DAILY_KWH", c))
        if not ec:
            continue
        got = counter_daily(d, s["code"], ec)
        energy = {day: sum(got[c][day] for c in ec if day in got[c]) for day in d.days if any(day in got[c] for c in ec)}
        out.append({"site": s["code"], "name": s["name"], "type": s["site_type"], "codes": ec, "meters": got, "energy": energy})
    return out


def _asset_volume(d: Data) -> dict[str, dict]:
    vol = {s["site"]: s["volume"] for s in _stations(d)}
    vol[WTP_SITE] = _real_production(d)      # demonstration production is never used for energy per kL
    return vol


@report(71, 9, "Daily Electricity Consumption Report", "Daily energy consumption across assets")
def r_en_daily(d: Data, p: dict) -> dict:
    assets = _energy_assets(d)
    rows = [{"day": _fmt_day(day), **{a["site"]: _r(a["energy"].get(day), 1) for a in assets}, "total": _r(sum(a["energy"].get(day, 0) for a in assets), 1),
             "n": sum(day in a["energy"] for a in assets)} for day in d.days if any(day in a["energy"] for a in assets)]
    summ = [{"asset": a["name"], "type": a["type"], "meters": len(a["codes"]), "days": len(a["energy"]), "kwh": _r(sum(a["energy"].values()), 0),
             "avg": _r(sum(a["energy"].values()) / len(a["energy"]), 0) if a["energy"] else None} for a in assets]
    top = sorted((a for a in assets if a["energy"]), key=lambda a: -sum(a["energy"].values()))[:6]
    return {"kpis": [kpi("Energy used", total(r["kwh"] for r in summ), "kWh", f"{len([a for a in assets if a['energy']])} assets with readings", "good" if rows else "warn"),
                     kpi("Average per day", _r(sum(r["total"] for r in rows) / len(rows), 0) if rows else None, "kWh"),
                     kpi("Highest day", max(rows, key=lambda r: r["total"])["day"] if rows else None, None, f"{max(r['total'] for r in rows)} kWh" if rows else None)],
            "chart": chart("stacked", "day", [(a["site"], a["name"]) for a in top], rows, "kWh", "Daily energy by asset") if rows else None,
            "tables": [table("By asset", [col("asset", "Asset"), col("type", "Type"), col("meters", "Meters", None, True), col("days", "Days with readings", None, True),
                                          col("kwh", "Energy", "kWh", True), col("avg", "Average per day", "kWh", True)], summ,
                             None if summ else "No energy meter is registered."),
                       table("Daily energy (kWh)", [col("day", "Day")] + [col(a["site"], a["name"], "kWh", True) for a in assets if a["energy"]] +
                             [col("total", "Total", "kWh", True), col("n", "Assets reporting", None, True)], rows)],
            "notes": ["Daily energy = the highest reading of each daily kWh counter for the IST day (the station counter, or the sum of its energy meters).",
                      "A day with fewer assets reporting understates the total; a blank means no reading, not zero."]}


@report(72, 9, "Pump-wise Energy Consumption Report", "Individual pump electricity utilisation", status="partial",
        needs="Which energy meter feeds which pump (meter-to-pump mapping)")
def r_en_pumps(d: Data, p: dict) -> dict:
    assets = _energy_assets(d)
    rows, hrs = [], []
    for a in assets:
        site_tot = sum(a["energy"].values())
        for c in a["codes"]:
            v = a["meters"][c]
            rows.append({"asset": a["name"], "meter": c.replace("_DAILY_KWH", ""), "days": len(v), "kwh": _r(sum(v.values()), 0), "share": pct(sum(v.values()), site_tot) if site_tot else None,
                         "pump": NOT_RECORDED})
    for st in _stations(d):
        hrs += [{"asset": st["name"], "pump": x.replace("P", "Pump "), "hours": _r(sum(h.values()), 1) if h else None} for x, h in st["hours"].items()]
    for n, days in _cwph(d).items():
        hrs.append({"asset": _plant_name(d), "pump": f"Pump {n}", "hours": _r(sum(v["hours"] or 0 for v in days.values()), 1) if days else None})
    return {"kpis": [kpi("Energy meters", len(rows), None, None, "good" if rows else "warn"), kpi("Meters matched to a pump", 0, None, "mapping not recorded", "warn"),
                     kpi("Energy used", total(r["kwh"] for r in rows), "kWh")],
            "chart": chart("bar", "meter", [("kwh", "Energy (kWh)")], [{**r, "meter": f"{r['asset'][:12]} {r['meter']}"} for r in rows if r["kwh"]], "kWh", "Energy by meter"),
            "tables": [table("Energy by meter", [col("asset", "Asset"), col("meter", "Energy meter"), col("pump", "Pump fed"), col("days", "Days", None, True), col("kwh", "Energy", "kWh", True),
                                                 col("share", "Share of asset", "%", True)], rows, None if rows else "No energy meter readings in this period."),
                       table("Pump running hours at the same assets", [col("asset", "Asset"), col("pump", "Pump"), col("hours", "Running hours", "h", True)], [h for h in hrs if h["hours"]])],
            "notes": ["WaterGrid knows each energy meter but not which pump it feeds, so energy is reported per meter and not per pump. Dividing a meter's energy by one pump's "
                      "hours would be a guess, so it is not done."]}


@report(73, 9, "Pump House Energy Performance Report", "Compare energy performance across pump houses")
def r_en_performance(d: Data, p: dict) -> dict:
    rows = []
    for st in _stations(d):
        both = [day for day in d.days if st["energy"].get(day) is not None and (st["volume"].get(day) or 0) > 0]
        if not st["energy"]:
            continue
        hrs = sum(_pump_hours_by_day(st).values())
        k = sum(st["energy"][x] for x in both)
        m = sum(st["volume"][x] for x in both)
        rows.append({"station": st["name"], "days": len(both), "kwh": _r(k, 0), "m3": _r(m), "kwh_m3": round(k / m, 3) if m > 0 else None,
                     "hours": _r(hrs, 1) if hrs else None, "kwh_h": _r(sum(st["energy"].values()) / hrs, 1) if hrs else None})
    ranked = sorted((r for r in rows if r["kwh_m3"] is not None), key=lambda r: r["kwh_m3"])
    fleet = sum(r["kwh"] for r in ranked) / sum(r["m3"] for r in ranked) if ranked and sum(r["m3"] for r in ranked) else None
    for i, r in enumerate(ranked, 1):
        r["rank"], r["vs"] = i, _r((r["kwh_m3"] / fleet - 1) * 100) if fleet else None
    return {"kpis": [kpi("Pump houses with energy meters", len(rows), None, None, "good" if rows else "warn"), kpi("Fleet kWh per m³", round(fleet, 3) if fleet else None),
                     kpi("Most efficient", ranked[0]["station"] if ranked else None, None, f"{ranked[0]['kwh_m3']} kWh/m³" if ranked else None)],
            "chart": chart("bar", "station", [("kwh_m3", "kWh per m³")], ranked, "kWh/m³", "Energy per m³ by pump house"),
            "tables": [table("Pump house comparison", [col("rank", "Rank (1 = lowest kWh/m³)", None, True), col("station", "Pump house"), col("days", "Days with both", None, True),
                                                       col("kwh", "Energy", "kWh", True), col("m3", "Water pumped", "m³", True), col("kwh_m3", "kWh per m³", None, True),
                                                       col("vs", "Against fleet", "%", True), col("hours", "Pump hours", "h", True), col("kwh_h", "kWh per running hour", None, True)],
                             sorted(rows, key=lambda r: r.get("rank", 99)), None if rows else "No pump house has energy readings in this period.")],
            "notes": ["Only days with both an energy and a flow reading are used for kWh per m³. 'Against fleet' compares a station with the combined average of the stations shown; "
                      "stations pump different heads, so a higher value is a reason to look, not proof of waste."]}


@report(74, 9, "Monthly Electricity Cost Report", "Track electricity expenditure", status="needs_data",
        needs="Electricity tariff and the utility bills for each service connection", period="monthly")
def r_en_cost(d: Data, p: dict) -> dict:
    assets = _energy_assets(d)
    agg: dict = {}
    for a in assets:
        for day, v in a["energy"].items():
            k = (day.strftime("%Y-%m"), a["name"])
            x = agg.setdefault(k, {"month": day.strftime("%b %Y"), "asset": a["name"], "kwh": 0.0, "days": 0, "cost": NOT_RECORDED, "bill": NOT_RECORDED})
            x["kwh"] += v
            x["days"] += 1
    rows = [{**v, "kwh": _r(v["kwh"], 0)} for _, v in sorted(agg.items())]
    months: dict = {}
    for r in rows:
        months[r["month"]] = months.get(r["month"], 0) + r["kwh"]
    return {"kpis": [kpi("Energy used", total(r["kwh"] for r in rows), "kWh", None, "good" if rows else "warn"), kpi("Electricity cost", NOT_RECORDED, None, "no tariff or bill is recorded", "warn"),
                     kpi("Months with readings", len(months))],
            "chart": chart("bar", "month", [("kwh", "Energy (kWh)")], [{"month": k, "kwh": _r(v, 0)} for k, v in months.items()], "kWh", "Monthly energy"),
            "tables": [table("Monthly energy and cost", [col("month", "Month"), col("asset", "Asset"), col("days", "Days with readings", None, True), col("kwh", "Energy", "kWh", True),
                                                         col("cost", "Cost"), col("bill", "Utility bill")], rows, None if rows else "No energy readings in this period.")],
            "notes": ["Energy is real. Cost needs the tariff and the bills, which WaterGrid does not hold, so no rupee figure is calculated or assumed."]}


@report(75, 9, "Energy Consumption per Kilolitre Report", "Calculate electricity consumed per unit of delivered water")
def r_en_per_kl(d: Data, p: dict) -> dict:
    limit = _rule_threshold(d, "ENERGY_PER_M3_HIGH", 0.6)
    vol, daily, summ = _asset_volume(d), [], []
    for a in _energy_assets(d):
        v = vol.get(a["site"])
        if not v:
            continue
        both = [day for day in d.days if a["energy"].get(day) is not None and (v.get(day) or 0) > 0]
        for day in both:
            x = a["energy"][day] / v[day]
            daily.append({"day": _fmt_day(day), "asset": a["name"], "kwh": _r(a["energy"][day], 1), "kl": _r(v[day]), "kwh_kl": round(x, 3), "flag": "Above alert limit" if x > limit else "Within limit"})
        if both:
            k, m = sum(a["energy"][x] for x in both), sum(v[x] for x in both)
            summ.append({"asset": a["name"], "days": len(both), "kwh": _r(k, 0), "kl": _r(m), "kwh_kl": round(k / m, 3), "above": sum(1 for r in daily if r["asset"] == a["name"] and r["flag"] != "Within limit")})
    return {"kpis": [kpi("Assets with a value", len(summ), None, None, "good" if summ else "warn"), kpi("Lowest kWh per kL", min((r["kwh_kl"] for r in summ), default=None)),
                     kpi("Highest kWh per kL", max((r["kwh_kl"] for r in summ), default=None)),
                     kpi("Days above limit", sum(r["above"] for r in summ), None, f"limit {limit:g} kWh/kL", "bad" if any(r["above"] for r in summ) else "good")],
            "chart": chart("bar", "asset", [("kwh_kl", "kWh per kL")], summ, "kWh/kL", "Energy per kilolitre"),
            "tables": [table("By asset", [col("asset", "Asset"), col("days", "Days", None, True), col("kwh", "Energy", "kWh", True), col("kl", "Water", "kL", True), col("kwh_kl", "kWh per kL", None, True),
                                          col("above", "Days above limit", None, True)], summ, None if summ else "No asset has both energy and water readings in this period."),
                       table("Daily", [col("day", "Day"), col("asset", "Asset"), col("kwh", "Energy", "kWh", True), col("kl", "Water", "kL", True), col("kwh_kl", "kWh per kL", None, True),
                                       col("flag", "Against alert limit")], daily)],
            "notes": ["1 kilolitre = 1 m³. Water = the pump house flow counters, or the WTP clear water outlet for the treatment plant. Assets with energy but no flow meter "
                      f"(such as intake) are not listed. The limit is the WaterGrid alert threshold ({limit:g} kWh/kL), not a design figure."]}


@report(76, 9, "Voltage, Current & Power Factor Report", "Monitor electrical operating conditions", status="needs_data",
        needs="Voltage, current and power factor readings from the energy meters")
def r_en_electrical(d: Data, p: dict) -> dict:
    ele = [t for t in d.tags() if t["quantity"] in ("voltage", "current", "power_factor", "power")]
    daily = d.daily([t["num"] for t in ele], "avg") if ele else {}
    found = [{"sensor": f"{t['site_name']}: {t['name']}", "day": _fmt_day(day), "avg": _r(float(r["mean"]), 2), "lo": _r(float(r["lo"]), 2), "hi": _r(float(r["hi"]), 2)}
             for t in ele for day, r in sorted(daily.get(t["num"], {}).items())]
    meters = [{"asset": a["name"], "meters": len(a["codes"]), "kwh": _r(sum(a["energy"].values()), 0)} for a in _energy_assets(d)]
    return {"kpis": [kpi("Voltage, current and power-factor channels", len(ele), None, "none recorded" if not ele else None, "warn" if not ele else "good"), kpi("Energy meters (kWh only)", sum(m["meters"] for m in meters))],
            "chart": None,
            "tables": [_gap_table("Electrical parameters", ("Phase voltage (R, Y, B)", "Phase current (R, Y, B)", "Power factor", "Frequency", "Voltage imbalance")),
                       table("Electrical readings found", [col("sensor", "Channel"), col("day", "Day"), col("lo", "Min", None, True), col("avg", "Average", None, True), col("hi", "Max", None, True)], found,
                             None if found else "WaterGrid has no voltage, current or power-factor channel."),
                       table("What the energy meters do record", [col("asset", "Asset"), col("meters", "Meters", None, True), col("kwh", "Energy (kWh counter)", "kWh", True)], meters)],
            "notes": ["The energy meters send only kWh counters, so electrical operating conditions cannot be monitored and no limit check is made."]}


@report(77, 9, "Power Failure & Interruption Report", "Track electricity failures and associated supply interruptions", status="needs_data",
        needs="A mains-supply or voltage signal at each site, to detect power failures")
def r_en_failures(d: Data, p: dict) -> dict:
    alerts = _alerts(d, rules=("POWER_NO_FLOW",))
    stops = _line_report(d, ("branch_line", "trunk_main"), "Pipeline meters")["tables"][1]
    return {"kpis": [kpi("Power failures detected", NOT_RECORDED, None, "no mains or voltage signal", "warn"), kpi("'Power used, no flow' alerts", len(alerts), None, None, "bad" if alerts else "good"),
                     kpi("Supply interruptions measured", len(stops["rows"]), None, "pipeline meters, cause unknown")],
            "chart": None,
            "tables": [table("Alerts: power used but no flow measured", ALERT_COLS, _alert_rows(alerts), None if alerts else "No 'power used, no flow' alert in this period."),
                       table("Supply interruptions on pipeline meters (context only)", stops["columns"], stops["rows"], stops["note"]),
                       _gap_table("Not recorded", ("Mains supply on/off", "Voltage dips and phase failure", "Failure start and restoration time", "Cause (utility or site)"))],
            "notes": ["A power failure cannot be seen without a supply signal, so none is reported. The alert and the interruptions are real but do not prove an electricity failure."]}


@report(78, 9, "Energy Optimisation & Verified Savings Report", "Identify efficiency opportunities and measured savings", status="needs_data",
        needs="A baseline period, the measures carried out, and a verification method for savings")
def r_en_savings(d: Data, p: dict) -> dict:
    vol, rows = _asset_volume(d), []
    for a in _energy_assets(d):
        v = vol.get(a["site"]) or {}
        both = [day for day in d.days if a["energy"].get(day) is not None and (v.get(day) or 0) > 0]
        if both:
            rows.append({"asset": a["name"], "kwh_kl": round(sum(a["energy"][x] for x in both) / sum(v[x] for x in both), 3), "days": len(both)})
    best = min((r["kwh_kl"] for r in rows), default=None)
    for r in rows:
        r["times"] = round(r["kwh_kl"] / best, 2) if best else None
        r["saving"] = NOT_RECORDED
    rows.sort(key=lambda r: r["kwh_kl"])
    return {"kpis": [kpi("Verified savings", NOT_RECORDED, None, "no baseline or measure recorded", "warn"), kpi("Assets compared", len(rows)),
                     kpi("Best kWh per kL", best, None, rows[0]["asset"] if rows else None)],
            "chart": chart("bar", "asset", [("kwh_kl", "kWh per kL")], rows, "kWh/kL", "Energy per kilolitre by asset") if rows else None,
            "tables": [table("Where energy use per kL differs (not savings)", [col("asset", "Asset"), col("days", "Days", None, True), col("kwh_kl", "kWh per kL", None, True),
                                                                              col("times", "× the lowest asset", None, True), col("saving", "Verified saving")], rows,
                             None if rows else "No asset has both energy and water readings in this period."),
                       _gap_table("Needed to verify a saving", ("Baseline energy and water for a reference period", "Measures carried out and their dates", "Measured energy after the change", "Verification method"))],
            "notes": ["Differences between assets are shown as a starting point for review. They are not savings: assets pump different heads and volumes. "
                      "A saving is reported only when a baseline and a verified after-measure exist, and neither is recorded."]}


# ================================================================================================ 10. IoT Devices & Sensors

def _state(last: datetime | None, end: datetime) -> str:
    return "No readings" if last is None else "Active" if end - last <= timedelta(hours=ACTIVE_HOURS) else "Inactive"


@report(79, 10, "Complete IoT Device Inventory Report", "List installed devices, models, locations and purposes")
def r_io_inventory(d: Data, p: dict) -> dict:
    devs = _devices(d)
    rows = [{"code": x["code"], "name": x["name"], "site": x["site_name"], "stype": x["site_type"], "vendor": x["vendor"], "vid": x["vid"], "model": x["vtype"] or NOT_RECORDED,
             "measures": x["measures"] or "-", "tags": x["tags"], "status": x["status"], "loc": f"{x['lat']:.5f}, {x['lon']:.5f}" if x["lat"] is not None else NOT_RECORDED,
             "added": x["added_on"].isoformat() if x["added_on"] else NOT_RECORDED, "cal": x["lastcal"].isoformat() if x["lastcal"] else NOT_RECORDED} for x in devs]
    st = Counter(x["status"] for x in devs)
    return {"kpis": [kpi("Devices", len(devs), None, f"{len({x['site'] for x in devs})} sites"), kpi("Sensor channels", sum(x["tags"] for x in devs)),
                     kpi("Registry status", " · ".join(f"{k} {v}" for k, v in sorted(st.items())) or None)],
            "chart": chart("bar", "k", [("n", "Devices")], [{"k": k, "n": v} for k, v in Counter(x["site_type"] for x in devs).items()], None, "Devices by site type"),
            "tables": [table("Devices", [col("code", "Device"), col("name", "Name"), col("site", "Site"), col("stype", "Site type"), col("vendor", "Vendor"), col("vid", "Vendor device ID"),
                                         col("model", "Model / type"), col("measures", "Measures"), col("tags", "Channels", None, True), col("status", "Registry status"), col("loc", "Location (lat, lon)"),
                                         col("added", "Installed on"), col("cal", "Last calibration")], rows, None if rows else "No device is registered.")],
            "notes": ["Source:Installation date is not held for any device, and location is the site's location, not the device's own."]}


@report(80, 10, "Active & Inactive Device Report", "Identify communicating and non-communicating devices")
def r_io_active(d: Data, p: dict) -> dict:
    end, last = _end(d), _dev_last(d)
    rows = []
    for x in _devices(d):
        a = last.get(x["id"])
        s = _state(a["last_ts"] if a else None, end)
        rows.append({"code": x["code"], "name": x["name"], "site": x["site_name"], "state": s, "last": _ist(a["last_ts"]) if a else "Never", "ago": _r((end - a["last_ts"]).total_seconds() / 3600, 1) if a else None,
                     "n": int(a["n"]) if a else 0, "status": x["status"]})
    c = Counter(r["state"] for r in rows)
    return {"kpis": [kpi("Active", c["Active"], f"of {len(rows)}", f"sent a reading in the last {ACTIVE_HOURS} h", "good" if rows and c["Active"] == len(rows) else "warn"),
                     kpi("Inactive", c["Inactive"], None, "silent for over 24 h", "bad" if c["Inactive"] else "good"), kpi("No readings", c["No readings"], None, "never reported", "warn" if c["No readings"] else "good")],
            "chart": chart("bar", "k", [("n", "Devices")], [{"k": k, "n": c[k]} for k in ("Active", "Inactive", "No readings")], None, "Devices by communication state"),
            "tables": [table("Device communication", [col("code", "Device"), col("name", "Name"), col("site", "Site"), col("state", "State"), col("last", "Last good reading (IST)"),
                                                      col("ago", "Hours before period end", "h", True), col("n", "Readings in period", None, True), col("status", "Registry status")], rows,
                             None if rows else "No device is registered.")],
            "notes": [f"Active = a good reading in the last {ACTIVE_HOURS} hours before the end of the period (or before the newest stored data, if earlier). "
                      "'Registry status' is the device's configured status and can differ from what it is actually sending."]}


@report(81, 10, "Device Communication Failure Report", "Track connectivity interruptions")
def r_io_failures(d: Data, p: dict) -> dict:
    devs, gaps, end = {x["id"]: x for x in _devices(d)}, _dev_gaps(d), _end(d)
    eps, summ = [], []
    for did, g in gaps.items():
        x = devs.get(did)
        if not x or not g["gaps"]:
            continue
        for s, e in sorted(g["gaps"]):
            eps.append({"device": x["name"], "site": x["site_name"], "start": _ist(s), "end": _ist(e) if e < end else f"{_ist(e)} (still silent)", "hours": _r((e - s).total_seconds() / 3600, 2), "_s": s})
        summ.append({"device": x["name"], "site": x["site_name"], "n": len(g["gaps"]), "hours": _r(g["down"] / 3600, 1), "longest": _r(max((e - s).total_seconds() for s, e in g["gaps"]) / 3600, 1),
                     "never": "No readings in the period" if not g["readings"] else ""})
    eps.sort(key=lambda r: r["_s"])
    for r in eps:
        r.pop("_s")
    summ.sort(key=lambda r: -r["hours"])
    return {"kpis": [kpi("Devices with a failure", len(summ), f"of {len(devs)}", None, "bad" if summ else "good"), kpi("Failures", len(eps)), kpi("Hours without communication", total(r["hours"] for r in summ), "h")],
            "chart": chart("bar", "device", [("hours", "Hours silent")], summ[:10], "h", "Devices with the most silent hours"),
            "tables": [table("By device", [col("device", "Device"), col("site", "Site"), col("n", "Failures", None, True), col("hours", "Hours silent", "h", True), col("longest", "Longest", "h", True),
                                           col("never", "Note")], summ, None if summ else "Every device kept communicating."),
                       table("Failures", [col("device", "Device"), col("site", "Site"), col("start", "From (IST)"), col("end", "To (IST)"), col("hours", "Duration", "h", True)], eps)],
            "notes": [f"A failure is {COMM_GAP_MIN} minutes or more with no good reading from any sensor of the device. Devices send at least every 15 minutes, so a longer silence means the "
                      "link or the device is down. Time after the newest stored reading is not counted."]}


@report(82, 10, "Device Uptime & Downtime Report", "Calculate device availability")
def r_io_uptime(d: Data, p: dict) -> dict:
    devs, gaps, end = _devices(d), _dev_gaps(d), _end(d)
    span = max((end - d.t0).total_seconds(), 0)
    rows = []
    for x in devs:
        g = gaps.get(x["id"], {"gaps": [], "down": span})
        rows.append({"code": x["code"], "name": x["name"], "site": x["site_name"], "up": _r(max(0.0, 100 - g["down"] / span * 100)) if span else None, "down": _r(g["down"] / 3600, 1),
                     "n": len(g["gaps"]), "status": x["status"]})
    ups = [r["up"] for r in rows if r["up"] is not None]
    return {"kpis": [kpi("Average uptime", _r(sum(ups) / len(ups)) if ups else None, "%", None, "good" if ups and sum(ups) / len(ups) >= 95 else "warn"),
                     kpi("Devices below 95%", sum(1 for u in ups if u < 95), f"of {len(rows)}", None, "bad" if any(u < 95 for u in ups) else "good"), kpi("Hours of downtime", total(r["down"] for r in rows), "h")],
            "chart": chart("bar", "name", [("up", "Uptime (%)")], sorted([r for r in rows if r["up"] is not None], key=lambda r: r["up"])[:12], "%", "Lowest uptime"),
            "tables": [table("Availability by device", [col("code", "Device"), col("name", "Name"), col("site", "Site"), col("up", "Uptime", "%", True), col("down", "Downtime", "h", True),
                                                        col("n", "Failures", None, True), col("status", "Registry status")], rows, None if rows else "No device is registered.")],
            "notes": ["Uptime = 100 % − downtime ÷ period. Downtime = the communication failures of R081 (silence of 60 minutes or more). A device with no readings counts as down for the whole period.",
                      "Availability measures communication, not whether the sensors read correctly (see R083 and R084)."]}


@report(83, 10, "Sensor-wise Performance Report", "Evaluate individual sensor channels")
def r_io_sensors(d: Data, p: dict) -> dict:
    tags = d.tags()
    stats = {r["tag_num"]: r for r in d.conn.execute(
        """select tag_num, count(*) filter (where quality & %s = 0) good, count(*) filter (where quality & %s <> 0) oor, count(*) filter (where quality & %s <> 0) spike,
                  count(distinct (ts at time zone 'Asia/Kolkata')::date) filter (where quality & %s = 0) days, min(value) filter (where quality & %s = 0) lo,
                  max(value) filter (where quality & %s = 0) hi, max(ts) filter (where quality & %s = 0) last
           from wg.observation where ts >= %s and ts < %s group by 1""", (d.bad, FLAG_OUT_OF_RANGE, FLAG_SPIKE, d.bad, d.bad, d.bad, d.bad, d.t0, d.t1)).fetchall()}
    rows = []
    for t in tags:
        s = stats.get(t["num"])
        good = int(s["good"]) if s else 0
        flat = bool(s) and good >= 20 and s["lo"] is not None and float(s["hi"]) - float(s["lo"]) == 0
        rows.append({"sensor": f"{t['device_name']}: {t['code']}", "site": t["site_name"], "q": t["quantity"], "good": good, "oor": int(s["oor"]) if s else 0, "spike": int(s["spike"]) if s else 0,
                     "avail": pct(int(s["days"]), len(d.days)) if s else 0.0, "last": _ist(s["last"]) if s and s["last"] else "No reading",
                     "status": "No readings in this period" if not good else "Flat: value never changed" if flat else "Readings flagged: suspected fault - verification pending" if s["oor"] or s["spike"] else "Reading"})
    by_q = defaultdict(lambda: {"n": 0, "ok": 0, "bad": 0, "flat": 0})
    for r in rows:
        b = by_q[r["q"]]
        b["n"] += 1
        b["ok"] += r["good"] > 0
        b["bad"] += r["oor"] + r["spike"]
        b["flat"] += r["status"].startswith("Flat")
    summ = [{"q": k, "n": v["n"], "ok": v["ok"], "bad": v["bad"], "flat": v["flat"]} for k, v in sorted(by_q.items())]
    ok = sum(r["good"] > 0 for r in rows)
    return {"kpis": [kpi("Channels reporting", f"{ok} / {len(rows)}", None, None, "good" if rows and ok == len(rows) else "warn"), kpi("Flagged readings", sum(r["oor"] + r["spike"] for r in rows), None, "out of range or spike"),
                     kpi("Flat channels", sum(r["status"].startswith("Flat") for r in rows), None, "value never changed", "warn" if any(r["status"].startswith("Flat") for r in rows) else "good")],
            "chart": chart("bar", "q", [("ok", "Channels reporting"), ("n", "Channels")], summ, None, "Channels by measurement type"),
            "tables": [table("By measurement type", [col("q", "Measurement"), col("n", "Channels", None, True), col("ok", "Reporting", None, True), col("bad", "Flagged readings", None, True),
                                                     col("flat", "Flat", None, True)], summ),
                       table("Every channel", [col("sensor", "Sensor"), col("site", "Site"), col("q", "Measures"), col("good", "Good readings", None, True), col("oor", "Out of range", None, True),
                                               col("spike", "Spikes", None, True), col("avail", "Days with data", "%", True), col("last", "Last good reading (IST)"), col("status", "Status")], rows)],
            "notes": ["Good readings exclude out-of-range and spike readings. A channel is flat when it has at least 20 good readings and they never changed; this can be a stuck sensor or a "
                      "quantity that genuinely did not move (for example a closed valve)."]}


@report(84, 10, "Zero Reading & Abnormal Reading Report", "Differentiate genuine zero measurements from anomalies", status="partial",
        needs="The operating state of each sensed asset, to tell a genuine zero from a fault at every channel")
def r_io_zero(d: Data, p: dict) -> dict:
    tags = d.tags()
    st = {r["tag_num"]: r for r in d.conn.execute(
        """select tag_num, count(*) filter (where quality & %s = 0) good, count(*) filter (where quality & %s = 0 and value = 0) zero, count(*) filter (where quality & %s = 0 and value < 0) neg,
                  count(*) filter (where quality & %s <> 0) oor, count(*) filter (where quality & %s <> 0) spike
           from wg.observation where ts >= %s and ts < %s group by 1""", (d.bad, d.bad, d.bad, FLAG_OUT_OF_RANGE, FLAG_SPIKE, d.t0, d.t1)).fetchall()}
    rows = []
    for t in tags:
        s = st.get(t["num"])
        if s and (s["zero"] or s["neg"] or s["oor"] or s["spike"]):
            rows.append({"sensor": f"{t['device_name']}: {t['code']}", "site": t["site_name"], "q": t["quantity"], "n": int(s["good"]), "zero": int(s["zero"]), "zshare": pct(int(s["zero"]), int(s["good"])),
                         "neg": int(s["neg"]), "oor": int(s["oor"]), "spike": int(s["spike"]),
                         "read": "Abnormal: negative or flagged readings" if s["neg"] or s["oor"] or s["spike"] else "Zero readings: genuine only if the asset was off"})
    rows.sort(key=lambda r: -(r["neg"] + r["oor"] + r["spike"] + r["zero"]))
    idle = r_ph_idle(d, p)["tables"][0]
    return {"kpis": [kpi("Channels with zero readings", sum(1 for r in rows if r["zero"]), None, None, "neutral"), kpi("Channels with abnormal readings", sum(1 for r in rows if r["neg"] or r["oor"] or r["spike"]), None, "negative, out of range or spike", "bad" if any(r["neg"] or r["oor"] or r["spike"] for r in rows) else "good"),
                     kpi("Suspect zero-flow days", len(idle["rows"]), None, "pumps ran but flow read zero or no flow", "bad" if idle["rows"] else "good")],
            "chart": None,
            "tables": [table("Channels with zero or abnormal readings", [col("sensor", "Sensor"), col("site", "Site"), col("q", "Measures"), col("n", "Good readings", None, True), col("zero", "Zero", None, True),
                                                                          col("zshare", "Zero share", "%", True), col("neg", "Negative", None, True), col("oor", "Out of range", None, True),
                                                                          col("spike", "Spikes", None, True), col("read", "Reading")], rows, None if rows else "No zero or abnormal readings in this period."),
                       table("Zero flow while pumps ran (suspected anomaly, verification pending)", idle["columns"], idle["rows"], idle["note"])],
            "notes": ["A zero is genuine when the asset is off and an anomaly when it is running. WaterGrid can compare only where it has both: pump houses (pump hours against flow). "
                      "Elsewhere a zero is listed but not judged."]}


@report(85, 10, "Sensor Calibration Due Report", "Identify sensors requiring calibration", status="partial",
        needs="Last calibration dates for the devices that have none")
def r_io_calibration(d: Data, p: dict) -> dict:
    asof = d.end
    cert = {r["device_id"]: r for r in d.conn.execute("select distinct on (device_id) device_id, certificate_ref, valid_to, state from wg.calibration order by device_id, valid_to desc nulls last").fetchall()}
    rows = []
    for x in _devices(d):
        due = x["lastcal"] + timedelta(days=x["intv"]) if x["lastcal"] and x["intv"] else None
        c = cert.get(x["id"])
        left = (due - asof).days if due else None
        rows.append({"code": x["code"], "name": x["name"], "site": x["site_name"], "last": x["lastcal"].isoformat() if x["lastcal"] else NOT_RECORDED, "intv": x["intv"],
                     "due": due.isoformat() if due else NOT_RECORDED, "left": left, "cert": f"{c['certificate_ref']} ({c['state']}, to {c['valid_to']})" if c else NOT_RECORDED,
                     "status": "Calibration unknown: no date recorded" if not x["lastcal"] else "No interval recorded" if not x["intv"] else f"Overdue by {-left} days" if left < 0 else
                     f"Due in {left} days" if left <= 30 else "Calibrated"})
    rows.sort(key=lambda r: (r["left"] is None, r["left"] if r["left"] is not None else 0))
    return {"kpis": [kpi("Overdue", sum(r["status"].startswith("Overdue") for r in rows), f"of {len(rows)}", None, "bad" if any(r["status"].startswith("Overdue") for r in rows) else "good"),
                     kpi("Due in 30 days", sum(r["status"].startswith("Due") for r in rows)), kpi("Calibration unknown", sum(r["status"].startswith("Calibration unknown") for r in rows), None, None, "warn")],
            "chart": chart("bar", "k", [("n", "Devices")], [{"k": k, "n": v} for k, v in Counter("Overdue" if r["status"].startswith("Overdue") else "Due in 30 days" if r["status"].startswith("Due") else "Calibrated" if r["status"] == "Calibrated" else "Unknown" for r in rows).items()], None, "Devices by calibration status"),
            "tables": [table("Calibration status", [col("code", "Device"), col("name", "Name"), col("site", "Site"), col("last", "Last calibration"), col("intv", "Interval", "days", True), col("due", "Next due"),
                                                    col("left", "Days left", "days", True), col("cert", "Certificate"), col("status", "Status")], rows, None if rows else "No device is registered.")],
            "notes": [f"Next due = last calibration + the device's calibration interval. Days left are counted to {asof:%d %b %Y}, the end of the period.",
                      "Certificates come from the calibration register (empty today). Devices with no recorded calibration date cannot be judged."]}


@report(86, 10, "Gateway & Network Connectivity Report", "Monitor gateways, routers and communication infrastructure", status="needs_data",
        needs="Gateways, routers and SIMs: their register, signal strength and link status")
def r_io_gateways(d: Data, p: dict) -> dict:
    end, last = _end(d), _dev_last(d)
    sites: dict = {}
    for x in _devices(d):
        a = last.get(x["id"])
        s = sites.setdefault(x["site"], {"site": x["site_name"], "type": x["site_type"], "devices": 0, "active": 0, "last": None, "gateway": NOT_RECORDED, "signal": NOT_RECORDED})
        s["devices"] += 1
        s["active"] += _state(a["last_ts"] if a else None, end) == "Active"
        if a and (s["last"] is None or a["last_ts"] > s["last"]):
            s["last"] = a["last_ts"]
    rows = [{**s, "last": _ist(s["last"]) if s["last"] else "No reading"} for s in sites.values()]
    return {"kpis": [kpi("Gateways recorded", 0, None, "no gateway or router is registered", "warn"), kpi("Sites communicating", f"{sum(1 for r in rows if r['active'])} / {len(rows)}", None, "at least one active device")],
            "chart": None,
            "tables": [table("Communication by site", [col("site", "Site"), col("type", "Type"), col("devices", "Devices", None, True), col("active", "Active devices", None, True),
                                                       col("last", "Last reading (IST)"), col("gateway", "Gateway / router"), col("signal", "Signal strength")], rows),
                       _gap_table("Not recorded", ("Gateway and router register", "SIM and network provider", "Signal strength and link quality", "Gateway uptime"))],
            "notes": ["Devices report straight to Mirrant Cloud and WaterGrid sees only their readings, so network equipment cannot be monitored. Per-site communication is derived from the device readings."]}


@report(87, 10, "IoT Hardware Lifecycle & Replacement Report", "Track equipment age, condition and replacement requirements", status="needs_data",
        needs="Installation dates, warranty, condition assessments and replacement plans for each device")
def r_io_lifecycle(d: Data, p: dict) -> dict:
    iss = Counter(r["device_id"] for r in d.conn.execute(
        "select t.device_id from wg.quality_issue i join wg.tag t on t.id = i.tag_id where i.status <> 'resolved' and i.started_at < %s", (d.t1,)).fetchall())
    rows = [{"code": x["code"], "name": x["name"], "site": x["site_name"], "type": x["vtype"] or NOT_RECORDED, "status": x["status"], "issues": iss.get(x["id"], 0), "installed": NOT_RECORDED,
             "age": NOT_RECORDED, "condition": NOT_RECORDED, "replace": NOT_RECORDED} for x in _devices(d)]
    return {"kpis": [kpi("Devices with an age", 0, f"of {len(rows)}", "no installation date is recorded", "warn"), kpi("Devices with open data issues", sum(1 for r in rows if r["issues"]), None, None, "warn" if any(r["issues"] for r in rows) else "good"),
                     kpi("Registry status not active", sum(r["status"] != "active" for r in rows))],
            "chart": None,
            "tables": [table("Device lifecycle", [col("code", "Device"), col("name", "Name"), col("site", "Site"), col("type", "Model"), col("installed", "Installed on"), col("age", "Age"),
                                                  col("condition", "Condition"), col("replace", "Replacement due"), col("status", "Registry status"), col("issues", "Open data issues", None, True)], rows)],
            "notes": ["Age, condition and replacement need installation and maintenance records that WaterGrid does not hold, so none is estimated. Registry status and open data-quality issues are real."]}


@report(88, 10, "IoT Device Installation & Commissioning Report", "Track installation, testing and commissioning status", status="partial",
        needs="Installation dates and test or commissioning sign-off records for each device")
def r_io_commissioning(d: Data, p: dict) -> dict:
    last = _dev_last(d)
    rows = []
    for x in _devices(d):
        a = last.get(x["id"])
        rows.append({"code": x["code"], "name": x["name"], "site": x["site_name"], "status": x["status"], "first": _ist(a["first_ts"]) if a else "No reading yet", "installed": NOT_RECORDED, "signoff": NOT_RECORDED,
                     "stage": "Mapping pending: not commissioned" if x["status"] == "pending_mapping" else "Reporting data" if a else "Registered, no data yet"})
    c = Counter(r["stage"] for r in rows)
    return {"kpis": [kpi("Reporting data", c["Reporting data"], f"of {len(rows)}", None, "good"), kpi("Mapping pending", c["Mapping pending: not commissioned"], None, None, "warn" if c["Mapping pending: not commissioned"] else "good"),
                     kpi("Registered, no data yet", c["Registered, no data yet"], None, None, "warn" if c["Registered, no data yet"] else "good")],
            "chart": chart("bar", "k", [("n", "Devices")], [{"k": k, "n": v} for k, v in c.items()], None, "Devices by commissioning stage"),
            "tables": [table("Commissioning status", [col("code", "Device"), col("name", "Name"), col("site", "Site"), col("status", "Registry status"), col("first", "First reading seen (IST)"),
                                                      col("stage", "Stage"), col("installed", "Installed on"), col("signoff", "Commissioning sign-off")], rows)],
            "notes": ["Stage comes from the registry status and whether the device has ever sent a reading. Installation dates and test or sign-off records are not stored, so they are not shown."]}


# ================================================================================================ 11. Integration & Data Quality

def _batches(d: Data) -> list[dict]:
    """Import batches whose data overlaps the period."""
    return d.conn.execute(
        """select b.id, b.source, b.file_name, b.status, b.skipped_reason, b.error, b.rows_read, b.rows_loaded, b.rows_bad, b.first_ts, b.last_ts, b.started_at, b.finished_at,
                  b.parser_version, b.schema_version, b.file_sha256, b.tag_id, t.num tag_num, t.code tag, dv.name device,
                  (select count(*) from wg.rejected_row r where r.batch_id = b.id) rejected,
                  exists (select 1 from wg.observation o where o.tag_num = t.num and o.ts = b.first_ts) first_stored
           from wg.import_batch b left join wg.tag t on t.id = b.tag_id left join wg.device dv on dv.id = t.device_id
           where (b.first_ts is null or b.first_ts < %s) and (b.last_ts is null or b.last_ts >= %s) order by b.started_at, b.file_name""", (d.t1, d.t0)).fetchall()


@report(89, 11, "Mirrant Integration Status Report", "Monitor integration of existing Mirrant devices")
def r_in_mirrant(d: Data, p: dict) -> dict:
    end, last = _end(d), _dev_last(d)
    devs = [x for x in _devices(d) if x["vendor"] == "mirrant"]
    rows = []
    for x in devs:
        a = last.get(x["id"])
        rows.append({"code": x["code"], "vid": x["vid"], "site": x["site_name"], "status": x["status"], "tags": x["tags"], "state": _state(a["last_ts"] if a else None, end),
                     "last": _ist(a["last_ts"]) if a else "Never"})
    bs = _batches(d)
    st = Counter(b["status"] for b in bs)
    lineage = [{"status": k, "files": v, "read": sum(b["rows_read"] or 0 for b in bs if b["status"] == k), "loaded": sum(b["rows_loaded"] or 0 for b in bs if b["status"] == k),
                "bad": sum(b["rows_bad"] or 0 for b in bs if b["status"] == k)} for k, v in sorted(st.items())]
    live = sum(r["state"] == "Active" for r in rows)
    return {"kpis": [kpi("Mirrant devices integrated", len(rows), None, f"{live} sending data", "good" if rows and live == len(rows) else "warn"), kpi("Data mode", "Export snapshot" if getattr(d, "mode", "export") == "export" else "Live", None, f"data up to {_ist(d.data_end)} IST"),
                     kpi("Import files", len(bs), None, ", ".join(f"{v} {k}" for k, v in sorted(st.items())) or "none in this period")],
            "chart": chart("bar", "k", [("n", "Devices")], [{"k": k, "n": v} for k, v in Counter(r["state"] for r in rows).items()], None, "Mirrant devices by state"),
            "tables": [table("Mirrant devices", [col("code", "Device"), col("vid", "Mirrant device ID"), col("site", "Site"), col("status", "Registry status"), col("tags", "Channels mapped", None, True),
                                                 col("state", "Communication"), col("last", "Last good reading (IST)")], rows, None if rows else "No Mirrant device is registered."),
                       table("History import status", [col("status", "Batch status"), col("files", "Files", None, True), col("read", "Rows read", None, True), col("loaded", "Rows loaded", None, True),
                                                       col("bad", "Rows rejected", None, True)], lineage, None if lineage else "No history file overlaps this period.")],
            "notes": ["Source: the device registry and the import lineage (wg.import_batch). 'Communication' follows the Active rule of R080. In export mode data is a snapshot loaded from Mirrant files, not a live feed."]}


@report(90, 11, "External Vendor Integration Status Report", "Monitor additional vendor equipment connectivity", status="needs_data",
        needs="Equipment from vendors other than Mirrant, and a connector for each")
def r_in_vendors(d: Data, p: dict) -> dict:
    end, last = _end(d), _dev_last(d)
    v: dict = {}
    for x in _devices(d):
        a = last.get(x["id"])
        r = v.setdefault(x["vendor"], {"vendor": x["vendor"], "devices": 0, "active": 0, "last": None, "connector": "Mirrant Cloud (IOsense) API / export files" if x["vendor"] == "mirrant" else NOT_RECORDED})
        r["devices"] += 1
        r["active"] += _state(a["last_ts"] if a else None, end) == "Active"
        if a and (r["last"] is None or a["last_ts"] > r["last"]):
            r["last"] = a["last_ts"]
    rows = [{**r, "last": _ist(r["last"]) if r["last"] else "No reading"} for r in v.values()]
    ext = [r for r in rows if r["vendor"] != "mirrant"]
    return {"kpis": [kpi("External vendors", len(ext), None, "no non-Mirrant equipment is registered" if not ext else None, "warn" if not ext else "good"), kpi("Vendors registered", len(rows)),
                     kpi("Devices from external vendors", sum(r["devices"] for r in ext))],
            "chart": None,
            "tables": [table("Vendors", [col("vendor", "Vendor"), col("devices", "Devices", None, True), col("active", "Active", None, True), col("last", "Last reading (IST)"), col("connector", "Connector")], rows),
                       _gap_table("Needed to monitor an external vendor", ("Vendor equipment register", "Connector or API for each vendor", "Mapping to WaterGrid parameters"))],
            "notes": ["Every registered device is a Mirrant device. When other vendors are added they will appear in the vendor table with their own connectivity."]}


@report(91, 11, "Device & Sensor Parameter Mapping Report", "Verify source-to-WaterGrid parameter mapping")
def r_in_mapping(d: Data, p: dict) -> dict:
    tags = d.conn.execute(
        """select t.code, t.name, t.quantity, t.unit, t.range_min, t.range_max, t.vendor_label, dv.name device, dv.status dev, s.name site
           from wg.tag t join wg.device dv on dv.id = t.device_id join wg.site s on s.id = dv.site_id
           where dv.merged_into is null and s.merged_into is null order by s.name, dv.name, t.code""").fetchall()
    rows = [{"device": t["device"], "site": t["site"], "source": t["vendor_label"] or NOT_RECORDED, "code": t["code"], "name": t["name"], "q": t["quantity"], "unit": t["unit"] or "-",
             "range": f"{t['range_min']:g} to {t['range_max']:g}" if t["range_min"] is not None and t["range_max"] is not None else NOT_RECORDED,
             "map": "Mapped" if t["vendor_label"] else "Source label not recorded", "dev": t["dev"]} for t in tags]
    summ = defaultdict(lambda: {"n": 0, "mapped": 0})
    for r in rows:
        summ[r["q"]]["n"] += 1
        summ[r["q"]]["mapped"] += r["map"] == "Mapped"
    ok = sum(r["map"] == "Mapped" for r in rows)
    pend = sum(1 for r in rows if r["dev"] == "pending_mapping")
    return {"kpis": [kpi("Channels with a source label", f"{ok} / {len(rows)}", None, None, "good" if rows and ok == len(rows) else "warn"), kpi("Devices pending mapping", len({r["device"] for r in rows if r["dev"] == "pending_mapping"}), None, f"{pend} channels", "warn" if pend else "good"),
                     kpi("Measurement types", len(summ))],
            "chart": chart("bar", "q", [("n", "Channels"), ("mapped", "With source label")], [{"q": k, **v} for k, v in sorted(summ.items())], None, "Channels by measurement type"),
            "tables": [table("By measurement type", [col("q", "Measurement"), col("n", "Channels", None, True), col("mapped", "With source label", None, True)], [{"q": k, **v} for k, v in sorted(summ.items())]),
                       table("Channel mapping", [col("device", "Device"), col("site", "Site"), col("source", "Source label (Mirrant)"), col("code", "WaterGrid code"), col("name", "WaterGrid name"),
                                                 col("q", "Measures"), col("unit", "Unit"), col("range", "Expected range"), col("map", "Mapping"), col("dev", "Device status")], rows)],
            "notes": ["Each row links the vendor's parameter label to the WaterGrid code, unit and expected range. 'Source label not recorded' means the channel was registered without the vendor's label, "
                      "so its mapping cannot be checked against the source. Devices with status pending_mapping are not yet mapped."]}


@report(92, 11, "Live Data Synchronisation Report", "Monitor data refresh and synchronisation status")
def r_in_sync(d: Data, p: dict) -> dict:
    mode, last, now = getattr(d, "mode", "export"), _dev_last(d), datetime.now(IST)
    site_last: dict = {}
    for x in _devices(d):
        a = last.get(x["id"])
        if a and (x["site"] not in site_last or a["last_ts"] > site_last[x["site"]]):
            site_last[x["site"]] = a["last_ts"]
    rows = []
    for s in d.sites():
        t = site_last.get(s["code"])
        behind = max(0.0, (d.data_end - t).total_seconds() / 3600) if t else None
        rows.append({"site": s["name"], "type": s["site_type"], "last": _ist(t) if t else "No reading", "behind": _r(behind, 1), "wall": _r((now - t).total_seconds() / 3600, 1) if t else None,
                     "state": "No readings" if not t else "Current" if behind <= 1 else "Behind the newest data"})
    c = Counter(r["state"] for r in rows)
    lag = (now - d.data_end).total_seconds() / 3600
    return {"kpis": [kpi("Data mode", "Export snapshot" if mode == "export" else "Live", None, "loaded from Mirrant files; refreshed by import" if mode == "export" else "refreshed from the live feed", "warn" if mode == "export" else "good"),
                     kpi("Newest data", _ist(d.data_end), None, f"{_r(lag, 1)} h before now"), kpi("Sites current", f"{c['Current']} / {len(rows)}", None, "within 1 h of the newest data", "good" if rows and c["Current"] == len(rows) else "warn")],
            "chart": chart("bar", "k", [("n", "Sites")], [{"k": k, "n": v} for k, v in c.items()], None, "Sites by synchronisation state"),
            "tables": [table("Data freshness by site", [col("site", "Site"), col("type", "Type"), col("last", "Last good reading (IST)"), col("behind", "Behind newest data", "h", True),
                                                         col("wall", "Age at report time", "h", True), col("state", "State")], rows, None if rows else "No site is registered.")],
            "notes": ["In export mode WaterGrid shows a snapshot, so 'age at report time' is large by design and is not a fault. 'Behind the newest data' compares each site with the newest reading in the whole system.",
                      "Current = last good reading within 1 hour of the newest stored reading."]}


@report(93, 11, "Historical Data Migration Report", "Track migrated, pending and rejected historical records")
def r_in_migration(d: Data, p: dict) -> dict:
    bs = _batches(d)
    rows = [{"file": b["file_name"], "device": b["device"] or "-", "tag": b["tag"] or "-", "status": b["status"], "read": b["rows_read"], "loaded": b["rows_loaded"], "bad": b["rows_bad"],
             "from": _ist(b["first_ts"]) if b["first_ts"] else None, "to": _ist(b["last_ts"]) if b["last_ts"] else None, "at": _ist(b["finished_at"]) if b["finished_at"] else "Not finished",
             "parser": b["parser_version"] or "-", "note": _clean_error(b["error"] or b["skipped_reason"])} for b in bs]
    rej = d.conn.execute("select r.status, count(*) n from wg.rejected_row r join wg.import_batch b on b.id = r.batch_id where b.id = any(%s) group by 1", ([b["id"] for b in bs],)).fetchall() if bs else []
    rs = {r["status"]: int(r["n"]) for r in rej}
    done = [b for b in bs if b["status"] == "done"]
    return {"kpis": [kpi("Files migrated", len(done), f"of {len(bs)}", None, "good" if bs and len(done) == len(bs) else "warn"), kpi("Rows loaded", sum(b["rows_loaded"] or 0 for b in done)),
                     kpi("Batches not complete", sum(b["status"] in ("failed", "running") for b in bs), None, "failed or still running", "bad" if any(b["status"] in ("failed", "running") for b in bs) else "good"),
                     kpi("Rejected rows awaiting review", rs.get("open", 0), None, f"{rs.get('corrected', 0)} corrected, {rs.get('ignored', 0)} ignored", "warn" if rs.get("open") else "good")],
            "chart": chart("bar", "k", [("n", "Files")], [{"k": k, "n": v} for k, v in Counter(b["status"] for b in bs).items()], None, "Files by status") if bs else None,
            "tables": [table("History files", [col("file", "File"), col("device", "Device"), col("tag", "Channel"), col("status", "Status"), col("read", "Rows read", None, True), col("loaded", "Loaded", None, True),
                                               col("bad", "Rejected", None, True), col("from", "Data from (IST)"), col("to", "Data to (IST)"), col("at", "Finished (IST)"), col("parser", "Parser"), col("note", "Note")], rows,
                             None if rows else "No history file overlaps this period.")],
            "notes": ["Files are listed when their data overlaps the chosen period. 'Not complete' = failed or still running. 'Pending' files that have not been tried yet are not known to WaterGrid, "
                      "so only attempted imports appear. Error text has connection details removed."]}


@report(94, 11, "Missing, Stale & Invalid Data Report", "Identify unreliable or unavailable measurements")
def r_in_invalid(d: Data, p: dict) -> dict:
    iss = d.conn.execute(
        """select i.rule_code, r.name rule, i.severity, i.status, i.started_at, i.ended_at, s.name site, dv.name device, t.code tag
           from wg.quality_issue i join wg.quality_rule r on r.code = i.rule_code left join wg.tag t on t.id = i.tag_id left join wg.device dv on dv.id = coalesce(t.device_id, i.device_id)
           left join wg.site s on s.id = dv.site_id where i.started_at < %s and coalesce(i.ended_at, 'infinity'::timestamptz) >= %s order by i.started_at limit 2000""", (d.t1, d.t0)).fetchall()
    by_rule = defaultdict(lambda: {"open": 0, "resolved": 0, "ack": 0})
    for i in iss:
        by_rule[i["rule"]]["open" if i["status"] == "open" else "resolved" if i["status"] == "resolved" else "ack"] += 1
    summ = [{"rule": k, "open": v["open"], "ack": v["ack"], "resolved": v["resolved"], "all": sum(v.values())} for k, v in sorted(by_rule.items(), key=lambda kv: -sum(kv[1].values()))]
    flags = d.conn.execute(
        """select count(*) filter (where quality & %s <> 0) oor, count(*) filter (where quality & %s <> 0) spike, count(*) total from wg.observation where ts >= %s and ts < %s""",
        (FLAG_OUT_OF_RANGE, FLAG_SPIKE, d.t0, d.t1)).fetchone()
    rows = [{"rule": i["rule"], "sev": i["severity"], "status": i["status"], "site": i["site"] or "-", "device": i["device"] or "-", "tag": i["tag"] or "-", "from": _ist(i["started_at"]),
             "to": _ist(i["ended_at"]) if i["ended_at"] else "Still open"} for i in iss]
    return {"kpis": [kpi("Data quality issues", len(iss), None, f"{sum(r['open'] for r in summ)} open", "bad" if any(r["open"] for r in summ) else "good"), kpi("Out-of-range readings", int(flags["oor"]), None, "left out of reports"),
                     kpi("Spike readings", int(flags["spike"]), None, "left out of reports"), kpi("Readings checked", int(flags["total"]))],
            "chart": chart("bar", "rule", [("all", "Issues")], summ, None, "Issues by rule") if summ else None,
            "tables": [table("Issues by rule", [col("rule", "Rule"), col("open", "Open", None, True), col("ack", "Acknowledged", None, True), col("resolved", "Resolved", None, True), col("all", "Total", None, True)], summ,
                             None if summ else "No data quality issue was active in this period."),
                       table("Issues", [col("rule", "Rule"), col("sev", "Severity"), col("status", "Status"), col("site", "Site"), col("device", "Device"), col("tag", "Channel"), col("from", "From (IST)"),
                                        col("to", "To (IST)")], rows)],
            "notes": ["Issues come from the WaterGrid data quality rules: missing data, communication loss, flat-line, out-of-range, rate spike, counter reset, invalid payload, null value and calibration. "
                      "At most 2,000 issues are listed."]}


@report(95, 11, "Duplicate Data & Rejected Records Report", "Track duplicate observations and rejected records")
def r_in_rejected(d: Data, p: dict) -> dict:
    bs = _batches(d)
    dups = [{"file": b["file_name"], "status": b["status"], "sha": (b["file_sha256"] or "")[:12], "reason": _clean_error(b["skipped_reason"]) or "-", "at": _ist(b["started_at"])} for b in bs if b["status"] == "skipped"]
    rej = d.conn.execute(
        """select r.reason_code, r.status, b.file_name, r.row_no, left(r.raw, 80) raw from wg.rejected_row r join wg.import_batch b on b.id = r.batch_id where b.id = any(%s) order by b.file_name, r.row_no limit 1000""",
        ([b["id"] for b in bs],)).fetchall() if bs else []
    by = defaultdict(lambda: {"open": 0, "corrected": 0, "ignored": 0})
    for r in rej:
        by[r["reason_code"]][r["status"]] += 1
    summ = [{"reason": k, **v, "all": sum(v.values())} for k, v in sorted(by.items())]
    return {"kpis": [kpi("Duplicate files skipped", len(dups), None, "same file already loaded", "neutral"), kpi("Rejected rows", len(rej), None, None, "warn" if rej else "good"),
                     kpi("Awaiting review", sum(r["status"] == "open" for r in rej), None, None, "bad" if any(r["status"] == "open" for r in rej) else "good")],
            "chart": chart("bar", "reason", [("all", "Rows")], summ, None, "Rejected rows by reason") if summ else None,
            "tables": [table("Duplicate files skipped", [col("file", "File"), col("status", "Status"), col("sha", "SHA-256 (start)"), col("reason", "Reason"), col("at", "Tried at (IST)")], dups,
                             None if dups else "No duplicate file was skipped."),
                       table("Rejected rows by reason", [col("reason", "Reason"), col("open", "Open", None, True), col("corrected", "Corrected", None, True), col("ignored", "Ignored", None, True), col("all", "Total", None, True)], summ,
                             None if summ else "No row was rejected."),
                       table("Rejected rows", [col("file", "File"), col("row_no", "Row", None, True), col("reason_code", "Reason"), col("status", "Status"), col("raw", "Raw row (start)")], rej)],
            "notes": ["Duplicate observations cannot be stored (each channel and time is unique), so duplicates appear as files skipped because their SHA-256 matched an earlier import. "
                      "Rejected rows are source rows that failed validation and are kept for review. At most 1,000 are listed."]}


@report(96, 11, "Source vs WaterGrid Data Reconciliation Report", "Validate consistency between source systems and WaterGrid 360")
def r_in_reconcile(d: Data, p: dict) -> dict:
    rows = []
    for b in _batches(d):
        if b["status"] != "done":
            continue
        unacc = (b["rows_read"] or 0) - (b["rows_loaded"] or 0) - (b["rows_bad"] or 0)
        rows.append({"file": b["file_name"], "tag": b["tag"] or "-", "read": b["rows_read"], "loaded": b["rows_loaded"], "bad": b["rows_bad"], "unacc": unacc,
                     "counts": "Counts reconcile" if unacc == 0 else f"Mismatch: {abs(unacc)} row(s) {'unaccounted' if unacc > 0 else 'extra'}",
                     "rej": b["rejected"], "rejok": "Matches" if b["rejected"] == (b["rows_bad"] or 0) else f"Differs: {b['rejected']} kept, {b['rows_bad']} counted",
                     "first": "First reading stored" if b["first_stored"] else "First reading not found" if b["first_ts"] else "No first reading", "hash": "Recorded" if b["file_sha256"] else "Missing"})
    bad = [r for r in rows if r["counts"] != "Counts reconcile" or r["rejok"] != "Matches" or r["first"] == "First reading not found"]
    return {"kpis": [kpi("Files reconciled", f"{len(rows) - len(bad)} / {len(rows)}", None, None, "good" if rows and not bad else "warn" if bad else "neutral"), kpi("Rows read from source", sum(r["read"] or 0 for r in rows)),
                     kpi("Rows unaccounted", sum(max(r["unacc"], 0) for r in rows), None, "read, but neither loaded nor rejected", "bad" if any(r["unacc"] > 0 for r in rows) else "good")],
            "chart": None,
            "tables": [table("Reconciliation by file", [col("file", "File"), col("tag", "Channel"), col("read", "Rows read", None, True), col("loaded", "Loaded", None, True), col("bad", "Rejected", None, True),
                                                       col("counts", "Row counts"), col("rejok", "Rejected rows kept"), col("first", "Start of data"), col("hash", "File checksum")], rows,
                             None if rows else "No completed import overlaps this period.")],
            "notes": ["Checks: rows read = loaded + rejected; every rejected row is kept for review; the first reading of the file is stored; the file's SHA-256 is recorded.",
                      "A value-by-value comparison with the original files needs those files on the server: run `python -m app.cli reconcile`. This report uses only what the database holds."]}


# ================================================================================================ run

def default_period(conn, mode: str, kind: str, clock: str = "data") -> tuple[date, date]:
    end = datetime.now(IST).date() if clock == "now" else data_end(conn, mode).astimezone(IST).date()
    span = {"day": 0, "hourly": 0, "monthly": 59}.get(kind, 6)
    return end - timedelta(days=span), end


def data_end(conn, mode: str) -> datetime:
    if mode == "export":
        r = conn.execute("select max(last_ts) t from wg.import_batch where status = 'done'").fetchone()
        if r and r["t"]:
            return r["t"]
        return conn.execute("select coalesce(max(ts), now()) t from wg.tag_latest").fetchone()["t"]
    return datetime.now(timezone.utc)


# ================================================================================================ common reporting framework
# Reports in these categories (4 Water Treatment Plant, 5 Water Quality & Safety, 6 Pump Houses, 7 Reservoirs, 8 Distribution,
# 9 Electricity & Energy, 10 IoT Devices & Sensors, 11 Integration & Data Quality) carry the common reporting framework from the gap analysis: a data reliability summary and report information with a review and approval block.

FRAMEWORK_CATEGORIES = (4, 5, 6, 7, 8, 9, 10, 11)
REPORT_VERSION = "1.0"
HEARTBEAT_MIN = 15                # devices send at least one reading every 15 minutes, so a 15-minute interval without one is a gap
NO_TELEMETRY_REPORTS = {"R041"}   # works from the incident register only: no readings sit behind it
SCOPE_NOTE = {4: "all channels of the water treatment plant", 5: "all channels of the water treatment plant (online analysers)",
              6: "all channels of the pump houses", 7: "all channels of the reservoirs and storage tanks",
              8: "all channels of the bulk, trunk and distribution meters", 9: "the energy meter channels (kWh counters)",
              10: "every registered device channel", 11: "every registered device channel"}


def _scope_tags(d: Data, category: int) -> list[dict]:
    """The channels a report category stands on, used to count expected and received readings."""
    tags = d.tags()
    if category in (4, 5):
        return [t for t in tags if t["site"] == WTP_SITE]
    if category == 6:
        return [t for t in tags if t["site_type"] == "pump_house"]
    if category == 7:
        return [t for t in tags if t["site_type"] in RESERVOIR_TYPES]
    if category == 8:
        return [t for t in tags if t["site_type"] in BULK_LABEL]
    if category == 9:
        return [t for t in tags if re.fullmatch(r"STATION_DAILY_KWH|EM\d+_DAILY_KWH", t["code"])]
    return list(tags)


def _frequency(period: str, start: date, end: date) -> str:
    n = (end - start).days + 1
    return {"hourly": "Hourly", "day": "Daily", "monthly": "Monthly"}.get(period) or (
        "Daily" if n == 1 else "Weekly" if n == 7 else "Monthly" if 28 <= n <= 31 else f"Custom range ({n} days)")


def _reliability_status(expected: int, valid: int, sample: int, include_sample: bool) -> tuple[str, str]:
    """Data status label and tone. Nothing here is independently verified, so 'Verified' is never claimed."""
    if include_sample and sample:
        return "Demonstration data included", "warn"
    if not expected or not valid:
        return "No data", "bad"
    if valid < expected:
        return "Partial data", "warn"
    return "Data complete (not independently verified)", "good"


def _scope_reliability(d: Data, rd, include_sample: bool) -> dict:
    """Expected vs received readings for the channels a framework category stands on."""
    sites = _scope_tags(d, rd.category)
    nums = sorted({t["num"] for t in sites})
    end = min(d.t1, d.data_end)
    step = timedelta(minutes=HEARTBEAT_MIN)
    intervals = max(0, -(-int((end - d.t0).total_seconds()) // int(step.total_seconds())))
    expected = intervals * len(nums)
    valid = rejected = sample = 0
    if nums and intervals:
        valid = d.conn.execute(
            """select count(*) n from (select tag_num, floor(extract(epoch from ts - %s) / %s) b from wg.observation
                                      where tag_num = any(%s) and ts >= %s and ts < %s and quality & %s = 0 group by 1, 2) x""",
            (d.t0, step.total_seconds(), nums, d.t0, end, d.bad)).fetchone()["n"]
        r = d.conn.execute(
            """select count(*) filter (where quality & %s <> 0) rej, count(*) filter (where quality & %s <> 0) smp
               from wg.observation where tag_num = any(%s) and ts >= %s and ts < %s""",
            (OUT_OF_RANGE | SPIKE, SAMPLE, nums, d.t0, end)).fetchone()
        rejected, sample = r["rej"], r["smp"]
    codes = sorted({t["site"] for t in sites})
    devs = d.conn.execute(
        """select count(*) n, count(dv.last_calibration_on) dated,
                  count(*) filter (where dv.last_calibration_on is not null
                                   and dv.last_calibration_on + dv.calibration_interval_days < %s) overdue
           from wg.device dv join wg.site s on s.id = dv.site_id
           where dv.merged_into is null and s.merged_into is null and s.code = any(%s)""", (d.end, codes)).fetchone() if codes else {"n": 0, "dated": 0, "overdue": 0}
    return {"channels": len(nums), "expected": expected, "valid": valid, "rejected": rejected, "sample": sample, "devices": devs}


def _framework(d: Data, rd, scheme: dict | None, site_name: str | None, start: date, end: date, include_sample: bool,
               user_name: str, mode: str) -> tuple[list, list, list]:
    """KPI, tables and notes that add the common reporting framework to a report."""
    kpis, tables = [], []
    day_done = d.data_end >= d.t1
    if rd.id not in NO_TELEMETRY_REPORTS:
        x = _scope_reliability(d, rd, include_sample)
        status, tone = _reliability_status(x["expected"], x["valid"], x["sample"], include_sample)
        completeness = pct(x["valid"], x["expected"])
        dv = x["devices"]
        calib = (f"{dv['dated']} of {dv['n']} devices have a calibration date; {dv['overdue']} overdue" if dv["n"] else NOT_RECORDED)
        rows = [("Data status", status),
                ("Channels in scope", f"{x['channels']} ({SCOPE_NOTE[rd.category]})"),
                ("Total expected readings", x["expected"]), ("Valid received readings", x["valid"]),
                ("Missing readings", x["expected"] - x["valid"]),
                ("Rejected readings (out of range or spike)", x["rejected"]),
                ("Duplicate readings", 0),
                ("Demonstration (sample) readings", f"{x['sample']} ({'included in this report' if include_sample else 'excluded'})"),
                ("Data completeness", f"{completeness:g} %" if completeness is not None else "No data expected"),
                ("Source system", "Mirrant Cloud (IOsense) field devices"),
                ("Last synchronisation", f"{_ist(d.data_end)} IST"),
                ("Reporting day complete", "Yes" if day_done else f"No: {d.days[-1].strftime('%d %b')} is incomplete, data only up to {_ist(d.data_end)} IST"),
                ("Calibration status", calib),
                ("Verification status", "Online sensor readings only; laboratory or field verification is not recorded in WaterGrid")]
        tables.append(table("Data reliability summary", [col("item", "Item"), col("value", "Value")],
                            [{"item": a, "value": b} for a, b in rows],
                            f"A reading is expected every {HEARTBEAT_MIN} minutes from each channel, up to the last data received. A reading counts as "
                            f"valid when its {HEARTBEAT_MIN}-minute interval holds at least one good reading. Each channel stores one reading per "
                            "timestamp, so duplicates cannot occur."))
        kpis.append(kpi("Data reliability", status, None, f"{completeness:g} % of expected readings received" if completeness is not None else None, tone))
    approval = [("Report ID and version", f"{rd.id} · v{REPORT_VERSION}"),
                ("Scheme", f"{scheme['name']} ({scheme['code']})" if scheme else NOT_RECORDED),
                ("Location", f"{scheme['mandal']}, {scheme['district']}, {scheme['state']}" if scheme else NOT_RECORDED),
                ("Site filter", site_name or "All sites"),
                ("Reporting frequency", _frequency(rd.period, start, end)),
                ("Report type", f"Historical snapshot: data imported up to {_ist(d.data_end)} IST" if mode == "export" else "Live: data up to the time of generation"),
                ("Prepared by", user_name), ("Verified by", "Pending"), ("Approved by", "Pending"), ("Approval status", "Not yet reviewed")]
    tables.append(table("Report information and approval", [col("item", "Item"), col("value", "Value")],
                        [{"item": a, "value": b} for a, b in approval],
                        ""))
    return kpis, tables, []


def run(conn, report_id: str, start: date | None, end: date | None, site: str | None, include_sample: bool,
        user_name: str, mode: str = "export") -> dict:
    rd = REPORTS.get(report_id)
    if rd is None:
        raise ReportError("Unknown report")
    if start is None or end is None:
        start, end = default_period(conn, mode, rd.period, rd.clock)
    if rd.period == "day":
        start = end
    if end < start:
        raise ReportError("The end date is before the start date")
    limit = {"hourly": MAX_DAYS_HOURLY, "monthly": MAX_DAYS_MONTHLY}.get(rd.period, MAX_DAYS)
    if (end - start).days + 1 > limit:
        raise ReportError(f"Choose at most {limit} days for this report")
    load_from = start - timedelta(days=1) if rd.period == "day" else start   # day reports compare with the day before
    d = Data(conn, load_from, end, include_sample, data_end(conn, mode))
    d.mode = mode
    body = rd.build(d, {"site": site or None})
    generated_at = datetime.now(IST).strftime("%d %b %Y %H:%M IST")
    scheme = _scheme(d)
    site_name = d.site_names().get(site) if site else None
    period = _fmt_day(start) if start == end else f"{_fmt_day(start)} to {_fmt_day(end)}"
    fw = ([], [], [])
    if rd.category in FRAMEWORK_CATEGORIES:        # the common reporting framework applies to categories 4, 5 and 6
        fw = _framework(d, rd, scheme, site_name, start, end, include_sample, user_name, mode)
        tables = body.get("tables", []) + fw[1]     # it carries its own reliability and approval tables
    else:
        tables = body.get("tables", []) + [_reliability(d, rd, body.get("reliability", [])), _approval(user_name, generated_at)]
    sources = ["WaterGrid 360 telemetry from Mirrant Cloud (IOsense) field devices",
               "Bad readings left out: out of range, spike" + ("" if include_sample else ", sample/demo"),
               *(["Sample (demonstration) readings were allowed for sites without real readings"] if include_sample else []),
               f"Data available up to {_ist(d.data_end)} IST"]
    return {
        **rd.meta(),
        "category_name": next(c[1] for c in CATEGORIES if c[0] == rd.category),
        "title": rd.name + (f": {site_name}" if site_name else ""),
        "scheme": f"{scheme['name']}, {scheme['mandal']}, {scheme['district']}, {scheme['state']}" if scheme else "",
        "period": {"start": start.isoformat(), "end": end.isoformat(), "label": period},
        "site": site, "site_name": site_name,
        "generated_by": user_name, "generated_at": generated_at, "version": REPORT_VERSION,
        "banner": body.get("banner"),
        "sample": d.used_sample, "include_sample": include_sample,
        "kpis": body.get("kpis", []) + fw[0], "chart": body.get("chart"), "tables": tables,
        "notes": body.get("notes", []) + ([f"Not yet recorded: {rd.needs}."] if rd.needs else []) + fw[2] +
                 ["Data status classes: " + "; ".join(f"{k}: {v}" for k, v in STATUS_LEGEND) + "."],
        "sources": sources,
    }


# Categories 12-15 (operations, GIS, AI, finance and governance) live in their own module and register here.
from . import report_library_ext  # noqa: E402,F401
