"""Prototype sample data for tags that have no readings in the Mirrant exports.

Every sample observation carries quality bit SAMPLE (64), so it is never mistaken for a
measurement and can be removed with `python -m app.cli sample --clear` once real data arrives.
Values follow plausible operating patterns (pump shifts, flow from running pumps, counters
that integrate flow and power, tank levels with a daily cycle) and are reproducible (seeded).
"""

from __future__ import annotations

import io
import math
import random
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

QUALITY_SAMPLE = 64
IST = timedelta(hours=5, minutes=30)
STEP = timedelta(minutes=15)


@dataclass
class SampleTag:
    id: str
    num: int
    code: str
    quantity: str
    kind: str
    range_max: float | None


def _ist(ts: datetime) -> datetime:
    return ts + IST


def _running(n: int, ts: datetime, rnd: random.Random) -> bool:
    """Pump n runs a daily shift; pumps 3+ are standby and run on alternate days."""
    t = _ist(ts)
    h = t.hour + t.minute / 60
    start = (5 + 4 * (n - 1)) % 24
    length = 10 if n <= 2 else 6
    on = (h - start) % 24 < length
    if n >= 3 and t.toordinal() % 2:
        on = False
    return on


def generate(device_name: str, tags: list[SampleTag], start: datetime, end: datetime, seed: str) -> dict[str, list[tuple[datetime, float]]]:
    """Sample series for one device's tags on a 15-minute grid from start to end."""
    rnd = random.Random(seed)
    codes = {t.code for t in tags}
    big = bool(re.search(r"intake|wtp", device_name, re.I))
    per_pump_flow = 700.0 if big else 140.0
    per_pump_kw = 160.0 if big else 75.0
    pumps = sorted({int(m.group(1)) for c in codes for m in [re.match(r"P(\d)_", c)] if m}) or []

    steps: list[datetime] = []
    t = start
    while t <= end:
        steps.append(t)
        t += STEP

    out: dict[str, list[tuple[datetime, float]]] = {t.code: [] for t in tags}
    acc: dict[str, float] = {}        # running counters
    day_acc: dict[str, float] = {}    # reset at IST midnight
    month_acc: dict[str, float] = {}  # reset on the 1st (IST)
    hour_vol = 0.0
    day_vol = 0.0
    dt_h = STEP.total_seconds() / 3600

    for i, ts in enumerate(steps):
        ist = _ist(ts)
        new_day = i > 0 and _ist(steps[i - 1]).date() != ist.date()
        new_month = i > 0 and _ist(steps[i - 1]).month != ist.month
        new_hour = i > 0 and _ist(steps[i - 1]).hour != ist.hour
        h = ist.hour + ist.minute / 60

        running = {n: _running(n, ts, rnd) for n in pumps}
        n_on = sum(running.values())
        if pumps:
            flow = n_on * per_pump_flow * (1 + rnd.gauss(0, 0.03))
        else:
            flow = (80.0 if 6 <= h < 22 else 0.0) * (1 + rnd.gauss(0, 0.04))
        flow = max(flow, 0.0)
        step_vol = flow * dt_h

        if new_hour:
            if "HOURLY_VOLUME" in codes:
                hour_start = ts - timedelta(hours=1)
                out["HOURLY_VOLUME"].append((hour_start.replace(minute=ts.minute), round(hour_vol, 2)))
            hour_vol = 0.0
        if new_day:
            if "DAILY_VOLUME" in codes:
                out["DAILY_VOLUME"].append((ts - timedelta(days=1), round(day_vol, 1)))
            day_vol = 0.0
            day_acc = {k: 0.0 for k in day_acc}
        if new_month:
            month_acc = {k: 0.0 for k in month_acc}
        hour_vol += step_vol
        day_vol += step_vol

        for tag in tags:
            c, v = tag.code, None
            m = re.match(r"P(\d)_(STATUS|TRIP|RUN_HOURS|TODAY_RUN_HOURS|PRESSURE)$", c)
            if m:
                n, what = int(m.group(1)), m.group(2)
                on = running.get(n, False)
                if what == "STATUS":
                    v = 1.0 if on else 0.0
                elif what == "TRIP":
                    v = 0.0
                elif what == "RUN_HOURS":
                    acc[c] = acc.get(c, 3000.0 + 450 * n) + (dt_h if on else 0)
                    v = round(acc[c], 2)
                elif what == "TODAY_RUN_HOURS":
                    day_acc[c] = day_acc.get(c, 0.0) + (dt_h if on else 0)
                    v = round(day_acc[c], 2)
                else:
                    v = round(3.4 + rnd.gauss(0, 0.08), 2) if on else 0.0
            elif c in ("FLOW_RATE", "FM1_FLOW_RATE", "FM2_FLOW_RATE"):
                share = 1.0 if c == "FLOW_RATE" or "FM2_FLOW_RATE" not in codes else (0.55 if c.startswith("FM1") else 0.45)
                v = round(flow * share, 2)
            elif c in ("TOTALIZER", "FM1_TOTALIZER", "FM2_TOTALIZER"):
                share = 1.0 if c == "TOTALIZER" or "FM2_TOTALIZER" not in codes else (0.55 if c.startswith("FM1") else 0.45)
                acc[c] = acc.get(c, 250_000.0 + rnd.random() * 50_000) + step_vol * share
                v = round(acc[c], 1)
            elif c in ("FM1_TODAY_VOLUME", "FM2_TODAY_VOLUME"):
                share = 0.55 if c.startswith("FM1") else 0.45
                day_acc[c] = day_acc.get(c, 0.0) + step_vol * share
                v = round(day_acc[c], 1)
            elif (m := re.match(r"EM(\d)_(TOTAL|DAILY|MONTHLY)_KWH$", c)):
                n, what = int(m.group(1)), m.group(2)
                kw = (per_pump_kw if running.get(n) else 0.0) if n in running else n_on * per_pump_kw
                kwh = kw * (1 + rnd.gauss(0, 0.02)) * dt_h
                if what == "TOTAL":
                    acc[c] = acc.get(c, 120_000.0 + 15_000 * n) + kwh
                    v = round(acc[c], 1)
                elif what == "DAILY":
                    day_acc[c] = day_acc.get(c, 0.0) + kwh
                    v = round(day_acc[c], 1)
                else:
                    month_acc[c] = month_acc.get(c, 0.0) + kwh
                    v = round(month_acc[c], 1)
            elif tag.quantity == "level":
                top = tag.range_max or 5.0
                v = round(top * (0.45 + 0.2 * math.sin(2 * math.pi * (h - 8) / 24)) + rnd.gauss(0, 0.01 * top), 2)
                v = min(max(v, 0.05), top)
            elif tag.quantity == "pressure":
                v = round(3.2 + rnd.gauss(0, 0.1), 2) if (n_on or not pumps) else round(0.3 + rnd.gauss(0, 0.03), 2)
            elif tag.quantity == "turbidity":
                v = round(max(0.5, 4.0 + 1.5 * math.sin(2 * math.pi * h / 24) + rnd.gauss(0, 0.3)), 2)
            elif tag.quantity == "ph":
                v = round(7.5 + 0.12 * math.sin(2 * math.pi * h / 24) + rnd.gauss(0, 0.03), 2)
            elif tag.quantity == "chlorine":
                v = round(max(0.2, 1.0 + rnd.gauss(0, 0.1)), 2)
            elif tag.kind == "digital":
                v = 1.0
            if v is not None and c not in ("HOURLY_VOLUME", "DAILY_VOLUME"):
                out[c].append((ts, v))
    return out


def _tags_without_data(conn) -> dict[tuple[str, str], list[SampleTag]]:
    rows = conn.execute(
        """
        select d.code as device_code, d.name as device_name, t.id::text as id, t.num, t.code, t.quantity, t.kind, t.range_max
        from wg.tag t join wg.device d on d.id = t.device_id
        left join wg.tag_latest tl on tl.tag_id = t.id
        where tl.tag_id is null
        order by d.code, t.code
        """
    ).fetchall()
    by_dev: dict[tuple[str, str], list[SampleTag]] = {}
    for r in rows:
        by_dev.setdefault((r["device_code"], r["device_name"]), []).append(
            SampleTag(r["id"], r["num"], r["code"], r["quantity"], r["kind"], r["range_max"])
        )
    return by_dev


def load_sample(conn, days: int = 30) -> dict:
    """Generate and store sample data for every tag that has no readings yet."""
    end_row = conn.execute("select max(ts) as ts from wg.tag_latest").fetchone()
    end = (end_row["ts"] if end_row and end_row["ts"] else datetime.now(timezone.utc)).replace(second=0, microsecond=0)
    end = end - timedelta(minutes=end.minute % 15)
    start = end - timedelta(days=days)
    by_dev = _tags_without_data(conn)
    total = 0
    tag_count = 0
    for (dev_code, dev_name), tags in by_dev.items():
        series = generate(dev_name, tags, start, end, seed=dev_code)
        buf = io.StringIO()
        num_of = {t.code: t.num for t in tags}
        for code, pts in series.items():
            for ts, v in pts:
                buf.write(f"{num_of[code]}\t{ts.isoformat()}\t{v}\t{QUALITY_SAMPLE}\n")
                total += 1
        with conn.transaction():
            conn.execute("create temp table if not exists sample_load (tag_num int, ts timestamptz, value float8, quality smallint) on commit drop")
            with conn.cursor().copy("copy sample_load from stdin") as cp:
                cp.write(buf.getvalue())
            conn.execute("insert into wg.observation(tag_num, ts, value, quality) select * from sample_load on conflict do nothing")
            for t in tags:
                if series.get(t.code):
                    tag_count += 1
                    conn.execute(
                        "insert into wg.tag_latest(tag_id, ts, value, quality) "
                        "select %s, ts, value, quality from wg.observation where tag_num = %s order by ts desc limit 1 "
                        "on conflict (tag_id) do update set ts = excluded.ts, value = excluded.value, quality = excluded.quality, updated_at = now()",
                        (t.id, t.num),
                    )
    return {"devices": len(by_dev), "tags": tag_count, "rows": total, "start": start.isoformat(), "end": end.isoformat()}


def clear_sample(conn) -> dict:
    """Remove every sample observation and the latest values that came from them."""
    with conn.transaction():
        nums = [r["tag_num"] for r in conn.execute(
            "select distinct t.num as tag_num from wg.tag_latest tl join wg.tag t on t.id = tl.tag_id where tl.quality & %s <> 0",
            (QUALITY_SAMPLE,),
        ).fetchall()]
        deleted = conn.execute("delete from wg.observation where quality & %s <> 0", (QUALITY_SAMPLE,)).rowcount
        conn.execute("delete from wg.tag_latest where quality & %s <> 0", (QUALITY_SAMPLE,))
        for n in nums:  # a tag may still have real readings underneath
            conn.execute(
                "insert into wg.tag_latest(tag_id, ts, value, quality) "
                "select t.id, o.ts, o.value, o.quality from wg.observation o join wg.tag t on t.num = o.tag_num "
                "where o.tag_num = %s order by o.ts desc limit 1 on conflict (tag_id) do nothing",
                (n,),
            )
    return {"rows_deleted": deleted}
