"""Water balance engine (blueprint task 10).

For each measurement boundary and each IST day:  difference = inflow - outflow - storage increase.

Three boundaries follow the water from source to consumer:
  RAW_MAIN      intake discharge meters        -> WTP raw water inlet meters   (pipeline, no storage)
  TREATMENT     WTP raw water inlet meters     -> WTP clear water outlet meter  (storage: clear water sump)
  DISTRIBUTION  WTP clear water outlet meter   -> consumer meters               (storage: GLBRs / reservoirs)

Rules:
* Only real, valid readings (out-of-range, spike and sample readings are excluded by report_library.Data).
* A side with no reading makes the day "not measurable"; a side that reads zero while the other moves water is a
  meter anomaly, never a loss.
* A storage change counts only when the tank's plan area is known (STORAGE_AREA_M2, from drawings). Until then the
  level change is shown in metres and the balance is marked "storage not included".
* No boundary is engineering-verified yet: `verified` stays False until the department confirms which meter feeds
  which. The difference is an unexplained difference, not a measured loss.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from .report_library import (CONSUMER_TYPES, IST, Data, _bulk, data_end, intake_volume, wtp_production,
                             wtp_receipt)

TOLERANCE_PCT = 5.0  # provisional meter tolerance, to be approved by engineering
WTP = "WTP-BALAPPAKONA"

# Plan area (m2) of each storage tank, by site code: level change (m) x area = volume change (m3).
# Empty until the tank drawings are supplied. Never fill this with an estimate.
STORAGE_AREA_M2: dict[str, float] = {}

BOUNDARIES = [
    {"code": "RAW_MAIN", "name": "Raw water main", "from": "Intake pump house", "to": "WTP inlet",
     "inflow": "Intake discharge meters FM1 + FM2", "outflow": "WTP raw water inlet meters 1 + 2",
     "storage": "none (pipeline)"},
    {"code": "TREATMENT", "name": "Treatment plant", "from": "WTP inlet", "to": "WTP clear water outlet",
     "inflow": "WTP raw water inlet meters 1 + 2", "outflow": "Clear water outlet meter FM1",
     "storage": "Clear water sump", "note": "Filter backwash and sludge water are not metered and fall in the difference."},
    {"code": "DISTRIBUTION", "name": "Distribution", "from": "WTP clear water outlet", "to": "Consumer meters",
     "inflow": "Clear water outlet meter FM1", "outflow": "Branch line, municipal, industrial, housing and office meters",
     "storage": "GLBRs and reservoirs", "outflow_complete": False,
     "note": "Village supply from the GLBRs is not metered, so most water leaves this boundary without a meter: the "
             "difference cannot be read as a loss until every outlet is metered. The trunk main meter is left out "
             "because it feeds the same consumer meters (no double counting)."},
]
UNVERIFIED = "Boundary not yet confirmed by engineering drawings (which meter feeds which)."


def _level_change(d: Data, tags: list[dict], day: date) -> dict | None:
    """Level at day end minus level at day start, per storage tag (last valid reading at or before each moment)."""
    if not tags:
        return None
    start = datetime.combine(day, time(0), IST)
    end = start + timedelta(days=1)
    out = []
    for t in tags:
        vals = []
        for at in (start, end):
            r = d.conn.execute(
                "select value, quality from wg.observation where tag_num = %s and ts <= %s and ts > %s - interval '6 hours'"
                " and quality & %s = 0 order by ts desc limit 1", (t["num"], at, at, d.bad)).fetchone()
            vals.append(r["value"] if r else None)
        if None not in vals:
            out.append({"site": t["site"], "change_m": round(vals[1] - vals[0], 3)})
    m3 = [STORAGE_AREA_M2[x["site"]] * x["change_m"] for x in out if x["site"] in STORAGE_AREA_M2]
    return {"tanks": len(tags), "tanks_read": len(out), "level_change_m": out,
            "m3": round(sum(m3), 1) if out and len(m3) == len(out) == len(tags) else None}


def judge(inflow: float | None, outflow: float | None, storage_m3: float | None, storage_expected: bool,
          tolerance_pct: float = TOLERANCE_PCT) -> dict:
    """Verdict for one boundary-day. Pure: tested without a database."""
    if inflow is None or outflow is None:
        return {"verdict": "not_measurable", "difference_m3": None, "difference_pct": None,
                "reason": "No inflow reading" if inflow is None else "No outflow reading"}
    if (inflow <= 0 < outflow) or (outflow <= 0 < inflow):
        side = "inflow" if inflow <= 0 else "outflow"
        return {"verdict": "meter_anomaly", "difference_m3": None, "difference_pct": None,
                "reason": f"The {side} meter reads zero while the other side moves water: meter or data fault, not a loss"}
    if inflow == 0 and outflow == 0:
        return {"verdict": "no_flow", "difference_m3": 0.0, "difference_pct": None, "reason": "No water moved"}
    diff = inflow - outflow - (storage_m3 or 0.0)
    pct = diff / inflow * 100
    if abs(pct) <= tolerance_pct:
        verdict, reason = "balanced", f"Within the {tolerance_pct:g} % meter tolerance"
    elif diff > 0:
        verdict, reason = "difference", "More water in than out: unmetered use, leakage, storage or meter error. Investigate"
    else:
        verdict, reason = "gain", "More water out than in: meter mismatch or wrong boundary"
    if storage_expected and storage_m3 is None:
        reason += ". Storage change not included (tank area unknown)"
    return {"verdict": verdict, "difference_m3": round(diff, 1), "difference_pct": round(pct, 1), "reason": reason}


def compute(d: Data) -> dict:
    intake, receipt, outlet = intake_volume(d), wtp_receipt(d), wtp_production(d)
    consumers, cons_daily = _bulk(d, CONSUMER_TYPES)
    level = [t for t in d.tags() if t["quantity"] == "level"]
    sump = [t for t in level if t["site"] == WTP and t["code"] == "CWPH_SUMP_LEVEL"]
    tanks = [t for t in level if t["site_type"] in ("glbr", "reservoir", "elsr", "sump")]

    out = []
    for b in BOUNDARIES:
        days = []
        for day in d.days:
            if b["code"] == "RAW_MAIN":
                i = intake.get(day, {}).get("total")
                o = receipt.get(day, {}).get("m3")
                store, extra = None, {}
            elif b["code"] == "TREATMENT":
                i = receipt.get(day, {}).get("m3")
                o = outlet.get(day)
                store, extra = _level_change(d, sump, day), {}
            else:
                i = outlet.get(day)
                got = [cons_daily[x["code"]][day]["m3"] for x in consumers if day in cons_daily.get(x["code"], {})]
                o = sum(got) if got else None
                store, extra = _level_change(d, tanks, day), {"meters_reporting": len(got), "meters": len(consumers)}
            res = judge(i, o, store["m3"] if store else None, b["storage"].startswith("none") is False)
            if b.get("outflow_complete") is False and res["verdict"] in ("balanced", "difference", "gain"):
                res["verdict"] = "incomplete_boundary"
                res["reason"] = "Not every outlet is metered: the figure shows water not passing a consumer meter, not a loss"
            if extra and extra["meters_reporting"] < extra["meters"] and res["difference_m3"] is not None:
                res["reason"] += f". Only {extra['meters_reporting']} of {extra['meters']} consumer meters reported"
                res["complete"] = False
            days.append({"day": day.isoformat(), "inflow_m3": None if i is None else round(i, 1),
                         "outflow_m3": None if o is None else round(o, 1), "storage": store, **extra, **res})
        measured = [x for x in days if x["difference_m3"] is not None and x["verdict"] != "no_flow"]
        counts = {v: sum(x["verdict"] == v for x in days) for v in {x["verdict"] for x in days}}
        tin = sum(x["inflow_m3"] for x in measured)
        tdiff = sum(x["difference_m3"] for x in measured)
        out.append({**b, "verified": False, "verified_note": UNVERIFIED, "days": days,
                    "summary": {"days": len(days), "days_measured": len(measured),
                                "inflow_m3": round(tin, 1) if measured else None,
                                "difference_m3": round(tdiff, 1) if measured else None,
                                "difference_pct": round(tdiff / tin * 100, 1) if measured and tin else None,
                                "verdicts": counts}})
    return {"tolerance_pct": TOLERANCE_PCT, "boundaries": out,
            "rules": ["difference = inflow - outflow - storage increase",
                      "only valid real readings (out of range, spike and sample readings excluded)",
                      f"{TOLERANCE_PCT:g} % meter tolerance is provisional, to be approved by engineering",
                      "an unexplained difference is not a measured loss"]}


def compact(wb: dict) -> list[dict]:
    """A small form for the AI tools: one line per boundary-day."""
    return [{"boundary": b["name"], "from": b["from"], "to": b["to"], "verified": b["verified"],
             "summary": b["summary"], "note": b.get("note"),
             "days": [{k: x[k] for k in ("day", "inflow_m3", "outflow_m3", "difference_m3", "difference_pct", "verdict", "reason")}
                      for x in b["days"]]} for b in wb["boundaries"]]


def water_balance(conn, first: date, last: date, mode: str) -> dict:
    d = Data(conn, first, last, False, data_end(conn, mode))
    return {"window": {"first_day": first.isoformat(), "last_day": last.isoformat()}, **compute(d)}


def last_days(conn, days: int, mode: str) -> tuple[date, date]:
    """The last `days` complete IST days before the end of the data."""
    end = data_end(conn, mode).astimezone(IST).date() - timedelta(days=1)
    return end - timedelta(days=days - 1), end
