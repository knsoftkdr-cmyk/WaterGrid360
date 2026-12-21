"""Read queries for telemetry: latest values and chart series."""

import math
from datetime import datetime, timedelta, timezone

from .analytics import BAD_BITS, IST, registers
from .pump_signals import DEAD_STATUS, apply_pump_signals, signal_code

MAX_RAW_POINTS = 4000
TARGET_BUCKETS = 500
NTU_MAX = 1000.0  # same ceiling as the registry's expected range for TURBIDITY


def clean_ntu_rows(rows: list[dict]) -> tuple[list[dict], int]:
    """Keep valid, unique NTU samples; return them with how many rows were skipped.

    A sample is identified by its timestamp (storage is unique per tag and timestamp). Missing, non-numeric,
    non-finite, negative or impossibly high values are dropped rather than charted.
    """
    seen: set[str] = set()
    out: list[dict] = []
    for r in rows:
        ts, v = r.get("ts"), r.get("value")
        if not isinstance(ts, datetime) or isinstance(v, bool) or not isinstance(v, (int, float)):
            continue
        if not math.isfinite(v) or not 0 <= v <= NTU_MAX:
            continue
        sid = ts.isoformat()
        if sid in seen:
            continue
        seen.add(sid)
        out.append({"id": sid, "t": sid, "v": float(v)})
    return out, len(rows) - len(out)


def hourly_points(rows: list[dict], until: datetime, kind: str) -> list[dict]:
    """One point per IST clock hour. Readings (level, flow, pressure) get the time-weighted average,
    because storage is change-only. Counters and on/off tags get the last value of the hour."""
    use_last = "counter" in kind or "total" in kind or kind in ("state", "digital")
    ist = timezone(timedelta(hours=5, minutes=30))
    buckets: dict = {}
    flags: dict = {}  # quality bits seen in each hour
    for i, row in enumerate(rows):
        t = row["t"].astimezone(ist)
        stop = rows[i + 1]["t"] if i + 1 < len(rows) else until
        while True:
            hour = t.replace(minute=0, second=0, microsecond=0)
            part_end = min(stop, hour + timedelta(hours=1))
            if row["v"] is not None:
                b = buckets.setdefault(hour, [0.0, 0.0, 0.0])  # weighted sum, seconds, last value
                seconds = max(0.0, (part_end - t).total_seconds())
                b[0] += row["v"] * seconds
                b[1] += seconds
                b[2] = row["v"]
                flags[hour] = flags.get(hour, 0) | (row.get("q") or 0)
            if part_end >= stop:
                break
            t = part_end.astimezone(ist)
    return [{"t": hour, "v": last if use_last or not secs else round(total / secs, 2),
             **({"q": flags[hour]} if flags.get(hour) else {})}
            for hour, (total, secs, last) in sorted(buckets.items())]


def daily_points(rows: list[dict], until: datetime, kind: str) -> list[dict]:
    """One point per IST day, built from the hourly points. Readings get the day's average and counters
    the last value. A counter that restarts every day gets the highest value recorded that day."""
    ist = timezone(timedelta(hours=5, minutes=30))
    if kind == "hourly_total":  # amounts per hour: the day is their sum
        sums: dict = {}
        for row in rows:
            if row["v"] is None:
                continue
            day = row["t"].astimezone(ist).replace(hour=0, minute=0, second=0, microsecond=0)
            s = sums.setdefault(day, [0.0, 0])
            s[0] += 0.0 if (row.get("q") or 0) & 8 else row["v"]
            s[1] |= row.get("q") or 0
        return [{"t": day, "v": round(v, 2), **({"q": q} if q else {})} for day, (v, q) in sorted(sums.items())]
    days: dict = {}
    flags: dict = {}
    for p in hourly_points(rows, until, kind):
        if p.get("q"):
            flags[p["t"].replace(hour=0)] = flags.get(p["t"].replace(hour=0), 0) | p["q"]
        days.setdefault(p["t"].replace(hour=0), []).append(p["v"])
    peaks: dict = {}
    if kind == "daily_counter":
        for row in rows:
            t = row["t"].astimezone(ist)
            # before 00:30 the meter may still show yesterday's total
            if row["v"] is not None and (t.hour, t.minute) >= (0, 30):
                day = t.replace(hour=0, minute=0, second=0, microsecond=0)
                peaks[day] = max(row["v"], peaks.get(day, row["v"]))
    use_last = "counter" in kind or "total" in kind or kind in ("state", "digital")
    return [{"t": day, "v": peaks.get(day, v[-1]) if use_last else round(sum(v) / len(v), 2),
             **({"q": flags[day]} if flags.get(day) else {})}
            for day, v in sorted(days.items())]


def with_period_totals(rows: list[dict], sums: dict[int, dict]) -> list[dict]:
    """Dashboard values for tags that store amounts per hour (kind hourly_total).
    'Today' registers show the total of the day so far and monthly registers the total of the month so far, from the
    register of that meter with the most hours. Lifetime registers show nothing: Mirrant's export has no meter reading.
    """
    by_code = {(r["device_code"], r["tag_code"]): r for r in rows}
    for r in rows:
        code = r["tag_code"]
        dead = r["value"] is None  # a register without readings can still be covered by another one of the same meter
        if (r["kind"] != "hourly_total" and not dead) or code == "HOURLY_VOLUME":
            continue
        day = code.endswith(("_DAILY_KWH", "_TODAY_RUN_HOURS", "_TODAY_VOLUME"))
        month = code.endswith("_MONTHLY_KWH")
        r["value"], r["period"] = None, "day" if day else "month" if month else None
        if not (day or month):
            continue
        family = registers(code if day else code.replace("_MONTHLY_KWH", "_DAILY_KWH"))
        found = [s for f in family if (x := by_code.get((r["device_code"], f))) and x["kind"] == "hourly_total"
                 and (s := sums.get(x["num"])) and s["n_day" if day else "n_month"]]
        if found:
            v, n = ("v_day", "n_day") if day else ("v_month", "n_month")
            best = max(found, key=lambda s: (s[v] > 0, s[n]))
            r["value"], r["quality"] = round(best[v], 2), 0
            r["ts"] = r.get("ts") or best.get("last")
    return rows


class TelemetryRepo:
    def __init__(self, conn):
        self.conn = conn

    def at(self, when) -> list[dict]:
        """Value of every tag as it stood at a past moment (the last reading at or before it, within 2 days)."""
        return self._totals(when, self.conn.execute(
            """
            select s.code as site_code, s.site_type, d.code as device_code, d.vendor_device_id,
                   t.num, t.code as tag_code, t.name, t.quantity, t.unit, t.kind, t.range_min, t.range_max,
                   o.ts, o.value, o.quality
            from wg.tag t
            join wg.device d on d.id = t.device_id
            join wg.site s on s.id = d.site_id
            left join lateral (select ts, value, quality from wg.observation
                               where tag_num = t.num and ts <= %s and ts > %s - interval '2 days'
                               order by ts desc limit 1) o on true
            order by s.code, d.code, t.code
            """, (when, when)).fetchall())

    def latest(self) -> list[dict]:
        """Latest value of every tag, with its site and device, for dashboards."""
        return self._totals(None, self.conn.execute(
            """
            select s.code as site_code, s.site_type, d.code as device_code, d.vendor_device_id,
                   t.num, t.code as tag_code, t.name, t.quantity, t.unit, t.kind, t.range_min, t.range_max,
                   tl.ts, tl.value, tl.quality
            from wg.tag t
            join wg.device d on d.id = t.device_id
            join wg.site s on s.id = d.site_id
            left join wg.tag_latest tl on tl.tag_id = t.id
            order by s.code, d.code, t.code
            """
        ).fetchall())

    def _totals(self, when, rows: list[dict]) -> list[dict]:
        nums = [r["num"] for r in rows if r["kind"] == "hourly_total" and r["tag_code"] != "HOURLY_VOLUME"]
        if nums:
            end = when or self.data_end("export")
            day = end.astimezone(IST).replace(hour=0, minute=0, second=0, microsecond=0)
            sums = {s["tag_num"]: s for s in self.conn.execute(
                """select tag_num, sum(value) v_month, count(*) n_month, coalesce(sum(value) filter (where ts >= %s), 0) v_day,
                          count(*) filter (where ts >= %s) n_day, max(ts) last
                   from wg.observation where tag_num = any(%s) and ts >= %s and ts <= %s and quality & %s = 0
                   group by tag_num""", (day, day, nums, day.replace(day=1), end, BAD_BITS)).fetchall()}
            with_period_totals(rows, sums)
        apply_pump_signals(rows)
        for r in rows:
            r.pop("num", None)
        return rows

    def data_end(self, mode: str) -> datetime:
        """End of the data window: the last stored reading in export mode, the wall clock in live mode."""
        now = datetime.now(timezone.utc)
        if mode != "export":
            return now
        row = self.conn.execute("select max(ts) as ts from wg.tag_latest").fetchone()
        return min(row["ts"], now) if row and row["ts"] else now

    def series(self, device_code: str, tag_code: str, hours: float, end: datetime | None = None,
               hourly: bool = False, daily: bool = False) -> dict | None:
        tag = self.conn.execute(
            "select t.num, t.code, t.name, t.unit, t.kind, t.quantity, t.range_min, t.range_max, tl.ts as last_ts "
            "from wg.tag t join wg.device d on d.id = t.device_id "
            "left join wg.tag_latest tl on tl.tag_id = t.id "
            "where d.code = %s and t.code = %s",
            (device_code, tag_code),
        ).fetchone()
        if tag is None:
            return None
        num = tag.pop("num")
        if want := signal_code(tag_code):
            digital = self.conn.execute(
                "select t.num, tl.ts as last_ts from wg.tag t join wg.device d on d.id = t.device_id "
                "left join wg.tag_latest tl on tl.tag_id = t.id where d.code = %s and t.code = %s", (device_code, want)).fetchone()
            if digital:
                num, tag["last_ts"] = digital["num"], digital["last_ts"]
            elif device_code in DEAD_STATUS:
                num, tag["last_ts"] = -1, None  # no signal: an empty chart, not a flat "stopped"
        end = end or datetime.now(timezone.utc)
        start = end - timedelta(hours=hours)

        # Value holding at the window start (storage is change-only).
        before = self.conn.execute(
            "select value, quality from wg.observation where tag_num = %s and ts < %s order by ts desc limit 1",
            (num, start),
        ).fetchone()
        count = self.conn.execute(
            "select count(*) as n from wg.observation where tag_num = %s and ts >= %s and ts <= %s",
            (num, start, end),
        ).fetchone()["n"]

        if hourly or daily or count <= MAX_RAW_POINTS:
            rows = self.conn.execute(
                "select ts as t, value as v, quality as q from wg.observation "
                "where tag_num = %s and ts >= %s and ts <= %s order by ts",
                (num, start, end),
            ).fetchall()
            bucket = None
        else:
            bucket = timedelta(seconds=max(60, int((end - start).total_seconds() / TARGET_BUCKETS)))
            rows = self.conn.execute(
                """
                select date_bin(%s, ts, %s) as t,
                       (array_agg(value order by ts desc))[1] as v,
                       min(value) as min, max(value) as max, bit_or(quality) as q
                from wg.observation
                where tag_num = %s and ts >= %s and ts <= %s
                group by 1 order by 1
                """,
                (bucket, start, num, start, end),
            ).fetchall()

        if before and before["value"] is not None and (not rows or rows[0]["t"] > start):
            rows.insert(0, {"t": start, "v": before["value"], "q": before["quality"]})
        if hourly or daily:
            until = min(end, tag["last_ts"]) if tag["last_ts"] else end
            rows = (daily_points if daily else hourly_points)(rows, until, tag["kind"])
            bucket = timedelta(days=1 if daily else 0, hours=0 if daily else 1)
        return {
            "tag": tag,
            "start": start,
            "end": end,
            "bucket_seconds": int(bucket.total_seconds()) if bucket else None,
            "points": rows,
        }

    def ntu_samples(self, device_code: str, tag_code: str, after: datetime | None, limit: int) -> dict | None:
        """New readings of one tag after `after` (exclusive). Without `after`, the latest `limit` readings."""
        tag = self.conn.execute(
            "select t.num, t.code, t.name, t.unit, t.quantity from wg.tag t join wg.device d on d.id = t.device_id "
            "where d.code = %s and t.code = %s", (device_code, tag_code)).fetchone()
        if tag is None:
            return None
        num = tag.pop("num")
        if after is None:
            rows = self.conn.execute(
                "select ts, value from wg.observation where tag_num = %s order by ts desc limit %s", (num, limit)).fetchall()
            rows.reverse()
        else:
            rows = self.conn.execute(
                "select ts, value from wg.observation where tag_num = %s and ts > %s order by ts limit %s",
                (num, after, limit)).fetchall()
        samples, skipped = clean_ntu_rows(rows) if tag["quantity"] == "turbidity" else ([], 0)
        # the cursor moves past every row read, valid or not, so a bad row is not fetched again
        return {"tag": tag, "samples": samples, "skipped": skipped, "cursor": rows[-1]["ts"].isoformat() if rows else None}
