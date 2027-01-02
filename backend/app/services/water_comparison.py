"""Pre/post-monsoon water quality at a source, from sensor readings in the Task 072 windows. Read-only and
indicative: a sensor trend is not a water quality certification."""

from datetime import date, datetime, time, timedelta, timezone

from .agent_tools import QUALITY_PLAUSIBLE
from .ftk import water_quality_results
from .seasonal import BAD_BITS, IST, SeasonalRepo, today

PARAMETERS = {"ph": "pH", "turbidity": "Turbidity", "chlorine": "Residual chlorine"}
MIN_DAYS = 7  # a season needs valid readings on at least this many days
SEASONS = ("pre_monsoon", "post_monsoon")


def season_stats(days: list[dict]) -> dict | None:
    """days: one row per day with mean, low, high. The season average is the mean of the daily means, so a day
    with many changes does not outweigh a quiet one. None when there are too few days."""
    if len(days) < MIN_DAYS:
        return None
    return {"average": round(sum(d["mean"] for d in days) / len(days), 2), "min": round(min(d["low"] for d in days), 2),
            "max": round(max(d["high"] for d in days), 2), "days": len(days)}


def deteriorated(parameter: str, pre: float, post: float, low, high) -> bool:
    """Further outside the configured limit after the monsoon, by a margin that matters: 0.2 pH units, else 20% of
    the upper limit. Residual chlorine is not judged, because untreated source water is not expected to have any."""
    if parameter == "chlorine" or high is None:
        return False

    def outside(v: float) -> float:
        return max(float(low) - v if low is not None else 0, v - float(high), 0)

    margin = 0.2 if parameter == "ph" else 0.2 * float(high)
    return outside(post) - outside(pre) >= margin - 1e-9


def _bounds(start: date, end: date) -> tuple[datetime, datetime]:
    return (datetime.combine(start, time(), IST),
            datetime.combine(min(end, today()) + timedelta(days=1), time(), IST))


class ComparisonRepo(SeasonalRepo):
    def _days(self, tag_num, quantity: str, start: date, end: date) -> list[dict]:
        low, high = QUALITY_PLAUSIBLE[quantity]
        first, last = _bounds(start, end)
        if first >= last:
            return []
        # readings inside a period already reported as out of range, a sudden step or a stuck sensor are dropped
        return self._all(
            "select (o.ts at time zone 'Asia/Kolkata')::date as day, avg(o.value)::float as mean,"
            " min(o.value)::float as low, max(o.value)::float as high from wg.observation o"
            " where o.tag_num = %s and o.ts >= %s and o.ts < %s and o.value is not null and o.quality & %s = 0"
            " and o.value between %s and %s and not exists (select 1 from wg.quality_issue q join wg.tag t on t.id = q.tag_id"
            "   where t.num = o.tag_num and q.rule_code in ('RANGE', 'STEP', 'FLATLINE')"
            "   and o.ts >= q.started_at and o.ts <= coalesce(q.ended_at, now()))"
            " group by 1", (tag_num, first, last, BAD_BITS, low, high))

    def quality(self, source_id: str) -> dict:
        source = self._source(source_id)
        mapped = self.mapping(source_id)
        # the source's own site, and the site of its confirmed level sensor
        sites = self._all(
            "select s.id::text, s.code from wg.site s where s.id = %s::uuid or s.id in (select d.site_id from wg.tag t"
            " join wg.device d on d.id = t.device_id where t.id = %s::uuid)",
            (source["site_id"], mapped and mapped["tag_id"]))
        tags = self._all(
            "select t.num, t.quantity, t.unit, s.name || ' / ' || d.name as sensor from wg.tag t"
            " join wg.device d on d.id = t.device_id join wg.site s on s.id = d.site_id"
            " where t.quantity = any(%s) and s.id::text = any(%s) order by t.quantity, sensor",
            (list(PARAMETERS), [s["id"] for s in sites]))
        limits = {r["parameter"]: r for r in self._all(
            "select parameter, min_value::float as min_value, max_value::float as max_value from wg.lab_limit"
            " where approved_by is not null", ())}
        tests = [r for s in sites for r in water_quality_results(self.conn, s["code"]) if r["water_type"] != "treated"]
        windows: dict = {}
        for r in self._all("select season, year, window_start, window_end from wg.source_seasonal where source_id = %s",
                           (source_id,)):
            windows.setdefault(r["year"], {})[r["season"]] = (r["window_start"], r["window_end"])

        years = []
        for year in sorted(windows, reverse=True)[:3]:
            found = windows[year]
            sensors = []
            for parameter, label in PARAMETERS.items():
                for tag in [t for t in tags if t["quantity"] == parameter] or [None]:
                    stats = {s: season_stats(self._days(tag["num"], parameter, *found[s])) if tag and s in found else None
                             for s in SEASONS}
                    pre, post = stats["pre_monsoon"], stats["post_monsoon"]
                    limit = limits.get(parameter)
                    sensors.append({
                        "parameter": label, "unit": tag["unit"] if tag else None, "sensor": tag["sensor"] if tag else None,
                        "pre": pre, "post": post,
                        "change": round(post["average"] - pre["average"], 2) if pre and post else None,
                        "worse": bool(pre and post and limit and deteriorated(
                            parameter, pre["average"], post["average"], limit["min_value"], limit["max_value"]))})
            manual: dict = {}
            for r in tests:
                for season, (start, end) in found.items():
                    if start <= r["collected_at"].astimezone(IST).date() <= end:
                        key = (r["parameter"], r["unit"], r["source"])
                        manual.setdefault(key, {s: [] for s in SEASONS})[season].append(r["value"])
            years.append({
                "year": year, "windows": {k: [a.isoformat(), b.isoformat()] for k, (a, b) in found.items()},
                "sensors": sensors,
                "tests": [{"parameter": PARAMETERS.get(p, p), "unit": unit, "source": kind} | {
                    s: {"average": round(sum(v) / len(v), 2), "count": len(v)} if v else None for s, v in values.items()}
                    for (p, unit, kind), values in sorted(manual.items())]})
        return {"minimum_days": MIN_DAYS, "years": years}
