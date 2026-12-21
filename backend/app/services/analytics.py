"""Operational analytics (ENG-01..04): energy per m³, pumping hours, pump runtime, bulk deliveries, water balance
and reservoir levels, per IST day.

Rules, so every figure can be defended:
- Only real readings: sample values (quality bit 64), out-of-range (1) and spikes (8) are left out.
- A figure is computed only from the meter that measures it; nothing is filled in. When a meter is missing,
  silent or reads zero while the station uses power, the figure is None and `note` says why.
- Each figure carries `method` (how it was derived from Mirrant data) and `coverage` (share of the day the
  readings cover), so a reader can tell a measured number from a partial one.

Mirrant tags come in three shapes, found in the export files:
- hourly report buckets: one value per hour for that hour (STATION_DAILY_KWH, EMn_DAILY_KWH, FMn_TODAY_VOLUME,
  Pn_TODAY_RUN_HOURS at most pump houses). Day total = sum of the hours.
- running counters: a meter total that only grows (Yadiki EM1_TOTAL_KWH). Day total = sum of increases.
- instantaneous rates: m³/h every few seconds (Yadiki FM1_FLOW_RATE). Day total = rate integrated over time.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))
BAD_BITS = 1 | 8 | 64  # out of range, spike, sample
MAX_HOLD = timedelta(minutes=15)  # a rate reading is trusted at most this long when integrating
MIN_COVERAGE = 0.8  # below this a day's kWh/m³ is not reported
COUNTER_MAX_STEP = 1000.0  # kWh between two readings; a bigger jump is a meter reset or glitch, not energy
PUMPING_KWH_PER_HOUR = 5.0  # an hour with more energy than this counts as a pumping hour

Point = tuple[datetime, float]


@dataclass
class DayValue:
    value: float | None
    method: str
    coverage: float
    note: str | None = None

    def as_dict(self) -> dict:
        return {"value": None if self.value is None else round(self.value, 2), "method": self.method,
                "coverage": round(self.coverage, 2), "note": self.note}


@dataclass
class Series:
    tag: str
    points: list[Point] = field(default_factory=list)


# ---------------------------------------------------------------------------------------------------- pure maths

def ist_day(ts: datetime) -> date:
    return ts.astimezone(IST).date()


def hourly_sum(points: list[Point]) -> DayValue:
    """Sum of hourly report buckets for one day."""
    hours = {p[0].astimezone(IST).hour for p in points}
    return DayValue(sum(v for _, v in points), "sum of hourly report values", len(hours) / 24)


def registers(code: str) -> list[str]:
    """The meter registers that record the same quantity as `code`, best first. Mirrant's daily registers restart at
    midnight and lose that hour, and some are dead, so the running register is preferred for hourly amounts."""
    for daily, others in (("_DAILY_KWH", ("_TOTAL_KWH", "_MONTHLY_KWH")), ("_TODAY_RUN_HOURS", ("_RUN_HOURS",)),
                          ("_TODAY_VOLUME", ("_TOTALIZER",))):
        if code.endswith(daily):
            return [code[: -len(daily)] + o for o in others] + [code]
    return [code]


def is_hourly(points: list[Point]) -> bool:
    """Hourly report buckets: every reading is stamped exactly on an IST hour."""
    return bool(points) and all((t := p[0].astimezone(IST)).minute == 0 and t.second == 0 for p in points)


def best_hourly(candidates: list[tuple[str, list[Point]]]) -> tuple[str, list[Point]] | None:
    """The register with the most hours that day; a register that moved beats one that stayed at zero."""
    usable = [(tag, pts) for tag, pts in candidates if pts]
    if not usable:
        return None
    return max(usable, key=lambda c: (sum(v for _, v in c[1]) > 0, len(c[1])))


def counter_increase(points: list[Point], max_step: float = COUNTER_MAX_STEP) -> DayValue:
    """Sum of increases of a running total; resets and implausible jumps are skipped and counted."""
    total, skipped = 0.0, 0
    for (_, a), (_, b) in zip(points, points[1:]):
        d = b - a
        if 0 <= d <= max_step:
            total += d
        elif d != 0:
            skipped += 1
    cov = _span_coverage([p[0] for p in points])
    note = f"{skipped} meter jump(s) or reset(s) ignored" if skipped else None
    return DayValue(total, "increase of the meter total", cov, note)


def integrate_rate(points: list[Point], day: date, hold: timedelta = MAX_HOLD) -> DayValue:
    """Volume from a flow rate in m³/h. Change-only storage keeps a value until the next reading, so each reading
    is held until the next one, but never longer than `hold`: a longer silence is a gap, not steady flow."""
    start = datetime.combine(day, datetime.min.time(), IST)
    end = start + timedelta(days=1)
    vol, covered = 0.0, timedelta()
    for i, (t, v) in enumerate(points):
        nxt = points[i + 1][0] if i + 1 < len(points) else end
        until = min(nxt, t + hold, end)
        if until > t:
            vol += v * (until - t).total_seconds() / 3600
            covered += until - t
    return DayValue(vol, "flow rate integrated over time", covered / (end - start))


def _span_coverage(times: list[datetime]) -> float:
    if len(times) < 2:
        return 0.0
    covered = sum((min(b - a, MAX_HOLD) for a, b in zip(times, times[1:])), timedelta())
    return min(1.0, covered / timedelta(days=1))


def starts_from_hours(hours: list[float]) -> int:
    """Pump starts approximated from hourly run-hour buckets: an hour with running after an hour without."""
    starts, prev = 0, 0.0
    for h in hours:
        if h > 0 and prev <= 0:
            starts += 1
        prev = h
    return starts


def kwh_per_m3(energy: DayValue | None, volume: DayValue | None) -> DayValue:
    method = "energy ÷ volume, same day"
    if energy is None or energy.value is None:
        return DayValue(None, method, 0, "no energy reading")
    if volume is None or volume.value is None:
        return DayValue(None, method, 0, "no flow meter reading")
    cov = min(energy.coverage, volume.coverage)
    if energy.value > 0 and volume.value <= 0:
        return DayValue(None, method, cov, "station used power but the flow meter read zero")
    if volume.value <= 0:
        return DayValue(None, method, cov, "no pumping")
    if energy.value <= 0:
        return DayValue(None, method, cov, "flow meter recorded water but the energy meter did not move")
    if cov < MIN_COVERAGE:
        return DayValue(None, method, cov, f"readings cover only {cov:.0%} of the day")
    return DayValue(energy.value / volume.value, method, cov)


# ---------------------------------------------------------------------------------------------------- database

class AnalyticsRepo:
    def __init__(self, conn):
        self.conn = conn

    def _end(self, mode: str) -> datetime:
        if mode == "export":
            return self.conn.execute("select coalesce(max(ts), now()) ts from wg.tag_latest").fetchone()["ts"]
        return datetime.now(timezone.utc)

    def _series(self, where: str, args: tuple, start: datetime, end: datetime) -> dict[tuple[str, str], list[Point]]:
        rows = self.conn.execute(
            "select s.code site, t.code tag, o.ts, o.value from wg.observation o "
            "join wg.tag t on t.num = o.tag_num join wg.device d on d.id = t.device_id join wg.site s on s.id = d.site_id "
            f"where o.ts >= %s and o.ts < %s and o.quality & %s = 0 and {where} order by o.ts",
            (start, end, BAD_BITS, *args)).fetchall()
        out: dict[tuple[str, str], list[Point]] = defaultdict(list)
        for r in rows:
            out[(r["site"], r["tag"])].append((r["ts"], r["value"]))
        return out

    def operations(self, days: int, mode: str) -> dict:
        end_ts = self._end(mode)
        last_day = ist_day(end_ts) - timedelta(days=1)  # the last complete IST day
        first_day = last_day - timedelta(days=days - 1)
        start = datetime.combine(first_day, datetime.min.time(), IST)
        end = datetime.combine(last_day + timedelta(days=1), datetime.min.time(), IST)
        day_list = [first_day + timedelta(days=i) for i in range(days)]

        sites = self.conn.execute(
            "select s.code, s.name, s.site_type, count(t.*) filter (where t.quantity = 'energy') energy_tags "
            "from wg.site s join wg.device d on d.site_id = s.id join wg.tag t on t.device_id = d.id "
            "group by s.code, s.name, s.site_type order by s.name").fetchall()
        names = {s["code"]: s["name"] for s in sites}
        station_codes = [s["code"] for s in sites if s["energy_tags"] > 0]

        series = self._series(
            "s.code = any(%s) and (t.quantity in ('energy', 'volume', 'flow_rate', 'runtime'))",
            (station_codes,), start, end)
        stations = [self._station(code, names[code], series, day_list) for code in station_codes]

        bulk_series = self._series("t.code = 'DAILY_VOLUME'", (), start, end)
        bulk = self._bulk(bulk_series, names, sites, day_list)
        levels = self._series("t.quantity = 'level'", (), start, end)
        reservoirs = self._reservoirs(levels, names, day_list)

        return {
            "window": {"first_day": first_day.isoformat(), "last_day": last_day.isoformat(), "days": days,
                       "data_end": end_ts.isoformat()},
            "stations": stations,
            "bulk": bulk,
            "balance": self._water_balance(first_day, last_day, end_ts),
            "reservoirs": reservoirs,
            "rules": {"excluded_quality_bits": "out of range, spike, sample", "min_coverage": MIN_COVERAGE,
                      "pumping_hour_kwh": PUMPING_KWH_PER_HOUR},
        }

    # ---- pump stations --------------------------------------------------------------------------------
    def _station(self, code: str, name: str, series: dict, day_list: list[date]) -> dict:
        tags = {tag: pts for (site, tag), pts in series.items() if site == code}
        split = {tag: _split(pts, day_list) for tag, pts in tags.items()}

        def by_day(pts: list[Point]) -> dict[date, list[Point]]:
            return split[next(t for t, p in tags.items() if p is pts)]

        def hourly(tag: str, day: date) -> tuple[str, list[Point]] | None:
            return best_hourly([(r, split[r][day]) for r in registers(tag) if r in buckets])

        buckets = {t for t, pts in tags.items() if is_hourly(pts) and not _is_running_total(pts)}
        # a meter or pump counts when any of its registers has readings
        tags_seen = set(tags) | {t for t in (_daily_name(x) for x in buckets) if t}
        energy_tags = ["STATION_DAILY_KWH"] if "STATION_DAILY_KWH" in tags_seen else \
            sorted(t for t in tags_seen if t.startswith("EM") and t.endswith("_DAILY_KWH"))
        counter_energy = "EM1_TOTAL_KWH" in tags and _is_running_total(tags.get("EM1_TOTAL_KWH", []))
        volume_tags = sorted(t for t in tags_seen if t.startswith("FM") and t.endswith("_TODAY_VOLUME"))
        rate_tags = sorted(t for t in tags if t.startswith("FM") and t.endswith("_FLOW_RATE"))
        pumps = sorted({t.split("_")[0] for t in tags_seen if t.endswith("_TODAY_RUN_HOURS")})

        days = []
        for d in day_list:
            # energy
            if counter_energy:
                energy = counter_increase(by_day(tags["EM1_TOTAL_KWH"])[d])
                energy_src = "EM1_TOTAL_KWH"
            elif used := [x for t in energy_tags if (x := hourly(t, d) or _as_is(t, split, d))]:
                parts = [hourly_sum(pts) for _, pts in used]
                energy = DayValue(sum(p.value for p in parts), parts[0].method, min(p.coverage for p in parts))
                energy_src = " + ".join(t for t, _ in used)
            else:
                energy, energy_src = None, None
            # volume: hourly buckets when they carry flow, otherwise the flow rate
            volume, volume_src = None, None
            used_v = [x for t in volume_tags if (x := hourly(t, d) or _as_is(t, split, d))]
            hours_v = [hourly_sum(pts) for _, pts in used_v]
            if hours_v and sum(b.value for b in hours_v) > 0:
                volume = DayValue(sum(b.value for b in hours_v), hours_v[0].method, min(b.coverage for b in hours_v))
                volume_src = " + ".join(t for t, _ in used_v)
            else:
                rates = [(t, integrate_rate(by_day(tags[t])[d], d)) for t in rate_tags if by_day(tags[t])[d]]
                if rates:
                    volume = DayValue(sum(r.value for _, r in rates), rates[0][1].method,
                                      max(r.coverage for _, r in rates))
                    volume_src = " + ".join(t for t, _ in rates)
                elif hours_v:
                    volume = DayValue(0.0, hours_v[0].method, min(b.coverage for b in hours_v))
                    volume_src = " + ".join(volume_tags)
            # pumping hours from the hourly energy, runtime per pump from run-hour buckets
            pumping = None
            if energy_tags and not counter_energy:
                per_hour = defaultdict(float)
                for t in energy_tags:
                    for ts, v in (hourly(t, d) or _as_is(t, split, d) or (t, []))[1]:
                        per_hour[ts.astimezone(IST).hour] += v
                if per_hour:
                    pumping = sum(1 for v in per_hour.values() if v > PUMPING_KWH_PER_HOUR)
            pump_rows = []
            for p in pumps:
                run = hourly(f"{p}_TODAY_RUN_HOURS", d) or _as_is(f"{p}_TODAY_RUN_HOURS", split, d)
                if run:
                    hrs = [v for _, v in run[1]]
                    pump_rows.append({"pump": p, "hours": round(sum(hrs), 2), "starts": starts_from_hours(hrs)})
            days.append({
                "day": d.isoformat(),
                "energy_kwh": energy.as_dict() if energy else None,
                "volume_m3": volume.as_dict() if volume else None,
                "kwh_per_m3": kwh_per_m3(energy, volume).as_dict(),
                "pumping_hours": pumping,
                "pumps": pump_rows,
            })

        has_real = any(tags.values())
        note = None
        if not has_real or all(d["energy_kwh"] is None for d in days):
            note = "No real energy readings in this window (only sample/demo data); left out of the totals."
            has_real = False
        return {"site_code": code, "site_name": name, "energy_source": _src(counter_energy, energy_tags),
                "volume_source": " + ".join(volume_tags + rate_tags) or None, "pumps": pumps,
                "has_real_data": has_real, "note": note,
                "days": days}

    # ---- bulk meters, balance, reservoirs -------------------------------------------------------------
    def _bulk(self, series: dict, names: dict, sites: list, day_list: list[date]) -> list[dict]:
        types = {s["code"]: s["site_type"] for s in sites}
        out = []
        for (site, _), pts in sorted(series.items()):
            daily = {ist_day(t): v for t, v in pts}
            out.append({"site_code": site, "site_name": names.get(site, site), "site_type": types.get(site),
                        "method": "daily total reported by Mirrant",
                        "days": [{"day": d.isoformat(), "m3": daily.get(d)} for d in day_list]})
        return out

    def _water_balance(self, first: date, last: date, end_ts: datetime) -> dict:
        """Blueprint task 10: the water balance engine, one place for every page, report and AI tool."""
        from .report_library import Data
        from .water_balance import compute
        return compute(Data(self.conn, first, last, False, end_ts))

    def _reservoirs(self, series: dict, names: dict, day_list: list[date]) -> list[dict]:
        out = []
        for (site, _), pts in sorted(series.items()):
            split = _split(pts, day_list)
            rows = []
            for d in day_list:
                vals = [v for _, v in split[d]]
                if not vals:
                    rows.append({"day": d.isoformat(), "min": None, "avg": None, "max": None, "readings": 0})
                    continue
                rows.append({"day": d.isoformat(), "min": round(min(vals), 2), "avg": round(sum(vals) / len(vals), 2),
                             "max": round(max(vals), 2), "readings": len(vals)})
            seen = [r for r in rows if r["readings"]]
            if not seen:
                note = "No real readings in this window"
            elif all(r["max"] - r["min"] < 0.02 for r in seen):
                note = "Level does not move; sensor may be stuck or the tank empty"
            else:
                note = None
            out.append({"site_code": site, "site_name": names.get(site, site), "days": rows, "note": note})
        return out


def _daily_name(code: str) -> str | None:
    """EM1_TOTAL_KWH -> EM1_DAILY_KWH and so on: the name a meter is listed under."""
    for other, daily in (("_TOTAL_KWH", "_DAILY_KWH"), ("_MONTHLY_KWH", "_DAILY_KWH"), ("_TOTALIZER", "_TODAY_VOLUME")):
        if code.endswith(other):
            return code[: -len(other)] + daily
    if code.endswith("_RUN_HOURS") and not code.endswith("_TODAY_RUN_HOURS"):
        return code[: -len("_RUN_HOURS")] + "_TODAY_RUN_HOURS"
    return None


def _as_is(tag: str, split: dict, day: date) -> tuple[str, list[Point]] | None:
    pts = split.get(tag, {}).get(day)
    return (tag, pts) if pts else None


def _split(points: list[Point], day_list: list[date]) -> dict[date, list[Point]]:
    out: dict[date, list[Point]] = {d: [] for d in day_list}
    for t, v in points:
        d = ist_day(t)
        if d in out:
            out[d].append((t, v))
    return out


def _is_running_total(points: list[Point]) -> bool:
    """A meter total: many readings, large values that mostly go up."""
    if len(points) < 10:
        return False
    ups = sum(1 for (_, a), (_, b) in zip(points, points[1:]) if b >= a)
    return points[0][1] > 1000 and ups / (len(points) - 1) > 0.95


def _src(counter: bool, energy_tags: list[str]) -> str | None:
    if counter:
        return "EM1_TOTAL_KWH"
    return " + ".join(energy_tags) or None
