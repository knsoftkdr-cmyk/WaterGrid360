"""Anomaly detection against each sensor's own usual (blueprint task 59). Fixed rules, no AI model.

The last complete IST day of every sensor is compared with the median of its own earlier days. A day is unusual when it
is further from the median than the largest of: 3 x the normal day-to-day spread (median absolute deviation), 15 % of the
median, and a small fixed step per quantity (so sensor noise is not reported).

Only good readings count (out of range, spike and sample readings are left out). Flow and pressure are averaged while above
zero, so a day with less pumping is not mistaken for low pressure. "Unusual" is a reason to look, not a confirmed fault.
"""

from __future__ import annotations

import time as clock
from datetime import date, datetime, time, timedelta
from statistics import median

from .analytics import BAD_BITS, IST

BASE_DAYS = 28
MIN_DAYS = 7        # earlier days needed before "usual" means anything
SPREADS = 3.0
MIN_PCT = 15.0
MIN_HOURS = 6       # an average needs readings in this many hours of the day
MIN_HOURS_SUM = 20  # a day total needs this many of the 24 hourly values
STEP = {"level": 0.2, "pressure": 0.2, "ph": 0.3, "turbidity": 0.2, "chlorine": 0.1, "flow_rate": 5.0, "volume": 10.0,
        "energy": 10.0, "runtime": 1.0}
MEASURE = {"flow_rate": "average while flowing", "pressure": "average while above zero", "volume": "day total",
           "energy": "day total", "runtime": "hours run in the day"}
CACHE_SECONDS = 1800
_cache: dict[tuple, tuple[float, dict]] = {}


def judge(by_day: dict[date, float], day: date, quantity: str) -> dict:
    """One sensor, one day. Pure: tested without a database."""
    before = [v for d, v in by_day.items() if d < day]
    out = {"state": "no_data", "value": by_day.get(day), "usual": None, "limit": None, "change_pct": None,
           "days_used": len(before)}
    if len(before) >= MIN_DAYS:
        usual = median(before)
        spread = 1.4826 * median(abs(v - usual) for v in before)
        limit = max(SPREADS * spread, abs(usual) * MIN_PCT / 100, STEP.get(quantity, 0.0))
        out.update(usual=usual, limit=limit)
    if out["value"] is None:
        return out
    if out["usual"] is None:
        return {**out, "state": "not_enough_days"}
    diff = out["value"] - out["usual"]
    out["change_pct"] = round(diff / abs(out["usual"]) * 100) if out["usual"] else None
    out["state"] = "usual" if abs(diff) <= out["limit"] else "high" if diff > 0 else "low"
    return out


_TAGS = """select t.num, t.code tag, t.name, t.unit, t.quantity, t.kind, d.code device, s.code site, s.name site_name
  from wg.tag t join wg.device d on d.id = t.device_id join wg.site s on s.id = d.site_id
  where s.merged_into is null and (
    (t.kind = 'instant' and t.quantity in ('level','pressure','ph','turbidity','chlorine','flow_rate'))
    or (t.kind = 'daily_total' and t.quantity = 'volume')
    or (t.kind = 'hourly_total' and (t.code like '%%_DAILY_KWH' or t.code like '%%_TODAY_RUN_HOURS')))"""

_DAYS = """select tag_num, (ts at time zone 'Asia/Kolkata')::date d, avg(value) av, sum(value) total,
    count(distinct date_trunc('hour', ts)) hours
  from wg.observation where tag_num = any(%s) and ts >= %s and ts < %s and quality & %s = 0 and (value > 0 or not tag_num = any(%s))
  group by 1, 2"""


def day_values(conn, tags: list[dict], first: date, last: date) -> dict[int, dict[date, float]]:
    kind = {t["num"]: t for t in tags}
    running = [t["num"] for t in tags if t["quantity"] in ("flow_rate", "pressure")]
    rows = conn.execute(_DAYS, (list(kind), datetime.combine(first, time(0), IST),
                                datetime.combine(last + timedelta(days=1), time(0), IST), BAD_BITS, running)).fetchall()
    out: dict[int, dict[date, float]] = {n: {} for n in kind}
    for r in rows:
        t = kind[r["tag_num"]]
        if t["kind"] == "instant":
            # a pump may run only a few hours, so running averages need fewer hours than a level
            if r["hours"] >= (2 if t["quantity"] in ("flow_rate", "pressure") else MIN_HOURS):
                out[r["tag_num"]][r["d"]] = r["av"]
        elif t["kind"] == "daily_total" or r["hours"] >= MIN_HOURS_SUM:
            out[r["tag_num"]][r["d"]] = r["total"]
    return out


def compute(conn, day: date) -> dict:
    tags = conn.execute(_TAGS).fetchall()
    values = day_values(conn, tags, day - timedelta(days=BASE_DAYS), day)
    items = []
    for t in tags:
        r = judge(values[t["num"]], day, t["quantity"])
        items.append({"site": t["site"], "site_name": t["site_name"], "device": t["device"], "tag": t["tag"], "name": t["name"], "unit": t["unit"],
                      "quantity": t["quantity"], "measure": MEASURE.get(t["quantity"], "average"),
                      **{k: round(v, 2) if isinstance(v, float) else v for k, v in r.items()}})
    unusual = [i for i in items if i["state"] in ("high", "low")]
    unusual.sort(key=lambda i: -abs(i["value"] - i["usual"]) / i["limit"])
    counts = {s: sum(i["state"] == s for i in items) for s in ("usual", "high", "low", "not_enough_days", "no_data")}
    return {"day": day.isoformat(), "base_days": BASE_DAYS, "min_days": MIN_DAYS, "sensors": len(items), "counts": counts,
            "unusual": unusual, "not_judged": [i for i in items if i["state"] in ("not_enough_days", "no_data")]}


def anomalies(conn, last_day: date) -> dict:
    """The check for one day, kept for half an hour: it reads about a million readings. Kept apart per tenant."""
    scope = conn.execute("select current_setting('wg.tenant_id', true) t, current_user u").fetchone()
    key = (scope["t"], scope["u"], last_day)
    hit = _cache.get(key)
    if hit and clock.monotonic() - hit[0] < CACHE_SECONDS:
        return hit[1]
    out = compute(conn, last_day)
    if len(_cache) > 50:
        _cache.clear()
    _cache[key] = (clock.monotonic(), out)
    return out
