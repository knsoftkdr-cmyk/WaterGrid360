"""Master Reports Module: one reporting engine for the predefined report catalogue.

Source: "WaterGrid 360 Master Reports Module" (120 reports in 15 categories, 17 Dec 2026). The document asks for one
unified engine rather than 120 modules, so every report here is a small builder that turns shared data helpers
into the same result shape:

    {title, period, kpis[], chart, tables[], notes[], sources[], status, sample}

The same result is shown on screen, and written to PDF, Excel and CSV by `report_writers`.

Implemented now: categories 1-3 (Executive & Government MIS, Village Water Supply, Raw Water Intake), 24 reports.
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

import statistics
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, timezone
from typing import Callable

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
    build: Callable | None = field(default=None, repr=False)

    def meta(self) -> dict:
        return {"id": self.id, "no": self.no, "category": self.category, "name": self.name, "purpose": self.purpose,
                "period": self.period, "site_filter": self.site_filter, "status": self.status, "needs": self.needs}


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
        return next((t for t in self.tags() if t["site"] == site and t["code"] == code), None)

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
    """Daily counters that restart at midnight (TODAY_VOLUME, TODAY_RUN_HOURS, DAILY_KWH): the day's value is the
    highest reading of that IST day."""
    tags = {c: d.tag(site, c) for c in codes}
    nums = {c: t["num"] for c, t in tags.items() if t}
    got = d.daily(list(nums.values()), "max")
    return {c: {day: r["v"] for day, r in got.get(n, {}).items()} for c, n in nums.items()}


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
    return {
        "points": pts, "supply": sup, "delivered": delivered, "produced": prod,
        "devices": sum(r["devices"] for r in dev.values()), "reporting": sum(r["reporting"] for r in dev.values()),
        "critical": sum(v["critical"] for v in issues.values()),
        "alerts": sum(v["alerts"] for v in issues.values()),
        "incidents": sum(v["incidents"] for v in issues.values()),
        "chlorine": quality_daily(d, "DEV-MA262FM_D1", "CHLORINE"),
    }


def _chlorine_compliance(cl: dict[date, dict]) -> tuple[float | None, int]:
    good = sum((r["n"] - (r.get("implausible") or 0) - (r.get("outside") or 0)) for r in cl.values())
    plausible = sum(r["n"] - (r.get("implausible") or 0) for r in cl.values())
    implausible = sum(r.get("implausible") or 0 for r in cl.values())
    return (pct(good, plausible), implausible)


def _performance_row(d: Data, h: dict, label: str) -> dict:
    days_with = [v for v in h["delivered"].values() if v is not None]
    comp, _ = _chlorine_compliance(h["chlorine"])
    return {"area": label, "schemes": 1, "points": len(h["points"]),
            "produced": total(h["produced"].values()), "delivered": total(days_with),
            "avg": _r(sum(days_with) / len(days_with)) if days_with else None,
            "reporting": f"{h['reporting']} / {h['devices']}", "critical": h["critical"],
            "incidents": h["incidents"], "chlorine": comp}


PERF_COLS = [col("area", "Area"), col("schemes", "Schemes", num=True), col("points", "Metered supply points", num=True),
             col("produced", "Treated water produced", "m³", True), col("delivered", "Water delivered", "m³", True),
             col("avg", "Avg delivered / day", "m³", True), col("reporting", "Devices reporting (24 h)"),
             col("critical", "Open critical alerts", num=True), col("incidents", "Open incidents", num=True),
             col("chlorine", "Chlorine compliance", "%", True)]


def _delivered_chart(d: Data, h: dict) -> dict:
    return chart("bar", "day", [("delivered", "Delivered (m³)"), ("produced", "WTP production (m³)")],
                 [{"day": _fmt_day(day), "delivered": h["delivered"][day], "produced": _r(h["produced"].get(day))}
                  for day in d.days], "m³", "Daily water delivered vs produced")


def _perf_kpis(h: dict) -> list[dict]:
    days_with = [v for v in h["delivered"].values() if v is not None]
    comp, implausible = _chlorine_compliance(h["chlorine"])
    return [kpi("Water delivered", total(days_with), "m³", f"{len(days_with)} day(s) with meter data"),
            kpi("Treated water produced", total(h["produced"].values()), "m³",
                None if h["produced"] else "No real WTP outlet readings", "neutral" if h["produced"] else "warn"),
            kpi("Devices reporting", f"{h['reporting']} / {h['devices']}", None, "reading in the last 24 h of data",
                "good" if h["reporting"] == h["devices"] else "warn"),
            kpi("Open critical alerts", h["critical"], None, None, "bad" if h["critical"] else "good"),
            kpi("Chlorine compliance", comp, "%", f"{implausible} implausible reading(s) excluded" if implausible else
                "readings ≥ 0.2 mg/L", "good" if comp and comp >= 95 else "warn")]


@report(1, 1, "State Water Supply Performance Report", "Overall water supply performance across districts")
def r_state(d: Data, p: dict) -> dict:
    s, h = _scheme(d), _headline(d)
    return {"kpis": _perf_kpis(h), "chart": _delivered_chart(d, h),
            "tables": [table(f"{s['state']}: performance by district", PERF_COLS, [_performance_row(d, h, s["district"])])],
            "notes": ["One district and one scheme are connected so far; other districts appear here as they are onboarded."]}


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
    return {"kpis": _perf_kpis(h),
            "chart": chart("pie", "class", [("m3", "Delivered (m³)")],
                           [{"class": k, "m3": round(v, 1)} for k, v in by_class.items() if v], "m³",
                           "Water delivered by consumer type"),
            "tables": [table(f"{s['district']} district: schemes", PERF_COLS, [_performance_row(d, h, s["name"])]),
                       table("Villages and supply points in the district",
                             [col("point", "Supply point"), col("class", "Type"), col("m3", "Delivered", "m³", True),
                              col("days", "Days with data", num=True)], rows)],
            "notes": ["Village boundaries are not yet mapped; supply points are listed by the metered location name."]}


@report(3, 1, "Scheme Functionality Status Report", "Identify functional, partially functional and non-functional schemes")
def r_functionality(d: Data, p: dict) -> dict:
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
                reasons.append("no water delivered in the period")
            if age_h > 2:
                reasons.append(f"last reading {age_h:.0f} h before data end")
            status = "Partially functional" if reasons else "Functional"
        counts[status] += 1
        rows.append({"site": s["name"], "type": s["site_type"].replace("_", " ").title(),
                     "devices": f"{dev[s['code']]['reporting']} / {dev[s['code']]['devices']}",
                     "last": _ist(ts) or "Never", "delivered": delivered, "status": status,
                     "reason": "; ".join(reasons) or "reporting normally"})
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
            note = f"{r['implausible']} implausible reading(s) above 5 mg/L" if r["implausible"] else ""
        else:
            lo, hi, mean, note = (r["lo"], r["hi"], r["mean"], "") if r else (None, None, None, "")
        out = (r.get("outside") or 0) if r else 0
        q_rows.append({"param": name, "min": _r(lo, 2), "avg": _r(mean, 2), "max": _r(hi, 2), "unit": unit,
                       "limit": rule, "outside": out if r else None,
                       "status": "No readings" if not r else ("Check" if out or note else "Within limit"),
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
    return {"kpis": [kpi("Water delivered", delivered, "m³", "metered supply points"),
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

    def row(kpi_name, actual, unit, target, basis, higher=True):
        if actual is None:
            status = "No data"
        elif target is None:
            status = "Target not set"
        else:
            status = "Met" if (actual >= target if higher else actual <= target) else "Not met"
        return {"kpi": kpi_name, "actual": actual, "unit": unit, "target": target if target is not None else NOT_RECORDED,
                "status": status, "basis": basis}

    avg_prod = sum(prod_days) / len(prod_days) if prod_days else None
    rows = [
        row("WTP capacity utilisation", pct(avg_prod, WTP_DESIGN_M3_PER_DAY), "%", None,
            f"avg daily production ÷ design 37 MLD ({len(prod_days)} day(s))"),
        row("Treated water pH within 6.5-8.5", share_ok(ph), "% readings", 100, "IS 10500:2012"),
        row("Treated water turbidity ≤ 1 NTU", share_ok(tu), "% readings", 100, "IS 10500:2012 acceptable limit"),
        row("Residual chlorine ≥ 0.2 mg/L", comp, "% readings", 100,
            f"IS 10500:2012; {implausible} implausible reading(s) above 5 mg/L excluded"),
        row("Devices reporting", pct(reporting, devices), "%", None, "reading in the last 24 h of data"),
        row("Incidents closed on time", pct(inc["ok"], inc["n"]), "%", None, f"{inc['n']} incident(s) raised in period"),
        row("Service level (LPCD)", None, "LPCD", JJM_LPCD, "JJM norm 55 LPCD; needs served population"),
    ]
    chart_rows = [{"kpi": r["kpi"], "actual": r["actual"], "target": r["target"] if isinstance(r["target"], (int, float)) else None}
                  for r in rows if r["unit"].startswith("%")]
    met = sum(1 for r in rows if r["status"] == "Met")
    return {"kpis": [kpi("KPIs met", met, f"of {len(rows)}", None, "good" if met == len(rows) else "warn"),
                     kpi("KPIs without a target", sum(1 for r in rows if r["status"] == "Target not set"), None,
                         "approve targets to assess these", "warn"),
                     kpi("Chlorine compliance", comp, "%"), kpi("Devices reporting", pct(reporting, devices), "%")],
            "chart": chart("bar", "kpi", [("actual", "Actual (%)"), ("target", "Target (%)")], chart_rows, "%",
                           "Actual vs target"),
            "tables": [table("Government KPIs", [col("kpi", "KPI"), col("actual", "Actual", num=True), col("unit", "Unit"),
                                                 col("target", "Target"), col("status", "Status"), col("basis", "Basis")],
                             rows)],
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


@report(7, 2, "Village-wise Daily Water Supply Report", "Water quantity received by each village", site_filter=True)
def r_village_daily(d: Data, p: dict) -> dict:
    pts, sup = _points_matrix(d, p)
    cols = [col("point", "Village / supply point"), col("class", "Type")] + \
           [col(day_key(day), day.strftime("%d %b"), "m³", True) for day in d.days] + \
           [col("total", "Total", "m³", True), col("avg", "Avg / day", "m³", True), col("method", "Method")]
    rows = []
    for pt in pts:
        s = sup[pt["code"]]
        r = {"point": pt["name"], "class": SUPPLY_CLASS.get(pt["site_type"], "Other"), "method": _method(s)}
        for day in d.days:
            r[day_key(day)] = _r(s[day]["m3"]) if day in s else None
        vals = [v["m3"] for v in s.values()]
        r["total"], r["avg"] = total(vals), _r(sum(vals) / len(vals)) if vals else None
        rows.append(r)
    day_tot = {day: total(sup[pt["code"]][day]["m3"] for pt in pts if day in sup[pt["code"]]) for day in d.days}
    rows.append({"point": "Total", "class": "", "method": "", **{day_key(k): v for k, v in day_tot.items()},
                 "total": total(day_tot.values()), "avg": None})
    top = sorted(rows[:-1], key=lambda r: -(r["total"] or 0))[:8]
    return {"kpis": [kpi("Total delivered", total(day_tot.values()), "m³"),
                     kpi("Supply points", len(pts)),
                     kpi("Days with data", sum(1 for v in day_tot.values() if v is not None), f"of {len(d.days)}"),
                     kpi("Highest day", max((v for v in day_tot.values() if v is not None), default=None), "m³")],
            "chart": chart("stacked", "day", [(r["point"], r["point"]) for r in top],
                           [{"day": day.strftime("%d %b"), **{r["point"]: r[day_key(day)] for r in top}} for day in d.days],
                           "m³", "Daily water delivered (largest supply points)"),
            "tables": [table("Daily water supply", cols, rows)],
            "notes": ["Mirrant daily totals are dated as Mirrant stamps them (midnight IST)."]}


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
        status = ("Instrument fault: field test needed" if plausible == 0 else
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


@report(19, 3, "Raw Water Intake Quantity Report", "Quantity of water drawn at the intake")
def r_intake_qty(d: Data, p: dict) -> dict:
    iv = intake_volume(d)
    rec = wtp_receipt(d)
    rows = [{"day": _fmt_day(day), "fm1": _r(iv[day]["fm1"]) if day in iv else None,
             "fm2": _r(iv[day]["fm2"]) if day in iv else None, "total": _r(iv[day]["total"]) if day in iv else None,
             "mld": _r(iv[day]["total"] / 1000, 2) if day in iv else None,
             "receipt": _r(rec[day]["m3"]) if day in rec else None} for day in d.days]
    vals = [r["total"] for r in rows if r["total"] is not None]
    return {"kpis": [kpi("Raw water drawn", total(vals), "m³", f"{len(vals)} day(s) with intake readings",
                         "neutral" if vals else "warn"),
                     kpi("Average per day", _r(sum(vals) / len(vals)) if vals else None, "m³"),
                     kpi("Peak day", max(vals, default=None), "m³"),
                     kpi("Design capacity", WTP_DESIGN_M3_PER_DAY, "m³/day", "37 MLD WTP")],
            "chart": chart("stacked", "day", [("fm1", "Intake flow meter 1"), ("fm2", "Intake flow meter 2")], rows, "m³",
                           "Raw water drawn per day"),
            "tables": [table("Raw water drawn at the intake", [col("day", "Day"), col("fm1", "Flow meter 1", "m³", True),
                                                               col("fm2", "Flow meter 2", "m³", True),
                                                               col("total", "Total", "m³", True), col("mld", "Total", "MLD", True),
                                                               col("receipt", "Received at WTP inlet", "m³", True)], rows,
                             None if vals else "No real intake flow readings in this period.")],
            "notes": ["Intake volume per day is the highest reading of the intake meters' 'today volume' counters, which "
                      "restart at midnight.",
                      "WTP inlet receipt uses the Raw Water Inlet Flowmeters 1 and 2."]}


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
            verdict, diff = "WTP inlet meter reads zero: meter fault", None
        else:
            diff = a - b
            verdict = "Within 5 %" if a and abs(diff) <= 0.05 * a else ("Loss" if diff > 0 else "Gain (meter mismatch)")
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
            "notes": ["Difference = intake discharge − WTP receipt. Within 5 % is treated as meter tolerance.",
                      "A WTP inlet meter that reads zero while the intake pumps water is reported as a meter fault, not "
                      "as a loss."]}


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
                     kpi("Design demand", WTP_DESIGN_M3_PER_DAY, "m³/day", "37 MLD")],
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
                      "(backwash, sludge) are not metered yet. Design demand is the 37 MLD plant capacity."]}


# ================================================================================================ run

def default_period(conn, mode: str, kind: str) -> tuple[date, date]:
    end = data_end(conn, mode).astimezone(IST).date()
    span = {"day": 0, "hourly": 0, "monthly": 59}.get(kind, 6)
    return end - timedelta(days=span), end


def data_end(conn, mode: str) -> datetime:
    if mode == "export":
        r = conn.execute("select max(last_ts) t from wg.import_batch where status = 'done'").fetchone()
        if r and r["t"]:
            return r["t"]
        return conn.execute("select coalesce(max(ts), now()) t from wg.tag_latest").fetchone()["t"]
    return datetime.now(timezone.utc)


def run(conn, report_id: str, start: date | None, end: date | None, site: str | None, include_sample: bool,
        user_name: str, mode: str = "export") -> dict:
    rd = REPORTS.get(report_id)
    if rd is None:
        raise ReportError("Unknown report")
    if start is None or end is None:
        start, end = default_period(conn, mode, rd.period)
    if rd.period == "day":
        start = end
    if end < start:
        raise ReportError("The end date is before the start date")
    limit = {"hourly": MAX_DAYS_HOURLY, "monthly": MAX_DAYS_MONTHLY}.get(rd.period, MAX_DAYS)
    if (end - start).days + 1 > limit:
        raise ReportError(f"Choose at most {limit} days for this report")
    load_from = start - timedelta(days=1) if rd.period == "day" else start   # day reports compare with the day before
    d = Data(conn, load_from, end, include_sample, data_end(conn, mode))
    body = rd.build(d, {"site": site or None})
    scheme = _scheme(d)
    site_name = d.site_names().get(site) if site else None
    period = _fmt_day(start) if start == end else f"{_fmt_day(start)} to {_fmt_day(end)}"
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
        "generated_by": user_name, "generated_at": datetime.now(IST).strftime("%d %b %Y %H:%M IST"),
        "sample": d.used_sample, "include_sample": include_sample,
        "kpis": body.get("kpis", []), "chart": body.get("chart"), "tables": body.get("tables", []),
        "notes": body.get("notes", []) + ([f"Not yet recorded: {rd.needs}."] if rd.needs else []),
        "sources": sources,
    }
