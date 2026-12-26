"""Master Reports Module, categories 12-15 (reports 97-120).

12 Operations, Maintenance & Citizen Service   13 GIS & Digital Twin
14 AI & Predictive Analytics                     15 Finance, Procurement & Governance

Same engine and rules as report_library: real records only, nothing invented, "Not recorded" where an input is not
held yet. Work records (alerts, incidents, work orders, AI runs, audit) are dated by the clock, so these reports
default to a period that ends today; telemetry-based ones end at the last reading.

Predictions in category 14 are transparent statistical / rule-based methods, named in each report. They are early
warnings to check, not trained machine-learning models (those need at least a year of validated history).
"""

from __future__ import annotations

import json
import math
import re
import statistics
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from .report_library import (
    IST, NOT_RECORDED, SUPPLY_CLASS, Data, _fmt_day, _ist, _r, _status_runs, chart, col, kpi, pct, report,
    supply_daily, table, total,
)

# ---- inputs that are not recorded in WaterGrid yet; reports use them as soon as they are set
FINANCE_INPUTS: dict = {
    "tariff_inr_per_kwh": None,      # APSPDCL HT tariff applicable to the scheme's pumping stations
    "capex_inr": {},                 # e.g. {"Telemetry devices": 0.0, "Pump sets": 0.0, ...}
    "om_annual_inr": {},             # e.g. {"Manpower": 0.0, "Chemicals": 0.0, "Repairs": 0.0}
}
SLA_TARGET_HOURS: dict = {}          # e.g. {"critical": {"acknowledge": 1, "repair": 24}, ...}
PUMP_SERVICE_INTERVAL_H: float | None = None   # preventive service interval for pump sets, from the O&M manual

SPEC_PLAUSIBLE = (0.02, 5.0)   # kWh per m³ a pumping station can plausibly use; outside is a meter fault
SEV_ORDER = {"critical": 0, "high": 1, "warning": 2, "medium": 2, "low": 3, "info": 4}
STAGES = [("Source", ["intake"]), ("Treatment", ["wtp"]), ("Pumping", ["pump_house"]),
          ("Storage", ["glbr", "glsr", "sump"]),
          ("Supply", ["trunk_main", "branch_line", "municipal_supply", "bulk_industrial", "housing", "office"])]
LOCATION_BASIS = {"mirrant": "Device GPS (Mirrant)", "approximate": "Approximate (placed on map)",
                  "surveyed": "Surveyed", None: "Not located"}


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _as_of(d: Data) -> datetime:
    """End of the period, or now if the period ends in the future."""
    return min(d.t1, _now())


def _hours(a: datetime | None, b: datetime | None) -> float | None:
    return None if a is None or b is None else max(0.0, (b - a).total_seconds() / 3600)


def _avg(vals):
    vals = [v for v in vals if v is not None]
    return sum(vals) / len(vals) if vals else None


def _users(d: Data) -> dict[str, dict]:
    return {u["username"]: u for u in d.conn.execute(
        "select username, full_name, role, active from wg.app_user").fetchall()}


def _who(users: dict, name: str | None) -> str | None:
    if not name:
        return None
    u = users.get(name)
    return f"{u['full_name']} ({name})" if u and u["full_name"] else name


def _output(v) -> dict:
    if isinstance(v, dict):
        return v
    try:
        return json.loads(v) if v else {}
    except (TypeError, ValueError):
        return {}


def _short(text: str | None, n: int = 220) -> str | None:
    if not text:
        return text
    text = " ".join(str(text).split())
    return text if len(text) <= n else text[: n - 1] + "…"


# ================================================================================================ network model

def _sites_geo(d: Data) -> list[dict]:
    return d.conn.execute(
        """select s.code, s.name, s.site_type, s.location_source,
                  extensions.st_y(s.location::extensions.geometry) lat, extensions.st_x(s.location::extensions.geometry) lon,
                  (select count(*) from wg.device dv where dv.site_id = s.id and dv.merged_into is null) devices
           from wg.site s where s.merged_into is null order by s.name""").fetchall()


def _km(a: dict, b: dict) -> float:
    r = 6371.0
    p1, p2 = math.radians(a["lat"]), math.radians(b["lat"])
    dp, dl = p2 - p1, math.radians(b["lon"] - a["lon"])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def _stage(site_type: str) -> int | None:
    return next((i for i, (_, types) in enumerate(STAGES) if site_type in types), None)


def network(d: Data) -> dict:
    """Indicative source-to-tap model, the same as the digital twin: each located asset is linked to the nearest
    located asset of the stage before it. Links are by stage and distance, not surveyed pipe routes."""
    sites = _sites_geo(d)
    by_code = {s["code"]: s for s in sites}
    parent, dist = {}, {}
    for s in sites:
        k = _stage(s["site_type"])
        if not k or s["lat"] is None:
            continue
        for back in range(k - 1, -1, -1):   # nearest stage upstream that has located assets
            ups = [u for u in sites if _stage(u["site_type"]) == back and u["lat"] is not None]
            if ups:
                best = min(ups, key=lambda u: _km(s, u))
                parent[s["code"]], dist[s["code"]] = best["code"], _km(s, best)
                break
    children = defaultdict(list)
    for c, p in parent.items():
        children[p].append(c)

    def downstream(code: str) -> list[str]:
        out, todo = [], list(children.get(code, []))
        while todo:
            c = todo.pop()
            out.append(c)
            todo.extend(children.get(c, []))
        return out

    def path(code: str) -> list[str]:
        out = [code]
        while out[-1] in parent:
            out.append(parent[out[-1]])
        return out[::-1]

    return {"sites": sites, "by_code": by_code, "parent": parent, "dist": dist, "children": children,
            "downstream": downstream, "path": path}


def _supply_avg(d: Data, codes: set[str]) -> dict[str, float]:
    """Average daily delivery per point in the period; if the period is after the last reading, the last 7 days."""
    if d.t0 >= d.data_end:
        end = d.data_end.astimezone(IST).date()
        d = Data(d.conn, end - timedelta(days=6), end, d.include_sample, d.data_end)
    pts = [p for p in d.supply_points() if p["code"] in codes]
    sup = supply_daily(d, pts)
    out = {}
    for p in pts:
        vals = [v["m3"] for v in sup[p["code"]].values() if v["m3"] is not None]
        if vals:
            out[p["code"]] = sum(vals) / len(vals)
    return out


# ================================================================================================ 12. Operations

SEV_COLS_ALERT = [col("raised", "Raised (IST)"), col("severity", "Severity"), col("site", "Site"), col("issue", "Issue"),
                  col("status", "Status"), col("ack", "Acknowledged by"), col("age", "Age", "h", True),
                  col("incident", "Incident")]


@report(97, 12, "Active Alerts & Incident Report", "List ongoing operational alerts and incidents", clock="now")
def r_active(d: Data, p: dict) -> dict:
    as_of = _as_of(d)
    users = _users(d)
    alerts = d.conn.execute(
        """select a.raised_at, a.severity, a.status, a.message, a.acknowledged_by, s.name site, i.ref
           from wg.alert a left join wg.site s on s.id = a.site_id left join wg.incident i on i.id = a.incident_id
           where a.raised_at < %s and a.status <> 'cleared'""", (d.t1,)).fetchall()
    incidents = d.conn.execute(
        """select i.ref, i.title, i.category, i.severity, i.status, i.assigned_to, i.created_at, i.due_at, s.name site
           from wg.incident i left join wg.site s on s.id = i.site_id
           where i.created_at < %s and (i.closed_at is null or i.closed_at >= %s)""", (d.t1, d.t1)).fetchall()
    a_rows = sorted(({"raised": _ist(a["raised_at"]), "severity": a["severity"].title(), "site": a["site"],
                      "issue": a["message"], "status": a["status"], "ack": _who(users, a["acknowledged_by"]),
                      "age": _r(_hours(a["raised_at"], as_of)), "incident": a["ref"], "_s": SEV_ORDER[a["severity"]]}
                     for a in alerts), key=lambda r: (r["_s"], r["raised"]))
    i_rows = sorted(({"ref": i["ref"], "title": i["title"], "site": i["site"], "category": i["category"].replace("_", " "),
                      "severity": i["severity"].title(), "status": i["status"].replace("_", " "),
                      "assigned": _who(users, i["assigned_to"]) or "Unassigned",
                      "age": _r(_hours(i["created_at"], as_of) / 24 if _hours(i["created_at"], as_of) else 0),
                      "due": _ist(i["due_at"]) or NOT_RECORDED,
                      "overdue": "Overdue" if i["due_at"] and i["due_at"] < as_of else "",
                      "_s": SEV_ORDER[i["severity"]]} for i in incidents), key=lambda r: (r["_s"], r["ref"]))
    sev = defaultdict(int)
    for a in alerts:
        sev[f"Alert: {a['severity']}"] += 1
    for i in incidents:
        sev[f"Incident: {i['severity']}"] += 1
    crit = sum(1 for a in alerts if a["severity"] == "critical")
    return {"kpis": [kpi("Active alerts", len(alerts), None, f"{crit} critical", "bad" if crit else "neutral"),
                     kpi("Acknowledged", pct(sum(1 for a in alerts if a["acknowledged_by"]), len(alerts)), "%"),
                     kpi("Open incidents", len(incidents)),
                     kpi("Unassigned incidents", sum(1 for i in incidents if not i["assigned_to"]), None, None,
                         "warn" if any(not i["assigned_to"] for i in incidents) else "good")],
            "chart": chart("pie", "kind", [("n", "Items")], [{"kind": k, "n": v} for k, v in sorted(sev.items())], None,
                           "Active items by severity"),
            "tables": [table("Active alerts", SEV_COLS_ALERT, a_rows, None if a_rows else "No active alerts."),
                       table("Open incidents", [col("ref", "Ref"), col("title", "Title"), col("site", "Site"),
                                                col("category", "Category"), col("severity", "Severity"),
                                                col("status", "Status"), col("assigned", "Assigned to"),
                                                col("age", "Age", "days", True), col("due", "Due (IST)"),
                                                col("overdue", "Overdue")], i_rows,
                             None if i_rows else "No open incidents.")],
            "notes": [f"Status as at {_ist(as_of)} IST: alerts raised up to the end of the period that are not cleared, "
                      "and incidents not closed by then."]}


@report(98, 12, "Incident Root Cause & Resolution Report", "Document verified causes and corrective actions", clock="now")
def r_root_cause(d: Data, p: dict) -> dict:
    users = _users(d)
    incs = d.conn.execute(
        """select i.id, i.ref, i.title, i.category, i.severity, i.status, i.resolution, i.resolved_by, i.approved_by,
                  i.created_at, i.closed_at, s.name site, to_jsonb(i)->>'confirmed_cause' confirmed_cause,
                  (select count(*) from wg.incident_evidence e where e.incident_id = i.id) evidence,
                  (select count(*) from wg.work_order w where w.incident_id = i.id) wo,
                  (select count(*) from wg.work_order w where w.incident_id = i.id and w.status = 'done') wo_done,
                  (select r.output from wg.agent_run r where r.incident_id = i.id and r.status = 'ok'
                   order by r.created_at desc limit 1) ai
           from wg.incident i left join wg.site s on s.id = i.site_id
           where i.created_at >= %s and i.created_at < %s order by i.created_at""", (d.t0, d.t1)).fetchall()
    rows, cause_rows = [], []
    for i in incs:
        ai = _output(i["ai"])
        causes = ai.get("probable_causes") or []
        top = causes[0] if causes else None
        verification = ("Verified (approved)" if i["approved_by"] else
                        "Resolved, awaiting approval" if i["resolution"] else "Cause not yet confirmed")
        rows.append({"ref": i["ref"], "title": i["title"], "site": i["site"], "category": i["category"].replace("_", " "),
                     "severity": i["severity"].title(), "status": i["status"].replace("_", " "),
                     "cause": i["confirmed_cause"] or (top["cause"] if top else NOT_RECORDED),
                     "cause_src": "Confirmed by engineer" if i["confirmed_cause"] else
                                  "AI investigation (to verify)" if top else "",
                     "resolution": _short(i["resolution"]) or "Pending", "resolved_by": _who(users, i["resolved_by"]),
                     "approved_by": _who(users, i["approved_by"]), "wo": f"{i['wo_done']} / {i['wo']}",
                     "evidence": i["evidence"], "hours": _r(_hours(i["created_at"], i["closed_at"])),
                     "status2": verification})
        for c in causes:
            cause_rows.append({"ref": i["ref"], "cause": c.get("cause"), "likelihood": (c.get("likelihood") or "").title(),
                               "evidence": "; ".join(c.get("evidence") or [])[:400]})
    verified = sum(1 for r in rows if r["status2"].startswith("Verified"))
    return {"kpis": [kpi("Incidents raised", len(rows)), kpi("Closed", sum(1 for i in incs if i["closed_at"])),
                     kpi("Root cause verified", verified, f"of {len(rows)}", None, "good" if verified == len(rows) else "warn"),
                     kpi("With AI investigation", sum(1 for i in incs if i["ai"]))],
            "chart": None,
            "tables": [table("Incidents: cause and resolution", [
                col("ref", "Ref"), col("title", "Title"), col("site", "Site"), col("category", "Category"),
                col("severity", "Severity"), col("status", "Status"), col("cause", "Probable root cause"),
                col("cause_src", "Cause source"), col("resolution", "Corrective action / resolution"),
                col("resolved_by", "Resolved by"), col("approved_by", "Approved by"), col("wo", "Work orders done"),
                col("evidence", "Evidence items", num=True), col("hours", "Time to close", "h", True),
                col("status2", "Verification")], rows, None if rows else "No incidents raised in this period."),
                       table("Probable causes with evidence", [col("ref", "Incident"), col("cause", "Cause"),
                                                               col("likelihood", "Likelihood"),
                                                               col("evidence", "Supporting evidence")], cause_rows,
                             None if cause_rows else "No AI investigation recorded for these incidents.")],
            "notes": ["A cause counts as verified only after the engineer's resolution has been approved. Causes "
                      "proposed by the AI investigator are hypotheses until then."]}


@report(99, 12, "Engineer Assignment & Productivity Report", "Track assigned work and completion status", clock="now")
def r_engineers(d: Data, p: dict) -> dict:
    as_of = _as_of(d)
    users = _users(d)
    incs = d.conn.execute(
        """select assigned_to, created_at, closed_at, due_at, status from wg.incident
           where assigned_to is not null and created_at < %s and (closed_at is null or closed_at >= %s)""",
        (d.t1, d.t0)).fetchall()
    wos = d.conn.execute(
        """select assigned_to, created_at, done_at, due_at, status from wg.work_order
           where incident_id is not null and created_at < %s and (done_at is null or done_at >= %s)""", (d.t1, d.t0)).fetchall()
    rows = []
    names = sorted({u for u, x in users.items() if x["active"]} | {i["assigned_to"] for i in incs}
                   | {w["assigned_to"] for w in wos if w["assigned_to"]})
    for n in names:
        mi = [i for i in incs if i["assigned_to"] == n]
        mw = [w for w in wos if w["assigned_to"] == n]
        closed = [i for i in mi if i["closed_at"] and i["closed_at"] < d.t1]
        done = [w for w in mw if w["done_at"] and w["done_at"] < d.t1]
        rows.append({"who": _who(users, n), "role": (users.get(n) or {}).get("role", ""),
                     "inc": len(mi), "inc_closed": len(closed), "inc_open": len(mi) - len(closed),
                     "inc_overdue": sum(1 for i in mi if i["due_at"] and i["due_at"] < as_of and i not in closed),
                     "wo": len(mw), "wo_done": len(done), "wo_open": len(mw) - len(done),
                     "wo_overdue": sum(1 for w in mw if w["due_at"] and w["due_at"] < as_of and w not in done),
                     "wo_hours": _r(_avg(_hours(w["created_at"], w["done_at"]) for w in done), 2),
                     "inc_hours": _r(_avg(_hours(i["created_at"], i["closed_at"]) for i in closed)),
                     "rate": pct(len(closed) + len(done), len(mi) + len(mw))})
    unassigned_wo = sum(1 for w in wos if not w["assigned_to"])
    rows.sort(key=lambda r: -(r["inc"] + r["wo"]))
    return {"kpis": [kpi("Work items assigned", sum(r["inc"] + r["wo"] for r in rows)),
                     kpi("Completed", sum(r["inc_closed"] + r["wo_done"] for r in rows)),
                     kpi("Overdue", sum(r["inc_overdue"] + r["wo_overdue"] for r in rows), None, None,
                         "bad" if any(r["inc_overdue"] + r["wo_overdue"] for r in rows) else "good"),
                     kpi("Unassigned work orders", unassigned_wo, None, None, "warn" if unassigned_wo else "good")],
            "chart": chart("bar", "who", [("inc", "Incidents"), ("wo", "Work orders"), ("done", "Completed")],
                           [{"who": r["who"], "inc": r["inc"], "wo": r["wo"], "done": r["inc_closed"] + r["wo_done"]}
                            for r in rows if r["inc"] + r["wo"]], None, "Assigned and completed work"),
            "tables": [table("Assignment and completion by person", [
                col("who", "Engineer / operator"), col("role", "Role"), col("inc", "Incidents", num=True),
                col("inc_closed", "Closed", num=True), col("inc_open", "Open", num=True),
                col("inc_overdue", "Overdue", num=True), col("wo", "Work orders", num=True),
                col("wo_done", "Done", num=True), col("wo_open", "Open", num=True), col("wo_overdue", "Overdue", num=True),
                col("wo_hours", "Avg time to finish a work order", "h", True),
                col("inc_hours", "Avg time to close an incident", "h", True),
                col("rate", "Completion", "%", True)], rows)],
            "notes": ["Counts work that was open at some point in the period. Overdue means past its due time and not "
                      "finished; items without a due time are never overdue."]}


def _calibration_due(d: Data) -> list[dict]:
    return d.conn.execute(
        """select dv.code, dv.name, s.name site, dv.vendor_device_type, dv.calibration_interval_days ci,
                  dv.last_calibration_on, c.valid_to, c.state, c.certificate_ref
           from wg.device dv left join wg.site s on s.id = dv.site_id
           left join lateral (select valid_to, state, certificate_ref from wg.calibration c
                              where c.device_id = dv.id order by valid_to desc nulls last limit 1) c on true
           where dv.merged_into is null order by s.name, dv.code""").fetchall()


def counter_step(prev: tuple | None, ts: datetime, value: float) -> float:
    """Increase of a counter that restarts at midnight IST since its previous reading."""
    if prev is None or prev[0].astimezone(IST).date() != ts.astimezone(IST).date() or value < prev[1]:
        return value
    return value - prev[1]


def stations(d: Data) -> dict[str, dict]:
    """Per-station daily energy, volume and pump hours, computed exactly as the Operations analytics page does
    (hourly report buckets summed, running meter totals differenced, flow rates integrated)."""
    cached = getattr(d, "_stations_cache", None)
    if cached is not None:
        return cached
    from .analytics import AnalyticsRepo
    codes = sorted({t["site"] for t in d.tags() if t["quantity"] == "energy" or t["code"].endswith("_TODAY_RUN_HOURS")})
    rows = d.conn.execute(
        """select s.code site, t.code tag, o.ts, o.value, o.quality from wg.observation o
           join wg.tag t on t.num = o.tag_num join wg.device dv on dv.id = t.device_id join wg.site s on s.id = dv.site_id
           where o.ts >= %s and o.ts < %s and o.quality & %s = 0 and s.code = any(%s)
             and t.quantity in ('energy', 'volume', 'flow_rate', 'runtime') order by o.ts""",
        (d.t0, d.t1, d.bad, codes)).fetchall() if codes else []
    series = defaultdict(list)
    prev: dict[tuple, tuple] = {}
    for r in rows:
        d._seen(r["quality"])
        key, value = (r["site"], r["tag"]), r["value"]
        # real pump houses send one value per hour; the demonstration feed sends a counter that grows through the day
        if r["quality"] & 64 and r["tag"].endswith(("_DAILY_KWH", "_TODAY_RUN_HOURS", "_TODAY_VOLUME")):
            value = counter_step(prev.get(key), r["ts"], r["value"])
            prev[key] = (r["ts"], r["value"])
        series[key].append((r["ts"], value))
    repo, names = AnalyticsRepo(d.conn), d.site_names()
    out = {c: repo._station(c, names.get(c, c), series, d.days) for c in codes}
    d._stations_cache = out
    return out


def scheme_energy(d: Data) -> dict:
    """Measured pumping energy and specific energy for the scheme, and how many stations pumped."""
    kwh_all = kwh_b = m3_b = 0.0
    active = 0
    st = stations(d)
    for code, x in st.items():
        k = total(y["energy_kwh"]["value"] for y in x["days"] if y["energy_kwh"])
        kwh_all += k or 0
        if k or any(pr["hours"] > 0 for y in x["days"] for pr in y["pumps"]):
            active += 1
        for y in x["days"]:
            e, v = y["energy_kwh"], y["volume_m3"]
            if e and v and e["value"] and v["value"] and min(e["coverage"], v["coverage"]) >= 0.8 \
                    and SPEC_PLAUSIBLE[0] <= e["value"] / v["value"] <= SPEC_PLAUSIBLE[1]:
                kwh_b, m3_b = kwh_b + e["value"], m3_b + v["value"]
    return {"kwh": round(kwh_all, 1) if kwh_all else None, "spec": round(kwh_b / m3_b, 3) if m3_b else None,
            "active": active, "stations": len(st)}


def _pump_hours(d: Data) -> dict[tuple[str, str], list[float]]:
    """Run hours per pump per day with readings, from the run-hour report buckets."""
    out = defaultdict(list)
    for code, st in stations(d).items():
        for x in st["days"]:
            for pr in x["pumps"]:
                out[(code, pr["pump"])].append(pr["hours"])
    return out


def _pumps(d: Data) -> list[tuple[str, str]]:
    return sorted({(t["site"], t["code"].split("_")[0]) for t in d.tags()
                   if t["code"].endswith("_STATUS") and t["code"][0] == "P" and t["code"].split("_")[0][1:].isdigit()})


def _last_value(d: Data, nums: list[int]) -> dict[int, tuple[datetime, float]]:
    if not nums:
        return {}
    rows = d.conn.execute(
        """select distinct on (tag_num) tag_num, ts, value, quality from wg.observation
           where tag_num = any(%s) and ts < %s and quality & %s = 0 order by tag_num, ts desc""",
        (nums, d.t1, d.bad)).fetchall()
    for r in rows:
        d._seen(r["quality"])
    return {r["tag_num"]: (r["ts"], r["value"]) for r in rows}


@report(100, 12, "Preventive Maintenance Schedule Report", "Plan routine equipment maintenance", status="partial",
        needs="Pump service intervals from the O&M manual")
def r_preventive(d: Data, p: dict) -> dict:
    as_of = _as_of(d).astimezone(IST).date()
    cal_rows, counts = [], defaultdict(int)
    for c in _calibration_due(d):
        due = c["valid_to"] or (c["last_calibration_on"] + timedelta(days=c["ci"]) if c["last_calibration_on"] and c["ci"] else None)
        status = ("Not recorded" if due is None else "Overdue" if due < as_of
                  else "Due within 30 days" if due <= as_of + timedelta(days=30) else "Scheduled")
        counts[status] += 1
        cal_rows.append({"device": c["code"], "name": c["name"], "site": c["site"], "task": "Meter / sensor calibration",
                         "cert": c["certificate_ref"] or NOT_RECORDED,
                         "due": _fmt_day(due) if due else NOT_RECORDED,
                         "days": (due - as_of).days if due else None, "status": status})
    order = {"Overdue": 0, "Due within 30 days": 1, "Scheduled": 2, "Not recorded": 3}
    cal_rows.sort(key=lambda r: (order[r["status"]], r["days"] if r["days"] is not None else 99999))
    pumps = _pumps(d)
    run_t = {(s, pmp): t if (t := d.tag(s, f"{pmp}_RUN_HOURS")) and t["kind"] == "counter" else None
             for s, pmp in pumps}  # an hourly amount is not the pump's lifetime counter
    last = _last_value(d, [t["num"] for t in run_t.values() if t])
    period_h = {k: total(v) for k, v in _pump_hours(d).items()}
    names = d.site_names()
    p_rows = []
    for s, pmp in pumps:
        t = run_t[(s, pmp)]
        lv = last.get(t["num"]) if t else None
        hrs = lv[1] if lv else None
        nxt = (PUMP_SERVICE_INTERVAL_H - (hrs % PUMP_SERVICE_INTERVAL_H)) if hrs is not None and PUMP_SERVICE_INTERVAL_H else None
        p_rows.append({"site": names.get(s, s), "pump": pmp, "total": _r(hrs), "as_of": _ist(lv[0]) if lv else "",
                       "period": period_h.get((s, pmp)), "next": _r(nxt) if nxt is not None else NOT_RECORDED,
                       "status": "Service interval not recorded" if not PUMP_SERVICE_INTERVAL_H else
                       ("Service due" if nxt is not None and nxt < 100 else "Scheduled")})
    return {"kpis": [kpi("Calibrations overdue", counts["Overdue"], None, None, "bad" if counts["Overdue"] else "good"),
                     kpi("Due within 30 days", counts["Due within 30 days"], None, None, "warn"),
                     kpi("Devices without a calibration date", counts["Not recorded"], f"of {len(cal_rows)}", None, "warn"),
                     kpi("Pump sets monitored", len(pumps))],
            "chart": chart("pie", "status", [("n", "Devices")],
                           [{"status": k, "n": counts[k]} for k in order if counts[k]], None, "Calibration schedule"),
            "tables": [table("Calibration schedule", [col("device", "Device"), col("name", "Name"), col("site", "Site"),
                                                      col("task", "Task"), col("cert", "Certificate"),
                                                      col("due", "Due date"), col("days", "Days left", num=True),
                                                      col("status", "Status")], cal_rows),
                       table("Pump sets: running hours for service planning", [
                           col("site", "Station"), col("pump", "Pump"), col("total", "Total run hours", "h", True),
                           col("as_of", "Reading at (IST)"), col("period", "Run hours in period", "h", True),
                           col("next", "Hours to next service", "h"), col("status", "Status")], p_rows)],
            "notes": ["Calibration due dates come from the calibration register (certificate validity) or the last "
                      "calibration date plus the device's calibration interval.",
                      "Pump service is planned on running hours; the service interval is not recorded yet."]}


@report(101, 12, "Breakdown Maintenance Report", "Record breakdowns and repair activities", clock="now")
def r_breakdowns(d: Data, p: dict) -> dict:
    users = _users(d)
    names = d.site_names()
    trip_t = [t for t in d.tags() if t["code"].endswith("_TRIP")]
    pts = d.points([t["num"] for t in trip_t])
    rows = []
    for t in trip_t:
        series = pts.get(t["num"], [])
        start = None
        for ts, v in series + [(d.t1, 0.0)]:
            if v >= 0.5 and start is None:
                start = ts
            elif v < 0.5 and start is not None:
                rows.append({"when": _ist(start), "site": names.get(t["site"], t["site"]),
                             "asset": t["code"].replace("_TRIP", ""), "type": "Pump trip", "detail": "Trip signal on",
                             "hours": _r(_hours(start, ts), 2), "action": "", "by": "", "status": "Restored"})
                start = None
    issues = d.conn.execute(
        """select q.started_at, q.ended_at, q.status, q.rule_code, r.name, s.name site, dv.code device
           from wg.quality_issue q join wg.quality_rule r on r.code = q.rule_code
           left join wg.device dv on dv.id = coalesce(q.device_id, (select device_id from wg.tag where id = q.tag_id))
           left join wg.site s on s.id = dv.site_id
           where q.rule_code in ('COMM_LOSS', 'STALE') and q.started_at < %s and (q.ended_at is null or q.ended_at >= %s)""",
        (d.t1, d.t0)).fetchall()
    seen = set()
    for q in issues:
        key = (q["device"], q["started_at"])
        if key in seen:
            continue
        seen.add(key)
        rows.append({"when": _ist(q["started_at"]), "site": q["site"], "asset": q["device"],
                     "type": "Device communication loss", "detail": q["name"],
                     "hours": _r(_hours(q["started_at"], q["ended_at"] or min(_as_of(d), d.data_end))),
                     "action": "", "by": "", "status": "Restored" if q["ended_at"] else "Not restored"})
    incs = d.conn.execute(
        """select i.ref, i.title, i.created_at, i.closed_at, i.resolution, i.resolved_by, i.status, s.name site,
                  (select string_agg(w.task || coalesce(' — ' || w.done_note, ''), '; ') from wg.work_order w
                   where w.incident_id = i.id) wo
           from wg.incident i left join wg.site s on s.id = i.site_id
           where i.category in ('equipment', 'data_quality') and i.created_at >= %s and i.created_at < %s""",
        (d.t0, d.t1)).fetchall()
    for i in incs:
        rows.append({"when": _ist(i["created_at"]), "site": i["site"], "asset": i["ref"], "type": "Equipment incident",
                     "detail": i["title"], "hours": _r(_hours(i["created_at"], i["closed_at"] or _as_of(d))),
                     "action": _short(i["resolution"] or i["wo"]) or "Pending", "by": _who(users, i["resolved_by"]),
                     "status": "Repaired" if i["closed_at"] else "Open"})
    rows.sort(key=lambda r: r["when"])
    by_type = defaultdict(float)
    for r in rows:
        by_type[r["type"]] += r["hours"] or 0
    return {"kpis": [kpi("Breakdowns", len(rows), None, None, "warn" if rows else "good"),
                     kpi("Pump trips", sum(1 for r in rows if r["type"] == "Pump trip")),
                     kpi("Downtime", total(r["hours"] for r in rows), "h"),
                     kpi("Not yet restored", sum(1 for r in rows if r["status"] in ("Open", "Not restored")), None, None,
                         "bad" if any(r["status"] in ("Open", "Not restored") for r in rows) else "good")],
            "chart": chart("bar", "type", [("hours", "Downtime (h)")],
                           [{"type": k, "hours": round(v, 1)} for k, v in by_type.items()], "h", "Downtime by breakdown type"),
            "tables": [table("Breakdowns and repairs", [col("when", "Started (IST)"), col("site", "Site"),
                                                        col("asset", "Asset / ref"), col("type", "Type"),
                                                        col("detail", "Detail"), col("hours", "Downtime", "h", True),
                                                        col("action", "Repair action"), col("by", "Repaired by"),
                                                        col("status", "Status")], rows,
                             None if rows else "No breakdown recorded in this period.")],
            "notes": ["Breakdowns are pump trip signals, device communication losses and equipment / data-quality "
                      "incidents. Telemetry events end at the last reading; incident downtime runs to closure."]}


@report(102, 12, "Spare Parts & Warranty Report", "Monitor spare availability and equipment warranty", status="needs_data",
        needs="Spare parts inventory and warranty dates per equipment item", clock="now")
def r_spares(d: Data, p: dict) -> dict:
    rows = [{"device": c["code"], "name": c["name"], "site": c["site"], "type": c["vendor_device_type"],
             "installed": NOT_RECORDED, "warranty": NOT_RECORDED, "spares": NOT_RECORDED,
             "cal": _fmt_day(c["valid_to"]) if c["valid_to"] else NOT_RECORDED} for c in _calibration_due(d)]
    pumps = _pumps(d)
    names = d.site_names()
    prow = [{"device": pmp, "name": "Pump set", "site": names.get(s, s), "type": "Pump", "installed": NOT_RECORDED,
             "warranty": NOT_RECORDED, "spares": NOT_RECORDED, "cal": ""} for s, pmp in pumps]
    return {"kpis": [kpi("Equipment items", len(rows) + len(prow)), kpi("With warranty date", 0, None, "not recorded", "warn"),
                     kpi("Spare stock records", 0, None, "not recorded", "warn")],
            "chart": None,
            "tables": [table("Telemetry devices", [col("device", "Device"), col("name", "Name"), col("site", "Site"),
                                                   col("type", "Type"), col("installed", "Installed on"),
                                                   col("warranty", "Warranty until"), col("spares", "Spares in stock"),
                                                   col("cal", "Calibration valid to")], rows),
                       table("Pump sets", [col("device", "Pump"), col("site", "Station"), col("installed", "Installed on"),
                                           col("warranty", "Warranty until"), col("spares", "Spares in stock")], prow)],
            "notes": ["The equipment list is from the asset register. Record installation and warranty dates, and the "
                      "spares store (item, quantity, minimum level), to complete this report."]}


@report(103, 12, "Citizen Complaints & Service Feedback Report", "Track complaints, affected locations and resolutions",
        status="needs_data", needs="Citizen complaint register (helpline / grievance portal) connected to WaterGrid",
        clock="now")
def r_complaints(d: Data, p: dict) -> dict:
    users = _users(d)
    incs = d.conn.execute(
        """select i.ref, i.title, i.created_at, i.status, i.assigned_to, i.closed_at, s.name site
           from wg.incident i left join wg.site s on s.id = i.site_id
           where i.category = 'supply' and i.created_at >= %s and i.created_at < %s order by i.created_at""",
        (d.t0, d.t1)).fetchall()
    rows = [{"ref": i["ref"], "when": _ist(i["created_at"]), "site": i["site"], "issue": i["title"],
             "status": i["status"].replace("_", " "), "assigned": _who(users, i["assigned_to"]) or "Unassigned",
             "hours": _r(_hours(i["created_at"], i["closed_at"]))} for i in incs]
    return {"kpis": [kpi("Citizen complaints", None, None, "no complaint register connected", "warn"),
                     kpi("Supply issues raised by operations", len(rows))],
            "chart": None,
            "tables": [table("Citizen complaints", [col("ref", "Complaint no."), col("village", "Village"),
                                                    col("issue", "Complaint"), col("status", "Status")], [],
                             "No complaint register is connected yet."),
                       table("Supply issues raised by operations (not citizen complaints)", [
                           col("ref", "Incident"), col("when", "Raised (IST)"), col("site", "Site"), col("issue", "Issue"),
                           col("status", "Status"), col("assigned", "Assigned to"),
                           col("hours", "Time to close", "h", True)], rows)],
            "notes": ["Citizen complaints and feedback need the helpline / grievance register (e.g. Spandana, 1902) "
                      "to be connected; until then supply issues found by operators are shown separately."]}


@report(104, 12, "SLA & Mean Time to Repair Report", "Measure response time, repair time and service restoration",
        clock="now")
def r_sla(d: Data, p: dict) -> dict:
    alerts = d.conn.execute(
        """select severity, raised_at, started_at, acknowledged_at, cleared_at, status from wg.alert
           where raised_at >= %s and raised_at < %s""", (d.t0, d.t1)).fetchall()
    incs = d.conn.execute(
        """select i.ref, i.severity, i.created_at, i.closed_at, i.status,
                  (select min(e.at) from wg.incident_event e where e.incident_id = i.id and e.action like 'assign%%') assigned_at,
                  (select min(e.at) from wg.incident_event e where e.incident_id = i.id and e.action = 'start') started_at
           from wg.incident i where i.created_at >= %s and i.created_at < %s""", (d.t0, d.t1)).fetchall()

    def target(sev, what):
        v = SLA_TARGET_HOURS.get(sev, {}).get(what)
        return v if v is not None else NOT_RECORDED

    a_rows = []
    for sev in ("critical", "warning", "info"):
        group = [a for a in alerts if a["severity"] == sev]
        if not group:
            continue
        mtta = _avg(_hours(a["raised_at"], a["acknowledged_at"]) for a in group if a["acknowledged_at"])
        mttr = _avg(_hours(a["started_at"], a["cleared_at"]) for a in group if a["cleared_at"])
        a_rows.append({"sev": sev.title(), "n": len(group), "acked": sum(1 for a in group if a["acknowledged_at"]),
                       "cleared": sum(1 for a in group if a["status"] == "cleared"), "mtta": _r(mtta, 2),
                       "mttr": _r(mttr, 2), "t_ack": target(sev, "acknowledge"), "t_rep": target(sev, "repair")})
    i_rows = []
    for i in incs:
        i_rows.append({"ref": i["ref"], "sev": i["severity"].title(), "status": i["status"].replace("_", " "),
                       "assign": _r(_hours(i["created_at"], i["assigned_at"]), 2),
                       "respond": _r(_hours(i["created_at"], i["started_at"]), 2),
                       "restore": _r(_hours(i["created_at"], i["closed_at"]), 2), "target": target(i["severity"], "repair"),
                       "sla": "Target not set" if not isinstance(target(i["severity"], "repair"), (int, float)) else
                       ("Met" if i["closed_at"] and _hours(i["created_at"], i["closed_at"]) <= target(i["severity"], "repair")
                        else "Not met" if i["closed_at"] else "Open")})
    mttr_i = _avg(r["restore"] for r in i_rows)
    return {"kpis": [kpi("Mean time to acknowledge (alerts)", _r(_avg(_hours(a["raised_at"], a["acknowledged_at"])
                                                                       for a in alerts if a["acknowledged_at"]), 2), "h"),
                     kpi("Mean time to clear (alerts)", _r(_avg(_hours(a["started_at"], a["cleared_at"])
                                                               for a in alerts if a["cleared_at"]), 1), "h"),
                     kpi("Mean time to repair (incidents)", _r(mttr_i, 1), "h",
                         f"{sum(1 for r in i_rows if r['restore'] is not None)} closed incident(s)"),
                     kpi("Incidents still open", sum(1 for r in i_rows if r["restore"] is None), None, None,
                         "warn" if any(r["restore"] is None for r in i_rows) else "good")],
            "chart": chart("bar", "sev", [("mtta", "Mean time to acknowledge (h)"), ("mttr", "Mean time to clear (h)")],
                           a_rows, "h", "Alert response by severity"),
            "tables": [table("Alerts: response and restoration by severity", [
                col("sev", "Severity"), col("n", "Alerts", num=True), col("acked", "Acknowledged", num=True),
                col("cleared", "Cleared", num=True), col("mtta", "Mean time to acknowledge", "h", True),
                col("mttr", "Mean time to clear", "h", True), col("t_ack", "Target to acknowledge", "h"),
                col("t_rep", "Target to restore", "h")], a_rows, None if a_rows else "No alerts raised in this period."),
                       table("Incidents: response and repair times", [
                           col("ref", "Incident"), col("sev", "Severity"), col("status", "Status"),
                           col("assign", "Time to assign", "h", True), col("respond", "Time to start work", "h", True),
                           col("restore", "Time to restore", "h", True), col("target", "SLA target", "h"),
                           col("sla", "SLA")], i_rows, None if i_rows else "No incidents raised in this period.")],
            "notes": ["Acknowledge time is from the alert being raised; clear time is from the condition starting to it "
                      "ending (reading time). Incident times run from creation to assignment, start of work and closure.",
                      "SLA targets are not approved yet; once set, each incident is marked Met / Not met."]}


# ================================================================================================ 13. GIS & twin

@report(105, 13, "GIS Asset Mapping & Coverage Report", "Display geographic distribution of water infrastructure",
        clock="now")
def r_gis_assets(d: Data, p: dict) -> dict:
    sites = _sites_geo(d)
    rows, basis_n, type_n = [], defaultdict(int), defaultdict(lambda: [0, 0])
    for s in sites:
        basis = LOCATION_BASIS.get(s["location_source"], s["location_source"] or "Not located")
        if s["lat"] is None:
            basis = "Not located"
        basis_n[basis] += 1
        st = s["site_type"].replace("_", " ").title()
        type_n[st][0] += 1
        type_n[st][1] += s["lat"] is not None
        rows.append({"site": s["name"], "code": s["code"], "type": st,
                     "stage": STAGES[_stage(s["site_type"])][0] if _stage(s["site_type"]) is not None else "Other",
                     "lat": _r(s["lat"], 5), "lon": _r(s["lon"], 5), "basis": basis, "devices": s["devices"]})
    located = [s for s in sites if s["lat"] is not None]
    spread = None
    if len(located) > 1:
        spread = max(_km(a, b) for a in located for b in located)
    gps = basis_n.get(LOCATION_BASIS["mirrant"], 0) + basis_n.get("Surveyed", 0)
    return {"kpis": [kpi("Assets", len(sites)), kpi("Mapped", pct(len(located), len(sites)), "%",
                                                     f"{len(located)} of {len(sites)}", "good" if len(located) == len(sites) else "warn"),
                     kpi("Position verified (GPS / survey)", gps, f"of {len(sites)}", None, "warn"),
                     kpi("Scheme extent", _r(spread, 1), "km", "widest distance between mapped assets")],
            "chart": chart("pie", "basis", [("n", "Assets")], [{"basis": k, "n": v} for k, v in basis_n.items()], None,
                           "How asset positions are known"),
            "tables": [table("Coverage by asset type", [col("type", "Asset type"), col("n", "Assets", num=True),
                                                        col("mapped", "Mapped", num=True), col("pct", "Mapped", "%", True)],
                             [{"type": k, "n": v[0], "mapped": v[1], "pct": pct(v[1], v[0])} for k, v in sorted(type_n.items())]),
                       table("Asset positions", [col("site", "Asset"), col("code", "Code"), col("type", "Type"),
                                                 col("stage", "Stage"), col("lat", "Latitude", num=True),
                                                 col("lon", "Longitude", num=True), col("basis", "Position basis"),
                                                 col("devices", "Devices", num=True)], rows)],
            "notes": ["'Device GPS' positions come from Mirrant Cloud and were checked to lie near Tadipatri; "
                      "'approximate' positions were placed on the map and need a field survey.",
                      "Village boundaries and pipeline routes are not mapped yet (GIS survey)."]}


def _link_rows(d: Data, net: dict) -> list[dict]:
    rows = []
    for s in net["sites"]:
        k = _stage(s["site_type"])
        if k is None:
            continue
        up = net["parent"].get(s["code"])
        rows.append({"down": s["name"], "stage": STAGES[k][0], "up": net["by_code"][up]["name"] if up else
                     ("(source)" if k == 0 else "Unknown: asset not mapped" if s["lat"] is None else "Unknown"),
                     "km": _r(net["dist"].get(s["code"]), 2), "basis": "Indicative: nearest upstream asset by stage"
                     if up else ""})
    return rows


@report(106, 13, "Source-to-Tap Network Connectivity Report", "Map relationships between connected infrastructure",
        status="partial", needs="Surveyed pipeline routes and connections")
def r_connectivity(d: Data, p: dict) -> dict:
    net = network(d)
    supply = [s for s in net["sites"] if _stage(s["site_type"]) == 4]
    avg = _supply_avg(d, {s["code"] for s in supply})
    paths = []
    for s in supply:
        chain = net["path"](s["code"]) if s["lat"] is not None else [s["code"]]
        paths.append({"point": s["name"], "path": " → ".join(net["by_code"][c]["name"] for c in chain),
                      "hops": len(chain) - 1, "complete": "Yes" if _stage(net["by_code"][chain[0]]["site_type"]) == 0
                      else "No: missing upstream position", "avg": _r(avg.get(s["code"]))})
    links = _link_rows(d, net)
    by_stage = defaultdict(int)
    for s in net["sites"]:
        if _stage(s["site_type"]) is not None:
            by_stage[STAGES[_stage(s["site_type"])][0]] += 1
    complete = sum(1 for x in paths if x["complete"] == "Yes")
    return {"kpis": [kpi("Assets in the network", sum(by_stage.values())), kpi("Links", len(net["parent"])),
                     kpi("Supply points traced to source", complete, f"of {len(paths)}", None,
                         "good" if complete == len(paths) else "warn"),
                     kpi("Assets not mapped", sum(1 for s in net["sites"] if s["lat"] is None), None, None, "warn")],
            "chart": chart("bar", "stage", [("n", "Assets")], [{"stage": k, "n": by_stage[k]} for k, _ in STAGES], None,
                           "Assets by stage, source to tap"),
            "tables": [table("Source-to-tap paths", [col("point", "Supply point"), col("path", "Path from source"),
                                                     col("hops", "Links", num=True), col("complete", "Traced to source"),
                                                     col("avg", "Avg delivered / day", "m³", True)], paths),
                       table("Network links", [col("down", "Asset"), col("stage", "Stage"), col("up", "Fed from"),
                                               col("km", "Straight-line distance", "km", True), col("basis", "Link basis")],
                             links)],
            "notes": ["Links follow the digital twin: each mapped asset is linked to the nearest mapped asset of the "
                      "stage upstream. They are indicative until the pipeline survey supplies the real routes."]}


@report(107, 13, "GIS Incident & Village Impact Report", "Identify downstream locations potentially affected by incidents",
        status="partial", needs="Surveyed pipeline routes; village-to-supply-point mapping", clock="now")
def r_impact(d: Data, p: dict) -> dict:
    net = network(d)
    events = d.conn.execute(
        """select 'Alert' kind, a.raised_at at, a.severity, a.message what, s.code site from wg.alert a
           join wg.site s on s.id = a.site_id where a.raised_at >= %s and a.raised_at < %s
           union all
           select 'Incident ' || i.ref, i.created_at, i.severity, i.title, s.code from wg.incident i
           join wg.site s on s.id = i.site_id where i.created_at >= %s and i.created_at < %s
           order by 2""", (d.t0, d.t1, d.t0, d.t1)).fetchall()
    supply_codes = {s["code"] for s in net["sites"] if _stage(s["site_type"]) == 4}
    avg = _supply_avg(d, supply_codes)
    rows, per_site = [], defaultdict(set)
    for e in events:
        site = net["by_code"].get(e["site"])
        if not site:
            continue
        down = [c for c in net["downstream"](e["site"]) if c in supply_codes]
        if e["site"] in supply_codes:
            down = [e["site"]] + down
        per_site[site["name"]] |= set(down)
        rows.append({"when": _ist(e["at"]), "event": e["kind"], "severity": e["severity"].title(), "site": site["name"],
                     "stage": STAGES[_stage(site["site_type"])][0] if _stage(site["site_type"]) is not None else "",
                     "what": e["what"], "n": len(down),
                     "points": ", ".join(net["by_code"][c]["name"] for c in down) or
                     ("Position not mapped" if site["lat"] is None else "None downstream"),
                     "m3": _r(total(avg.get(c) for c in down))})
    return {"kpis": [kpi("Events", len(rows)), kpi("Sites with events", len(per_site)),
                     kpi("Supply points possibly affected", len(set().union(*per_site.values())) if per_site else 0),
                     kpi("Supply at risk", total(r["m3"] for r in rows), "m³/day", "sum over events; may repeat a point")],
            "chart": chart("bar", "site", [("n", "Supply points downstream")],
                           [{"site": k, "n": len(v)} for k, v in sorted(per_site.items(), key=lambda x: -len(x[1]))], None,
                           "Supply points downstream of each affected site"),
            "tables": [table("Events and downstream impact", [
                col("when", "Time (IST)"), col("event", "Event"), col("severity", "Severity"), col("site", "Site"),
                col("stage", "Stage"), col("what", "Description"), col("n", "Supply points downstream", num=True),
                col("points", "Possibly affected"), col("m3", "Usual supply at risk", "m³/day", True)], rows,
                None if rows else "No alerts or incidents with a site in this period.")],
            "notes": ["Downstream points follow the indicative source-to-tap links (see the connectivity report). "
                      "Usual supply is the average daily delivery measured at each point in the period."]}


def _baseline(d: Data, net: dict) -> list[dict]:
    want = {"flow": ("FLOW_RATE",), "pressure": ("PRESSURE",), "level": ("LEVEL",)}
    tags = defaultdict(lambda: defaultdict(list))
    for t in d.tags():
        if t["quantity"] == "flow_rate":
            tags[t["site"]]["flow"].append(t["num"])
        elif t["quantity"] == "pressure":
            tags[t["site"]]["pressure"].append(t["num"])
        elif t["quantity"] == "level" and t["code"] != "BACKWASH_LEVEL":
            tags[t["site"]]["level"].append(t["num"])
    nums = [n for v in tags.values() for lst in v.values() for n in lst]
    rows = d.conn.execute(
        """select tag_num, avg(value) filter (where value > 0) v, min(value) lo, max(value) hi, count(*) n,
                  bit_or(quality) q from wg.observation
           where tag_num = any(%s) and ts >= %s and ts < %s and quality & %s = 0 group by 1""",
        (nums, d.t0, d.t1, d.bad)).fetchall() if nums else []
    stat = {}
    for r in rows:
        d._seen(r["q"])
        stat[r["tag_num"]] = r
    out = []
    del want
    for s in net["sites"]:
        k = _stage(s["site_type"])
        if k is None:
            continue
        t = tags.get(s["code"], {})
        agg = lambda kind, f: _r(_avg(stat[n][f] for n in t.get(kind, []) if n in stat), 2)  # noqa: E731
        out.append({"site": s["name"], "stage": STAGES[k][0], "flow": agg("flow", "v"), "pressure": agg("pressure", "v"),
                    "plo": agg("pressure", "lo"), "phi": agg("pressure", "hi"), "level": agg("level", "v"),
                    "llo": agg("level", "lo"), "lhi": agg("level", "hi"),
                    "readings": sum(stat[n]["n"] for kind in t.values() for n in kind if n in stat)})
    return out


@report(108, 13, "Hydraulic Network Simulation Report", "Evaluate modelled flow, pressure and storage scenarios",
        status="needs_data", needs="Hydraulic model inputs: pipe diameters, lengths, materials, elevations and pump curves")
def r_hydraulic(d: Data, p: dict) -> dict:
    net = network(d)
    rows = _baseline(d, net)
    measured = [r for r in rows if r["readings"]]
    return {"kpis": [kpi("Model status", "Not built", None, "inputs not recorded", "warn"),
                     kpi("Nodes with measurements", len(measured), f"of {len(rows)}"),
                     kpi("Measured readings", sum(r["readings"] for r in rows))],
            "chart": chart("bar", "site", [("flow", "Avg flow while flowing (m³/h)")],
                           [r for r in measured if r["flow"]], "m³/h", "Measured flow at network nodes"),
            "tables": [table("Measured baseline for model calibration", [
                col("site", "Node"), col("stage", "Stage"), col("flow", "Avg flow (flowing)", "m³/h", True),
                col("pressure", "Avg pressure", "bar", True), col("plo", "Min pressure", "bar", True),
                col("phi", "Max pressure", "bar", True), col("level", "Avg level", "m", True),
                col("llo", "Min level", "m", True), col("lhi", "Max level", "m", True),
                col("readings", "Readings", num=True)], rows)],
            "notes": ["A hydraulic simulation (e.g. EPANET) needs the pipe network: diameters, lengths, materials, node "
                      "elevations, reservoir dimensions and pump curves. None of these are recorded yet.",
                      "The measured flows, pressures and levels above are the baseline the model will be calibrated "
                      "against once it is built."]}


@report(109, 13, "Alternative Water Supply Scenario Report", "Evaluate alternative distribution arrangements",
        status="partial", needs="Surveyed interconnections, valve positions and spare pumping capacity")
def r_alternatives(d: Data, p: dict) -> dict:
    net = network(d)
    supply_codes = {s["code"] for s in net["sites"] if _stage(s["site_type"]) == 4}
    avg = _supply_avg(d, supply_codes)
    rows = []
    for s in net["sites"]:
        k = _stage(s["site_type"])
        if k is None or k >= 4 or s["lat"] is None:
            continue
        down = [c for c in net["downstream"](s["code"]) if c in supply_codes]
        if not down:
            continue
        peers = sorted((x for x in net["sites"] if _stage(x["site_type"]) == k and x["code"] != s["code"]
                        and x["lat"] is not None), key=lambda x: _km(s, x))
        alt = (f"{peers[0]['name']} ({_km(s, peers[0]):.1f} km away)" if peers and k >= 2
               else "None: single asset at this stage" if not peers or k < 2 else "")
        rows.append({"scenario": f"{s['name']} out of service", "stage": STAGES[k][0], "n": len(down),
                     "points": ", ".join(net["by_code"][c]["name"] for c in down),
                     "m3": _r(total(avg.get(c) for c in down)), "alt": alt,
                     "status": "Interconnection not confirmed" if k >= 2 and peers else "No alternative source"})
    rows.sort(key=lambda r: -(r["m3"] or 0))
    return {"kpis": [kpi("Outage scenarios", len(rows)),
                     kpi("Single points of failure", sum(1 for r in rows if r["status"] == "No alternative source"), None,
                         "source and treatment stages", "bad"),
                     kpi("Largest supply at risk", max((r["m3"] or 0 for r in rows), default=None), "m³/day")],
            "chart": chart("bar", "scenario", [("m3", "Usual supply at risk (m³/day)")], rows[:12], "m³/day",
                           "Supply at risk if an asset stops"),
            "tables": [table("Outage scenarios and alternatives", [
                col("scenario", "Scenario"), col("stage", "Stage"), col("n", "Supply points affected", num=True),
                col("points", "Supply points"), col("m3", "Usual supply at risk", "m³/day", True),
                col("alt", "Nearest alternative of the same stage"), col("status", "Status")], rows)],
            "notes": ["Each scenario takes one asset out of service and lists the supply points downstream on the "
                      "indicative network, with their measured average daily supply.",
                      "An alternative is only a candidate until the interconnection, valve arrangement and spare "
                      "capacity are confirmed in the field."]}


# ================================================================================================ 14. AI & predictive

TREND_MIN_DAYS = 14


def holt(series: list[float], horizon: int, alpha: float = 0.5, beta: float = 0.3, phi: float = 0.8
         ) -> tuple[list[float], float]:
    """Holt's smoothing with a damped trend (the trend fades by phi each day, so a short dip or rise is not
    projected for ever). Returns the forecast and the spread (std dev) of one-step errors."""
    level, trend = series[0], (series[1] - series[0]) if len(series) > 1 else 0.0
    errors = []
    for x in series[1:]:
        f = level + phi * trend
        errors.append(x - f)
        new_level = alpha * x + (1 - alpha) * (level + phi * trend)
        trend = beta * (new_level - level) + (1 - beta) * phi * trend
        level = new_level
    spread = statistics.pstdev(errors) if len(errors) > 1 else 0.0
    out, damp = [], 0.0
    for h in range(horizon):
        damp += phi ** (h + 1)
        out.append(max(0.0, level + damp * trend))
    return out, spread


@report(110, 14, "AI Water Demand Forecast Report", "Predict future water requirements", period="monthly")
def r_forecast(d: Data, p: dict) -> dict:
    horizon = 7
    pts = d.supply_points()
    sup = supply_daily(d, pts)
    last_full = d.data_end.astimezone(IST).date() - (timedelta(days=0) if d.data_end.astimezone(IST).hour >= 23
                                                    else timedelta(days=1))
    days = [x for x in d.days if x <= last_full]
    per_point, fut_tot = [], [0.0] * horizon
    spread_sq = 0.0
    start, used = None, set()
    for p_ in pts:
        got = sup[p_["code"]]
        hist = [(x, got[x]["m3"]) for x in days if x in got and got[x]["m3"] is not None and got[x]["coverage"] >= 0.8]
        if len(hist) < 5:
            per_point.append({"point": p_["name"], "days": len(hist), "avg": _r(_avg(v for _, v in hist)), "f": None,
                              "lo": None, "hi": None, "trend": "", "method": "Not enough history (needs 5 days)"})
            continue
        vals = [v for _, v in hist]
        if len(vals) >= TREND_MIN_DAYS:
            fc, sd = holt(vals, horizon)
            method = "Damped trend (Holt)"
        else:   # too short to trust a trend: the typical recent day, with a robust spread
            recent = vals[-7:]
            med = statistics.median(recent)
            sd = 1.4826 * statistics.median(abs(v - med) for v in recent)
            fc = [med] * horizon
            method = f"Median of last {len(recent)} days (history < {TREND_MIN_DAYS} days)"
        used.add(p_["code"])
        start = max(start or hist[-1][0], hist[-1][0])
        for i, v in enumerate(fc):
            fut_tot[i] += v
        spread_sq += sd ** 2
        f_avg = sum(fc) / horizon
        h_avg = sum(vals[-7:]) / len(vals[-7:])
        change = pct(f_avg - h_avg, h_avg)
        per_point.append({"point": p_["name"], "days": len(hist), "avg": _r(h_avg), "f": _r(f_avg),
                          "lo": _r(max(0, f_avg - 1.28 * sd)), "hi": _r(f_avg + 1.28 * sd),
                          "trend": "" if not method.startswith("Damped") else
                          "Rising" if change and change > 5 else "Falling" if change and change < -5 else "Steady",
                          "method": method})
    sd_tot = math.sqrt(spread_sq)
    hist_tot = {x: total(sup[c][x]["m3"] for c in used if x in sup[c] and sup[c][x]["coverage"] >= 0.8) for x in days}
    first = next((x for x in days if hist_tot[x]), None)
    rows = [{"day": _fmt_day(x), "actual": hist_tot[x], "forecast": None, "lo": None, "hi": None}
            for x in days if first and x >= first]
    if start:
        for i in range(horizon):
            day = start + timedelta(days=i + 1)
            rows.append({"day": _fmt_day(day), "actual": None, "forecast": _r(fut_tot[i]),
                         "lo": _r(max(0, fut_tot[i] - 1.28 * sd_tot)), "hi": _r(fut_tot[i] + 1.28 * sd_tot)})
    fc_rows = [r for r in rows if r["forecast"] is not None]
    return {"kpis": [kpi("Forecast demand, next 7 days", total(r["forecast"] for r in fc_rows), "m³",
                         "metered supply points with ≥ 5 days of history", "neutral" if fc_rows else "warn"),
                     kpi("Average per day", _r(_avg(r["forecast"] for r in fc_rows)), "m³/day"),
                     kpi("Last 7 days actual per day", _r(_avg(v for v in list(hist_tot.values())[-7:])), "m³/day",
                         "same supply points"),
                     kpi("Points forecast", sum(1 for r in per_point if r["f"] is not None), f"of {len(per_point)}")],
            "chart": chart("line", "day", [("actual", "Actual (m³)"), ("forecast", "Forecast (m³)"),
                                           ("lo", "Low (80 %)"), ("hi", "High (80 %)")], rows, "m³",
                           "Water demand: actual and forecast"),
            "tables": [table("Daily demand: actual and forecast", [
                col("day", "Day"), col("actual", "Actual", "m³", True), col("forecast", "Forecast", "m³", True),
                col("lo", "Low (80 %)", "m³", True), col("hi", "High (80 %)", "m³", True)], rows),
                       table("Forecast by supply point", [col("point", "Supply point"), col("days", "History days", num=True),
                                                          col("avg", "Recent avg / day", "m³", True),
                                                          col("f", "Forecast avg / day", "m³", True),
                                                          col("lo", "Low (80 %)", "m³", True),
                                                          col("hi", "High (80 %)", "m³", True), col("trend", "Trend"),
                                                          col("method", "Method")],
                             per_point)],
            "notes": [f"Method: with at least {TREND_MIN_DAYS} good days, Holt's damped-trend smoothing on each point's "
                      "daily delivery (α 0.5, β 0.3, φ 0.8), band ±1.28 × the spread of past one-step errors (about "
                      "80 %). With less history a trend is not trusted: the forecast is the median of the last 7 days, "
                      "band ±1.28 × the robust spread. A statistical forecast, not a trained machine-learning model.",
                      "History is the selected period (default: the last 60 days). Days whose readings cover less "
                      "than 80 % of the day, and the last incomplete day, are left out."]}


def _slope(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) < 3:
        return None
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    den = sum((x - mx) ** 2 for x in xs)
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den if den else None


@report(111, 14, "AI Water Shortage & Reservoir Depletion Prediction Report", "Estimate future storage shortages")
def r_depletion(d: Data, p: dict) -> dict:
    rules = {r["code"]: r["threshold"] for r in d.conn.execute(
        "select code, threshold from wg.alert_rule where code in ('RESERVOIR_LOW', 'SUMP_LOW')").fetchall()}
    tags = [t for t in d.tags() if t["quantity"] == "level" and t["code"] != "BACKWASH_LEVEL"
            and t["site_type"] in ("glbr", "glsr", "sump", "pump_house", "intake", "wtp")]
    daily = d.daily([t["num"] for t in tags], "avg")
    rows = []
    for t in tags:
        series = sorted(daily.get(t["num"], {}).items())
        if not series:
            rows.append({"site": t["site_name"], "tag": t["code"], "days": 0, "last": None, "max": t["range_max"],
                         "low": None, "slope": None, "eta": None, "risk": "No readings"})
            continue
        low = rules.get("RESERVOIR_LOW" if t["site_type"] in ("glbr", "glsr") else "SUMP_LOW", 0.3)
        xs = [(day - series[0][0]).days for day, _ in series]
        ys = [r["mean"] for _, r in series]
        slope = _slope(xs, ys)
        if slope is not None and abs(slope) < 0.005:   # under 5 mm a day is steady, not a trend
            slope = 0.0
        last = ys[-1]
        eta = (last - low) / -slope if slope is not None and slope < 0 and last > low else (0.0 if last <= low else None)
        risk = ("Below low level" if last <= low else "Not enough history (needs 3 days)" if slope is None
                else "High" if eta is not None and eta <= 3 else "Medium" if eta is not None and eta <= 7 else "Low")
        rows.append({"site": t["site_name"], "tag": t["code"], "days": len(series), "last": _r(last, 2),
                     "max": t["range_max"], "low": low, "slope": _r(slope, 3), "eta": _r(eta, 1), "risk": risk})
    order = {"Below low level": 0, "High": 1, "Medium": 2, "Low": 3}
    rows.sort(key=lambda r: (order.get(r["risk"], 4), r["site"]))
    risky = sum(1 for r in rows if r["risk"] in ("Below low level", "High", "Medium"))
    return {"kpis": [kpi("Storages assessed", sum(1 for r in rows if r["days"])),
                     kpi("At risk within 7 days", risky, None, None, "bad" if risky else "good"),
                     kpi("Falling level", sum(1 for r in rows if r["slope"] is not None and r["slope"] < 0))],
            "chart": chart("bar", "site", [("slope", "Level trend (m/day)")],
                           [r for r in rows if r["slope"] is not None], "m/day", "Daily level trend by storage"),
            "tables": [table("Storage depletion outlook", [
                col("site", "Storage"), col("tag", "Level tag"), col("days", "Days of data", num=True),
                col("last", "Latest daily avg", "m", True), col("max", "Sensor range max", "m", True),
                col("low", "Low-level threshold", "m", True), col("slope", "Trend", "m/day", True),
                col("eta", "Days to low level", "days", True), col("risk", "Status")], rows)],
            "notes": ["Method: straight-line trend of the daily average level over the period; days to low level = "
                      "(latest level − alert threshold) ÷ fall per day. Thresholds are the RESERVOIR_LOW / SUMP_LOW "
                      "alert rules.",
                      "Storage volumes need tank dimensions (not recorded); levels are compared in metres."]}


def _site_risk_table(d: Data, pump_rows: list[dict]) -> dict:
    """Rule-based risk score per site: open alerts + open incidents + highest pump risk score."""
    alerts = d.conn.execute(
        """select s.name site, a.severity, count(*) n from wg.alert a join wg.site s on s.id = a.site_id
           where a.status <> 'cleared' and s.merged_into is null group by 1, 2""").fetchall()
    incs = d.conn.execute(
        """select s.name site, i.severity, count(*) n from wg.incident i join wg.site s on s.id = i.site_id
           where i.closed_at is null and s.merged_into is null group by 1, 2""").fetchall()
    sites = defaultdict(lambda: {"a": 0, "i": 0, "ap": 0, "ip": 0, "pump": 0})
    for a in alerts:
        x = sites[a["site"]]
        x["a"] += a["n"]
        x["ap"] += {"critical": 30, "warning": 15}.get(a["severity"], 5) * a["n"]
    for i in incs:
        x = sites[i["site"]]
        x["i"] += i["n"]
        x["ip"] += {"critical": 30, "high": 25, "medium": 15}.get(i["severity"], 5) * i["n"]
    for r in pump_rows:
        if r["score"]:
            x = sites[r["site"]]
            x["pump"] = max(x["pump"], r["score"])
    rows = []
    for name, x in sites.items():
        score = min(100, min(50, x["ap"]) + min(40, x["ip"]) + min(30, x["pump"]))
        why = []
        if x["a"]:
            why.append(f"{x['a']} open alert(s)")
        if x["i"]:
            why.append(f"{x['i']} open incident(s)")
        if x["pump"]:
            why.append(f"pump risk score {x['pump']}")
        rows.append({"site": name, "alerts": x["a"], "incidents": x["i"], "pump": x["pump"], "score": score,
                     "risk": "High" if score >= 50 else "Medium" if score >= 25 else "Low", "why": "; ".join(why)})
    rows.sort(key=lambda r: (-r["score"], r["site"]))
    return table("Site risk ranking (open alerts and incidents now, pump risk for the period)", [
        col("site", "Site"), col("alerts", "Open alerts", num=True), col("incidents", "Open incidents", num=True),
        col("pump", "Pump score", num=True), col("score", "Site risk score", num=True), col("risk", "Risk"),
        col("why", "Reason")], rows, None if rows else "No site has a risk sign now.")


@report(112, 14, "AI Predictive Pump Failure Report", "Identify equipment failure risks before breakdowns")
def r_pump_risk(d: Data, p: dict) -> dict:
    pumps = _pumps(d)
    names = d.site_names()
    status_t = {(s, x): d.tag(s, f"{x}_STATUS") for s, x in pumps}
    trip_t = {(s, x): d.tag(s, f"{x}_TRIP") for s, x in pumps}
    press_t = {(s, x): d.tag(s, f"{x}_PRESSURE") for s, x in pumps}
    pts = d.points([t["num"] for t in list(status_t.values()) + list(trip_t.values()) if t])
    press = {}
    nums = [t["num"] for t in press_t.values() if t]
    if nums:
        for r in d.conn.execute(
                """select tag_num, avg(value) v, stddev_pop(value) sd, bit_or(quality) q from wg.observation
                   where tag_num = any(%s) and ts >= %s and ts < %s and quality & %s = 0 and value > 0 group by 1""",
                (nums, d.t0, d.t1, d.bad)).fetchall():
            d._seen(r["q"])
            press[r["tag_num"]] = r
    hours = _pump_hours(d)
    prev_end = d.days[0] - timedelta(days=1)   # the same number of days just before this period
    prev_hours = _pump_hours(Data(d.conn, prev_end - timedelta(days=len(d.days) - 1), prev_end,
                                  d.include_sample, d.data_end))
    rows = []
    for key in pumps:
        s, x = key
        st = status_t[key]
        sp = pts.get(st["num"], []) if st else []
        runs = _status_runs(sp, d.t1)
        seen_days = {t.astimezone(IST).date() for t, _ in sp}
        days = max(1, len(seen_days), len(hours.get(key, [])))
        starts = sum(r["starts"] for r in runs.values())
        hrs = hours.get(key) or [r["secs"] / 3600 for r in runs.values()]
        avg_h = _avg(hrs)
        trips = 0
        tt = trip_t[key]
        if tt:
            prev = 0.0
            for _, v in pts.get(tt["num"], []):
                trips += prev < 0.5 <= v
                prev = v
        pr = press.get(press_t[key]["num"]) if press_t[key] else None
        cv = pr["sd"] / pr["v"] * 100 if pr and pr["v"] else None
        score, why = 0, []
        if trips:
            score += min(50, 25 * trips)
            why.append(f"{trips} trip(s)")
        if starts / days > 6:
            score += 20
            why.append(f"{starts / days:.1f} starts/day (frequent cycling)")
        if avg_h is not None and avg_h > 20:
            score += 20
            why.append(f"{avg_h:.1f} h/day running (little rest)")
        if cv is not None and cv > 15:
            score += 15
            why.append(f"pressure varies {cv:.0f} % while running")
        if avg_h == 0 and any((_avg(hours.get(k) or []) or 0) > 0 for k in pumps if k[0] == s and k != key):
            score += 5
            why.append("standby pump not exercised")
        todo = []
        before = _avg(prev_hours.get(key) or [])
        if before is not None and avg_h is not None and avg_h - before >= 2 and avg_h > before * 1.5:
            score += 10
            why.append(f"run hours up from {before:.1f} to {avg_h:.1f} h/day")
            todo.append("Check why run hours rose (leak, demand, pump wear)")
        if "standby pump not exercised" in why:
            todo.append("Run the standby pump for a short test")
        if not starts and avg_h is not None and 1 <= avg_h < 23:
            why.append("run hours recorded but no start seen")
            todo.append("Check the pump status signal")
        if not sp and not hours.get(key):
            risk = "No readings"
        else:
            risk = "High" if score >= 50 else "Medium" if score >= 25 else "Low"
        rows.append({"site": names.get(s, s), "pump": x, "hours": _r(avg_h, 1), "starts": _r(starts / days, 1),
                     "trips": trips, "cv": _r(cv, 1), "score": score, "risk": risk,
                     "why": "; ".join(why) or "No warning signs", "action":
                     "Inspect before next run: check protection relay, motor insulation, bearings" if risk == "High" else
                     "Schedule inspection; review run pattern" if risk == "Medium" else "; ".join(todo)})
    order = {"High": 0, "Medium": 1, "Low": 2}
    rows.sort(key=lambda r: (order.get(r["risk"], 3), -r["score"]))
    return {"kpis": [kpi("Pumps assessed", sum(1 for r in rows if r["risk"] != "No readings"), f"of {len(rows)}"),
                     kpi("High risk", sum(1 for r in rows if r["risk"] == "High"), None, None,
                         "bad" if any(r["risk"] == "High" for r in rows) else "good"),
                     kpi("Medium risk", sum(1 for r in rows if r["risk"] == "Medium"), None, None, "warn"),
                     kpi("Trips in period", sum(r["trips"] for r in rows))],
            "chart": chart("bar", "label", [("score", "Risk score")],
                           [{"label": f"{r['site']} {r['pump']}", "score": r["score"]} for r in rows if r["risk"] != "No readings"],
                           None, "Pump risk score"),
            "tables": [table("Pump failure risk", [col("site", "Station"), col("pump", "Pump"),
                                                   col("hours", "Run hours / day", "h", True),
                                                   col("starts", "Starts / day", num=True), col("trips", "Trips", num=True),
                                                   col("cv", "Pressure variation", "%", True),
                                                   col("score", "Risk score", num=True), col("risk", "Risk"),
                                                   col("why", "Warning signs"), col("action", "Recommended action")], rows),
                       _site_risk_table(d, rows)],
            "notes": ["Method: rule-based early warning. Points: trips 25 each (max 50), more than 6 starts a day 20, "
                      "more than 20 running hours a day 20, discharge pressure varying more than 15 % 15, standby not "
                      "run 5, run hours up by half and 2 h a day against the previous period 10. High ≥ 50, Medium ≥ 25.",
                      "Vibration, winding temperature and motor current are not metered; a trained failure model needs "
                      "them and at least a year of history with recorded failures."]}


@report(113, 14, "AI Leakage & Abnormal Consumption Prediction Report",
        "Identify probable leakage and unusual consumption patterns", site_filter=True)
def r_leakage(d: Data, p: dict) -> dict:
    pts = d.supply_points(p.get("site"))
    codes = {x["code"] for x in pts}
    rate_t = {t["site"]: t["num"] for t in d.tags() if t["site"] in codes and t["code"] == "FLOW_RATE"}
    mnf = {}
    if rate_t:
        for r in d.conn.execute(
                """select tag_num, avg(value) filter (where extract(hour from ts at time zone 'Asia/Kolkata') between 1 and 3) night,
                          avg(value) allday, count(*) filter (where extract(hour from ts at time zone 'Asia/Kolkata') between 1 and 3) n,
                          bit_or(quality) q
                   from wg.observation where tag_num = any(%s) and ts >= %s and ts < %s and quality & %s = 0 group by 1""",
                (list(rate_t.values()), d.t0, d.t1, d.bad)).fetchall():
            d._seen(r["q"])
            mnf[r["tag_num"]] = r
    sup = supply_daily(d, pts)
    rows, anomalies = [], []
    for x in pts:
        m = mnf.get(rate_t.get(x["code"]))
        ratio = m["night"] / m["allday"] if m and m["night"] is not None and m["allday"] else None
        domestic = SUPPLY_CLASS.get(x["site_type"]) == "Domestic"
        flag = ("No night readings" if m is None or not m["n"] else
                "Possible leakage / continuous draw" if domestic and ratio is not None and ratio > 0.5 else
                "Continuous bulk draw (expected)" if not domestic and ratio is not None and ratio > 0.5 else "Normal")
        vals = sorted((day, v["m3"]) for day, v in sup[x["code"]].items() if v["m3"] is not None)
        n_anom = 0
        if len(vals) >= 5:
            med = statistics.median(v for _, v in vals)
            mad = statistics.median(abs(v - med) for _, v in vals) or (med * 0.05) or 1.0
            for day, v in vals:
                z = 0.6745 * (v - med) / mad
                if abs(z) > 3.5:
                    n_anom += 1
                    anomalies.append({"point": x["name"], "day": _fmt_day(day), "m3": _r(v), "usual": _r(med),
                                      "dev": pct(v - med, med), "kind": "Unusually high" if z > 0 else "Unusually low",
                                      "hint": "Check for a burst or unauthorised draw" if z > 0 else
                                      "Check for supply interruption or meter fault"})
        rows.append({"point": x["name"], "class": SUPPLY_CLASS.get(x["site_type"], "Other"),
                     "night": _r(m["night"], 1) if m and m["night"] is not None else None,
                     "avg": _r(m["allday"], 1) if m else None, "ratio": _r(ratio * 100, 0) if ratio is not None else None,
                     "days": len(vals), "anom": n_anom, "flag": flag})
    suspect = sum(1 for r in rows if r["flag"].startswith("Possible"))
    return {"kpis": [kpi("Possible leakage", suspect, f"of {len(rows)} points", None, "bad" if suspect else "good"),
                     kpi("Abnormal days", len(anomalies), None, None, "warn" if anomalies else "good"),
                     kpi("Points with night-flow data", sum(1 for r in rows if r["night"] is not None))],
            "chart": chart("bar", "point", [("ratio", "Night flow as % of daily average")],
                           [r for r in rows if r["ratio"] is not None], "%", "Minimum night flow ratio"),
            "tables": [table("Night flow and consumption pattern", [
                col("point", "Supply point"), col("class", "Type"), col("night", "Night flow 01-04 h", "m³/h", True),
                col("avg", "Average flow", "m³/h", True), col("ratio", "Night ÷ average", "%", True),
                col("days", "Days of data", num=True), col("anom", "Abnormal days", num=True),
                col("flag", "Assessment")], rows),
                       table("Abnormal consumption days", [col("point", "Supply point"), col("day", "Day"),
                                                           col("m3", "Delivered", "m³", True),
                                                           col("usual", "Usual (median)", "m³", True),
                                                           col("dev", "Deviation", "%", True), col("kind", "Pattern"),
                                                           col("hint", "What to check")], anomalies,
                             None if anomalies else "No abnormal day found.")],
            "notes": ["Minimum night flow: between 01:00 and 04:00 IST demand is lowest, so a village line still "
                      "drawing more than half its average flow suggests leakage or continuous draw. Bulk and industrial "
                      "meters draw around the clock by design.",
                      "Abnormal days: robust z-score of daily delivery against the period median (|z| > 3.5, MAD based)."]}


@report(114, 14, "Agentic AI Root Cause & Recommended Action Report",
        "Present suspected causes, supporting evidence and recommended actions", clock="now")
def r_agentic(d: Data, p: dict) -> dict:
    users = _users(d)
    runs = d.conn.execute(
        """select r.id, r.agent, r.actor, r.model, r.status, r.error, r.output, r.created_at, r.duration_ms, i.ref,
                  sg.status sg_status, sg.decided_by, sg.decision_note
           from wg.agent_run r left join wg.incident i on i.id = r.incident_id
           left join wg.agent_suggestion sg on sg.run_id = r.id
           where r.created_at >= %s and r.created_at < %s order by r.created_at""", (d.t0, d.t1)).fetchall()
    rows, causes, actions = [], [], []
    for r in runs:
        out = _output(r["output"])
        summary = out.get("summary") or out.get("english") or ""
        summary = " ".join(re.sub(r"[#*`]+", "", str(summary)).split())   # the model writes markdown
        pc = out.get("probable_causes") or []
        wo = out.get("suggested_work_orders") or []
        rows.append({"when": _ist(r["created_at"]), "agent": r["agent"].title(), "incident": r["ref"],
                     "by": _who(users, r["actor"]), "status": "Completed" if r["status"] == "ok" else "Failed",
                     "summary": _short(summary, 300) or _short(r["error"], 160), "causes": len(pc), "actions": len(wo),
                     "decision": (r["sg_status"] or "").title() or ("Not reviewed" if pc or wo else ""),
                     "decided": _who(users, r["decided_by"]), "model": r["model"]})
        for c in pc:
            causes.append({"incident": r["ref"], "cause": c.get("cause"), "likelihood": (c.get("likelihood") or "").title(),
                           "evidence": "; ".join(c.get("evidence") or [])[:400]})
        for w in wo:
            actions.append({"incident": r["ref"], "task": w.get("task"), "why": w.get("why"),
                            "decision": (r["sg_status"] or "Not reviewed").title()})
        for g in out.get("groups") or []:
            if isinstance(g, dict) and (g.get("action") or g.get("recommendation")):
                actions.append({"incident": "Data quality triage", "task": g.get("action") or g.get("recommendation"),
                                "why": g.get("title") or g.get("cause"), "decision": "Advisory"})
    by_agent = defaultdict(int)
    for r in rows:
        by_agent[r["agent"]] += 1
    accepted = sum(1 for r in runs if r["sg_status"] == "accepted")
    return {"kpis": [kpi("AI runs", len(rows)), kpi("Completed", sum(1 for r in rows if r["status"] == "Completed")),
                     kpi("Recommendations", len(actions)),
                     kpi("Accepted by an engineer", accepted, None, None, "good" if accepted else "neutral")],
            "chart": chart("pie", "agent", [("n", "Runs")], [{"agent": k, "n": v} for k, v in by_agent.items()], None,
                           "AI runs by agent"),
            "tables": [table("AI analyses", [col("when", "Time (IST)"), col("agent", "Agent"), col("incident", "Incident"),
                                             col("by", "Requested by"), col("status", "Status"), col("summary", "Finding"),
                                             col("causes", "Causes", num=True), col("actions", "Actions", num=True),
                                             col("decision", "Engineer decision"), col("decided", "Decided by"),
                                             col("model", "Model")], rows, None if rows else "No AI runs in this period."),
                       table("Suspected causes and evidence", [col("incident", "Incident"), col("cause", "Suspected cause"),
                                                               col("likelihood", "Likelihood"),
                                                               col("evidence", "Supporting evidence")], causes),
                       table("Recommended actions", [col("incident", "For"), col("task", "Recommended action"),
                                                     col("why", "Reason"), col("decision", "Decision")], actions)],
            "notes": ["AI findings are recommendations: an engineer accepts or rejects them and nothing is actioned "
                      "automatically. Evidence quotes the readings and records the agent looked at."]}


# ================================================================================================ 15. Finance & governance

def _energy_by_station(d: Data) -> dict[str, dict[date, float]]:
    """Measured energy per station per day (kWh), by the operations-analytics rules."""
    out = {}
    for code, st in stations(d).items():
        by_day = {date.fromisoformat(x["day"]): x["energy_kwh"]["value"] for x in st["days"]
                  if x["energy_kwh"] and x["energy_kwh"]["value"] is not None}
        if by_day:
            out[code] = by_day
    return out


def _tariff():
    return FINANCE_INPUTS.get("tariff_inr_per_kwh")


@report(115, 15, "Scheme-wise & Village-wise CAPEX Report", "Calculate infrastructure implementation expenditure",
        status="needs_data", needs="Capital cost per asset (sanction / work-order values)", clock="now")
def r_capex(d: Data, p: dict) -> dict:
    sites = _sites_geo(d)
    by_type = defaultdict(lambda: [0, 0])
    for s in sites:
        by_type[s["site_type"].replace("_", " ").title()][0] += 1
        by_type[s["site_type"].replace("_", " ").title()][1] += s["devices"]
    capex = FINANCE_INPUTS.get("capex_inr") or {}
    rows = [{"item": k, "qty": v[0], "devices": v[1], "cost": capex.get(k, NOT_RECORDED)} for k, v in sorted(by_type.items())]
    rows.append({"item": "Pump sets (monitored)", "qty": len(_pumps(d)), "devices": None,
                 "cost": capex.get("Pump sets", NOT_RECORDED)})
    known = [v for v in capex.values() if isinstance(v, (int, float))]
    return {"kpis": [kpi("Assets", len(sites)), kpi("Telemetry devices", sum(s["devices"] for s in sites)),
                     kpi("CAPEX recorded", total(known), "₹", None if known else "not recorded", "warn")],
            "chart": None,
            "tables": [table("Infrastructure and capital cost by asset type", [
                col("item", "Asset type"), col("qty", "Quantity", num=True), col("devices", "Telemetry devices", num=True),
                col("cost", "Capital cost", "₹")], rows)],
            "notes": ["Quantities are from the asset register. Capital costs (sanctioned estimates, work orders, "
                      "completion bills) per scheme and village are not recorded in WaterGrid yet."]}


@report(116, 15, "Annual Operations & Maintenance Cost Report", "Track recurring operational expenditure",
        period="monthly", status="partial", needs="Electricity tariff and non-energy O&M costs (manpower, chemicals, repairs)")
def r_om(d: Data, p: dict) -> dict:
    energy = _energy_by_station(d)
    names = d.site_names()
    months = sorted({(x.year, x.month) for x in d.days})
    label = lambda ym: date(ym[0], ym[1], 1).strftime("%b %Y")  # noqa: E731
    tariff = _tariff()
    rows = []
    for site, by_day in energy.items():
        r = {"station": names.get(site, site)}
        for ym in months:
            r[f"m{ym[0]}{ym[1]:02d}"] = total(v for day, v in by_day.items() if (day.year, day.month) == ym)
        r["kwh"] = total(by_day.values())
        r["cost"] = _r(r["kwh"] * tariff) if tariff and r["kwh"] else NOT_RECORDED
        r["days"] = len(by_day)
        rows.append(r)
    rows.sort(key=lambda r: -(r["kwh"] or 0))
    kwh = total(r["kwh"] for r in rows)
    om = FINANCE_INPUTS.get("om_annual_inr") or {}
    heads = [{"head": "Electricity (pumping)", "basis": "Measured energy × tariff", "qty": kwh, "unit": "kWh",
              "cost": _r(kwh * tariff) if tariff and kwh else NOT_RECORDED}]
    for h in ("Manpower (operators, helpers)", "Chemicals (alum, chlorine)", "Repairs & spares", "Telemetry / AMC",
              "Other"):
        heads.append({"head": h, "basis": "Expenditure records", "qty": None, "unit": "",
                      "cost": om.get(h, NOT_RECORDED)})
    cols = [col("station", "Station")] + [col(f"m{ym[0]}{ym[1]:02d}", label(ym), "kWh", True) for ym in months] + \
           [col("kwh", "Total", "kWh", True), col("days", "Days metered", num=True), col("cost", "Energy cost", "₹")]
    return {"kpis": [kpi("Pumping energy", kwh, "kWh", f"{len(rows)} metered stations"),
                     kpi("Energy cost", _r(kwh * tariff) if tariff and kwh else None, "₹",
                         None if tariff else "tariff not recorded", "neutral" if tariff else "warn"),
                     kpi("Other O&M heads recorded", sum(1 for v in om.values() if v is not None), "of 5", None, "warn")],
            "chart": chart("bar", "station", [("kwh", "Energy (kWh)")], rows, "kWh", "Pumping energy by station"),
            "tables": [table("Pumping energy by station and month", cols, rows),
                       table("O&M cost heads", [col("head", "Cost head"), col("basis", "Basis"),
                                                col("qty", "Quantity", num=True), col("unit", "Unit"),
                                                col("cost", "Cost", "₹")], heads)],
            "notes": ["Energy is the sum of each station's daily kWh counters (station meter where fitted, otherwise "
                      "the motor meters). Months with few metered days are partial.",
                      "Record the electricity tariff and the non-energy O&M expenditure to complete the cost figures."]}


@report(117, 15, "Cost of Water Supply per Kilolitre Report", "Calculate unit cost of water delivery", status="partial",
        needs="Electricity tariff and annual O&M expenditure")
def r_cost_kl(d: Data, p: dict) -> dict:
    tariff = _tariff()
    rows, kwh_all, m3_all, implausible = [], 0.0, 0.0, 0
    for code, st in stations(d).items():
        kwh = m3 = 0.0
        both = 0
        kwh_any = total(x["energy_kwh"]["value"] for x in st["days"] if x["energy_kwh"])
        for x in st["days"]:
            e, v = x["energy_kwh"], x["volume_m3"]
            if e and v and e["value"] and v["value"] and min(e["coverage"], v["coverage"]) >= 0.8:
                if not SPEC_PLAUSIBLE[0] <= e["value"] / v["value"] <= SPEC_PLAUSIBLE[1]:
                    implausible += 1   # meter fault or mismatched meters: not a real pumping figure
                    continue
                kwh, m3, both = kwh + e["value"], m3 + v["value"], both + 1
        if not kwh_any and not both:
            continue
        spec = kwh / m3 if both and m3 else None
        if spec is not None:
            kwh_all, m3_all = kwh_all + kwh, m3_all + m3
        rows.append({"station": st["site_name"], "kwh": kwh_any, "m3": _r(m3) if both else None, "days": both,
                     "spec": _r(spec, 3), "cost": _r(spec * tariff, 2) if spec and tariff else NOT_RECORDED,
                     "note": "" if both else ("No volume meter at this station" if not st["volume_source"]
                                              else "No day with both energy and volume readings")})
    rows.sort(key=lambda r: -(r["kwh"] or 0))
    spec_all = kwh_all / m3_all if m3_all else None
    return {"kpis": [kpi("Energy per kL pumped", _r(spec_all, 3), "kWh/kL",
                         "stations with both energy and volume metered"),
                     kpi("Water pumped (metered stations)", _r(m3_all), "kL"),
                     kpi("Pumping energy (all metered stations)", total(r["kwh"] for r in rows), "kWh"),
                     kpi("Energy cost per kL", _r(spec_all * tariff, 2) if spec_all and tariff else None, "₹/kL",
                         None if tariff else "tariff not recorded", "neutral" if tariff else "warn")],
            "chart": chart("bar", "station", [("spec", "kWh per kL")], [r for r in rows if r["spec"]], "kWh/kL",
                           "Specific energy by station"),
            "tables": [table("Energy per kilolitre by station", [
                col("station", "Station"), col("kwh", "Energy", "kWh", True), col("m3", "Water pumped", "kL", True),
                col("days", "Days with both", num=True), col("spec", "Energy per kL", "kWh/kL", True),
                col("cost", "Energy cost per kL", "₹/kL"), col("note", "Note")], rows)],
            "notes": ["1 kL = 1 m³. Energy and volume are computed as on the Operations page; a day counts only when "
                      "both readings cover at least 80 % of it.",
                      f"Days outside {SPEC_PLAUSIBLE[0]}-{SPEC_PLAUSIBLE[1]} kWh per kL are treated as meter faults "
                      f"and left out ({implausible} station-day(s) in this period).",
                      "The intake and WTP energy meters have no real readings yet, so the scheme-wide cost per kL "
                      "cannot be measured. The full cost also needs manpower, chemicals, repairs and the tariff."]}


@report(118, 15, "Hardware Procurement & Vendor Performance Report", "Track equipment purchases and supplier performance",
        status="partial", needs="Purchase orders, delivery and installation dates, unit costs", clock="now")
def r_vendor(d: Data, p: dict) -> dict:
    devs = d.conn.execute(
        """select dv.code, dv.name, dv.vendor, dv.vendor_device_type type, dv.status, s.name site,
                  (select count(*) from wg.tag t where t.device_id = dv.id) tags,
                  (select avg(q.completeness) from wg.tag_quality_summary q join wg.tag t on t.id = q.tag_id
                   where t.device_id = dv.id) completeness,
                  (select max(tl.ts) from wg.tag_latest tl join wg.tag t on t.id = tl.tag_id where t.device_id = dv.id
                   and tl.quality & %s = 0) last,
                  (select count(*) from wg.quality_issue q where q.status <> 'resolved' and (q.device_id = dv.id or
                   q.tag_id in (select id from wg.tag where device_id = dv.id))) issues,
                  (select max(valid_to) from wg.calibration c where c.device_id = dv.id) cal
           from wg.device dv left join wg.site s on s.id = dv.site_id where dv.merged_into is null
           order by dv.vendor, dv.vendor_device_type, dv.code""", (d.bad,)).fetchall()
    rows, groups = [], defaultdict(list)
    for x in devs:
        reporting = x["last"] is not None and (d.data_end - x["last"]).total_seconds() <= 86400
        rows.append({"device": x["code"], "name": x["name"], "site": x["site"], "vendor": (x["vendor"] or "").title(),
                     "type": x["type"], "status": x["status"].replace("_", " "), "tags": x["tags"],
                     "comp": _r(float(x["completeness"]), 1) if x["completeness"] is not None else None,
                     "last": _ist(x["last"]) or "Never", "rep": "Yes" if reporting else "No", "issues": x["issues"],
                     "cal": _fmt_day(x["cal"]) if x["cal"] else NOT_RECORDED, "po": NOT_RECORDED})
        groups[((x["vendor"] or "").title(), x["type"])].append(rows[-1])
    summary = [{"vendor": v, "type": t, "n": len(g), "rep": sum(1 for r in g if r["rep"] == "Yes"),
                "comp": _r(_avg(r["comp"] for r in g), 1), "issues": sum(r["issues"] for r in g),
                "cal": sum(1 for r in g if r["cal"] != NOT_RECORDED)} for (v, t), g in sorted(groups.items())]
    return {"kpis": [kpi("Devices", len(rows)), kpi("Reporting (last 24 h of data)", sum(1 for r in rows if r["rep"] == "Yes"),
                                                    f"of {len(rows)}"),
                     kpi("Average data completeness", _r(_avg(r["comp"] for r in rows), 1), "%"),
                     kpi("Open data issues", sum(r["issues"] for r in rows), None, None, "warn")],
            "chart": chart("bar", "type", [("comp", "Data completeness (%)")], summary, "%",
                           "Data completeness by device type"),
            "tables": [table("Vendor performance by device type", [
                col("vendor", "Vendor"), col("type", "Device type"), col("n", "Devices", num=True),
                col("rep", "Reporting", num=True), col("comp", "Avg completeness", "%", True),
                col("issues", "Open data issues", num=True), col("cal", "With calibration record", num=True)], summary),
                       table("Devices", [col("device", "Device"), col("name", "Name"), col("site", "Site"),
                                         col("vendor", "Vendor"), col("type", "Type"), col("status", "Status"),
                                         col("tags", "Signals", num=True), col("comp", "Completeness", "%", True),
                                         col("last", "Last good reading (IST)"), col("rep", "Reporting"),
                                         col("issues", "Open issues", num=True), col("cal", "Calibration valid to"),
                                         col("po", "Purchase order / cost")], rows)],
            "notes": ["Vendor performance is measured from delivered data: completeness (share of expected samples "
                      "received), devices reporting and open data-quality issues.",
                      "Purchase orders, delivery dates and unit costs are not recorded yet."]}


@report(119, 15, "Five-Year Total Cost of Ownership & ROI Report", "Evaluate lifecycle costs and verified financial benefits",
        status="needs_data", needs="CAPEX, annual O&M costs, tariff and verified benefits (energy, NRW, manpower savings)")
def r_tco(d: Data, p: dict) -> dict:
    energy = _energy_by_station(d)
    daily = defaultdict(float)
    for by_day in energy.values():
        for day, v in by_day.items():
            daily[day] += v
    per_day = _avg(daily.values())
    annual_kwh = per_day * 365 if per_day else None
    tariff = _tariff()
    capex = FINANCE_INPUTS.get("capex_inr") or {}
    om = FINANCE_INPUTS.get("om_annual_inr") or {}
    capex_total = total(v for v in capex.values() if isinstance(v, (int, float)))
    om_total = total(v for v in om.values() if isinstance(v, (int, float)))
    energy_cost = annual_kwh * tariff if annual_kwh and tariff else None
    rows = [
        {"head": "Capital expenditure", "basis": "Sanction / work orders", "y1": capex_total, "annual": None},
        {"head": "Pumping energy", "basis": f"Measured {_r(per_day) if per_day else '–'} kWh/day × 365"
                                           f"{' × tariff' if tariff else ' (tariff not recorded)'}",
         "y1": _r(energy_cost), "annual": _r(energy_cost)},
        {"head": "Other O&M", "basis": "Expenditure records", "y1": om_total, "annual": om_total},
        {"head": "Benefits: energy savings", "basis": "Verified against a baseline", "y1": None, "annual": None},
        {"head": "Benefits: water loss (NRW) reduction", "basis": "Verified bulk balance", "y1": None, "annual": None},
        {"head": "Benefits: manpower / travel savings", "basis": "Verified records", "y1": None, "annual": None},
    ]
    for r in rows:
        r["y5"] = (r["y1"] or 0) + 4 * (r["annual"] or 0) if r["y1"] is not None or r["annual"] is not None else None
        for k in ("y1", "annual", "y5"):
            if r[k] is None:
                r[k] = NOT_RECORDED
    return {"kpis": [kpi("Annualised pumping energy", _r(annual_kwh), "kWh/yr",
                         f"from {len(daily)} metered day(s)", "neutral" if annual_kwh else "warn"),
                     kpi("5-year TCO", None, "₹", "needs CAPEX, O&M and tariff", "warn"),
                     kpi("ROI", None, "%", "needs verified benefits", "warn")],
            "chart": None,
            "tables": [table("Five-year cost and benefit (₹)", [col("head", "Item"), col("basis", "Basis"),
                                                               col("y1", "Year 1", "₹"), col("annual", "Years 2-5, per year", "₹"),
                                                               col("y5", "5-year total", "₹")], rows)],
            "notes": ["Only the energy quantity is measured today. TCO and ROI are calculated once capital and O&M "
                      "costs, the tariff and verified benefits are recorded; benefits count only after verification "
                      "against a measured baseline."]}


@report(120, 15, "Government Compliance, Security & Audit Report",
        "Track approvals, access controls, audit findings and compliance evidence", clock="now")
def r_compliance(d: Data, p: dict) -> dict:
    as_of = _as_of(d)
    users = d.conn.execute(
        """select u.role, count(*) n, count(*) filter (where u.active) active,
                  count(*) filter (where u.locked_until > now()) locked,
                  count(*) filter (where u.must_change_password) must_change,
                  count(*) filter (where u.last_login_at >= %s) recent
           from wg.app_user u group by 1""", (d.t0,)).fetchall()
    perms = {r["role"]: r["p"] for r in d.conn.execute(
        "select role, count(*) p from wg.role_permission group by 1").fetchall()}
    roles = {r["code"]: r for r in d.conn.execute("select code, name, rank from wg.app_role").fetchall()}
    access = sorted(({"role": roles.get(u["role"], {}).get("name", u["role"]), "users": u["n"], "active": u["active"],
                      "recent": u["recent"], "locked": u["locked"], "must": u["must_change"],
                      "perms": perms.get(u["role"], 0)} for u in users), key=lambda r: -r["perms"])
    audit = d.conn.execute(
        """select action, entity, count(*) n, count(distinct actor) actors, max(at) last from wg.audit_log
           where at >= %s and at < %s group by 1, 2 order by 3 desc""", (d.t0, d.t1)).fetchall()
    a_rows = [{"action": a["action"].replace("_", " "), "entity": a["entity"].replace("_", " "), "n": a["n"],
               "actors": a["actors"], "last": _ist(a["last"])} for a in audit]
    count = lambda act: sum(a["n"] for a in audit if a["action"] == act)  # noqa: E731
    sessions = d.conn.execute(
        "select count(*) n from wg.app_session where expires_at > now() and revoked_at is null").fetchone()["n"]
    calc = d.conn.execute("select count(*) n, count(*) filter (where approved_by is null) pending from wg.calculation").fetchone()
    today = as_of.astimezone(IST).date()
    cal = d.conn.execute(
        """select count(*) n, count(*) filter (where valid_to < %s) expired, count(*) filter (where state = 'pending') pending
           from wg.calibration""", (today,)).fetchone()
    devices = d.conn.execute("select count(*) n from wg.device where merged_into is null").fetchone()["n"]
    inc = d.conn.execute(
        """select count(*) filter (where status = 'closed') closed,
                  count(*) filter (where status = 'closed' and approved_by is not null) approved
           from wg.incident where created_at >= %s and created_at < %s""", (d.t0, d.t1)).fetchone()
    lineage = d.conn.execute(
        """select count(*) n, count(*) filter (where b.file_sha256 is not null) with_hash
           from wg.import_batch b where b.started_at >= %s and b.started_at < %s""", (d.t0, d.t1)).fetchone()
    retention = d.conn.execute("select dataset, keep_days, description from wg.retention_policy order by dataset").fetchall()
    checks = [
        ("Role-based access", f"{len(roles)} roles; permissions checked on every write", "Compliant"),
        ("Accounts locked after failed logins", f"{count('login_failed')} failed login(s) in period; "
                                                f"{sum(u['locked'] for u in users)} account(s) locked now", "Compliant"),
        ("Audit trail of user actions", f"{sum(a['n'] for a in audit)} event(s) in period; kept forever", "Compliant"),
        ("Incident closures approved", f"{inc['approved']} of {inc['closed']} closed incident(s) approved",
         "Not applicable" if not inc["closed"] else "Compliant" if inc["approved"] == inc["closed"] else "Gap"),
        ("Calculation methods approved", f"{calc['pending']} of {calc['n']} awaiting approval",
         "Gap" if calc["pending"] else "Compliant"),
        ("Meter calibration certificates", f"{cal['n']} certificate(s) for {devices} devices; {cal['expired']} expired, "
                                           f"{cal['pending']} pending verification",
         "Gap" if cal["expired"] or cal["pending"] or cal["n"] < devices else "Compliant"),
        ("Data lineage (source files hashed)", f"{lineage['with_hash']} of {lineage['n']} import(s) in period with SHA-256 "
                                               "evidence", "Not applicable" if not lineage["n"] else
         "Compliant" if lineage["n"] == lineage["with_hash"] else "Gap"),
        ("Multi-factor authentication", "Not enabled", "Gap"),
    ]
    c_rows = [{"control": c, "evidence": e, "status": s} for c, e, s in checks]
    gaps = sum(1 for r in c_rows if r["status"] == "Gap")
    applicable = sum(1 for r in c_rows if r["status"] != "Not applicable")
    return {"kpis": [kpi("Controls compliant", applicable - gaps, f"of {applicable} applicable", None,
                         "good" if not gaps else "warn"),
                     kpi("Audit events", sum(a["n"] for a in audit)),
                     kpi("Failed logins", count("login_failed"), None, None, "warn" if count("login_failed") else "good"),
                     kpi("Active sessions", sessions)],
            "chart": chart("bar", "action", [("n", "Events")], a_rows[:12], None, "Audit events by action"),
            "tables": [table("Compliance checklist", [col("control", "Control"), col("evidence", "Evidence"),
                                                      col("status", "Status")], c_rows),
                       table("Access control by role", [col("role", "Role"), col("users", "Users", num=True),
                                                        col("active", "Active", num=True),
                                                        col("recent", "Signed in during period", num=True),
                                                        col("locked", "Locked now", num=True),
                                                        col("must", "Must change password", num=True),
                                                        col("perms", "Permissions", num=True)], access),
                       table("Audit trail summary", [col("action", "Action"), col("entity", "On"),
                                                     col("n", "Events", num=True), col("actors", "Users", num=True),
                                                     col("last", "Last (IST)")], a_rows,
                             None if a_rows else "No audit events in this period."),
                       table("Data retention policy", [col("dataset", "Dataset"), col("keep", "Kept for"),
                                                       col("desc", "Policy")],
                             [{"dataset": r["dataset"], "keep": f"{r['keep_days'] // 365} years" if r["keep_days"] else "Forever",
                               "desc": r["description"]} for r in retention])],
            "notes": ["Counts come from the audit log, user and session tables, approvals on incidents and calculation "
                      "methods, the calibration register and the import lineage. No personal contact details are "
                      "included.", f"Status as at {_ist(as_of)} IST."]}



# ================================================================================================ 4. Water treatment plant
from .report_library import (BIS_PH, BIS_TURBIDITY_ACCEPTABLE, INSTRUMENT_COLS, REFERENCE_COLS, WTP_DESIGN_M3_PER_DAY,  # noqa: E402
                             METER_TOLERANCE_PCT, _level_daily, chlorine_verdict, exception, exceptions_table,
                             expected_days, instrument_rows, open_tickets, quality_daily, wtp_production, wtp_receipt)

WTP = "WTP-BALAPPAKONA"


@report(25, 4, "WTP Daily Production Report", "Daily treated water production, utilisation and treatment quality")
def r_wtp_daily(d: Data, p: dict) -> dict:
    exp = expected_days(d)
    prod, rec = wtp_production(d), wtp_receipt(d)
    sump = _level_daily(d, WTP, "CWPH_SUMP_LEVEL")
    st_days = {date.fromisoformat(x["day"]): x for x in stations(d).get(WTP, {"days": []})["days"]}
    q = {k: quality_daily(d, dev, code) for k, dev, code in (
        ("raw_ph", "DEV-MA262FM_AM1", "PH"), ("raw_tu", "DEV-MA262FM_AM1", "TURBIDITY"),
        ("tr_ph", "DEV-MA262FM_D1", "PH"), ("tr_tu", "DEV-MA262FM_D1", "TURBIDITY"), ("cl", "DEV-MA262FM_D1", "CHLORINE"))}
    inst = instrument_rows(d, [("WTP outlet flow meter (FM1)", WTP, "FM1_FLOW_RATE", "FM1_TOTALIZER"),
                               ("Clear water sump level", WTP, "CWPH_SUMP_LEVEL", None),
                               ("Backwash tank level", WTP, "BACKWASH_LEVEL", None)])
    outlet_demo = inst[0]["status"] == "Demonstration" if inst else False
    rows = []
    for day in d.days:
        x = st_days.get(day)
        # every figure is rounded once, here; totals are sums of the rounded figures, so they match the table
        tp = _r(prod.get(day), 0)
        rw = _r(rec[day]["m3"], 0) if day in rec else None
        hrs = _r(total(pr["hours"] for pr in x["pumps"]), 1) if x and x["pumps"] else None
        kwh = _r(x["energy_kwh"]["value"], 0) if x and x["energy_kwh"] else None
        cl = q["cl"].get(day)
        cl_status = None
        if cl:
            v, _, _ = chlorine_verdict({day: cl})
            cl_status = "Unverified" if v == "Unverified" else f"{v} % ≥ 0.2" if isinstance(v, float) else v
        if day not in exp:
            cls = "No data (after data cut-off)"
        elif tp is None:
            cls = "No data"
        elif d.used_sample and outlet_demo:
            cls = "Demonstration"
        elif tp == 0:
            cls = "Measured zero"
        else:
            cls = "Valid readings"
        rows.append({
            "day": _fmt_day(day), "raw": "Zero recorded" if rw == 0 else rw, "treated": tp,
            "util": pct(tp, WTP_DESIGN_M3_PER_DAY) if tp is not None else None,
            "recovery": pct(tp, rw) if tp is not None and rw else None,
            "hours": hrs, "kwh": kwh, "spec": _r(kwh / tp, 3) if kwh and tp else None,
            "sump": _r(sump[day]["mean"], 2) if day in sump else None,
            "raw_ph": _r(q["raw_ph"][day]["mean"], 2) if day in q["raw_ph"] else None,
            "raw_tu": _r(q["raw_tu"][day]["mean"], 2) if day in q["raw_tu"] else None,
            "tr_ph": _r(q["tr_ph"][day]["mean"], 2) if day in q["tr_ph"] else None,
            "tr_tu": _r(q["tr_tu"][day]["mean"], 2) if day in q["tr_tu"] else None,
            "cl": cl_status or "No data", "class": cls})
    tvals = [r["treated"] for r in rows if isinstance(r["treated"], (int, float))]
    rvals = [r["raw"] for r in rows if isinstance(r["raw"], (int, float))]
    days_real = sum(1 for r in rows if r["class"] in ("Valid readings", "Measured zero"))
    tot_tp = total(tvals)
    avg = tot_tp / len(tvals) if tvals else None
    cl_all, cl_hint, cl_tone = chlorine_verdict(q["cl"])
    ph_n = sum(r["n"] for r in q["tr_ph"].values())
    ph_out = sum(r.get("outside") or 0 for r in q["tr_ph"].values())
    tu_n = sum(r["n"] for r in q["tr_tu"].values())
    tu_out = sum(r.get("outside") or 0 for r in q["tr_tu"].values())
    ref = [
        {"item": "WTP name and ID", "value": f"Balappakona WTP ({WTP})", "source": "site register"},
        {"item": "Plant design capacity", "value": "37 MLD (37,000 m³/day)", "source": "scheme design"},
        {"item": "Treatment process", "value": NOT_RECORDED, "source": "plant records"},
        {"item": "Planned production / dispatch target", "value": NOT_RECORDED, "source": "daily operating plan"},
        {"item": "Backwash and process-loss volume", "value": "Not metered",
         "source": "backwash tank level is monitored, backwash volume is not"},
        {"item": "Chemical consumption (alum, chlorine, lime)", "value": NOT_RECORDED, "source": "plant log book"},
        {"item": "Laboratory test results", "value": NOT_RECORDED, "source": "district water-testing laboratory"},
        {"item": "Operator / shift in-charge", "value": NOT_RECORDED, "source": "shift register"},
        {"item": "Meter tolerance used for balances", "value": f"{METER_TOLERANCE_PCT:g} % (provisional)",
         "source": "to be approved by engineering"},
    ]
    tickets = open_tickets(d)
    excs = []
    if not tvals:
        excs.append(exception("Critical", "No real production readings", "WTP outlet flow meter",
                              f"0 of {len(exp)} day(s) with valid treated-water readings" +
                              ("; only demonstration readings exist" if outlet_demo else ""),
                              "Integrate the real WTP outlet meter from Mirrant; do not publish production until then",
                              "WTP in-charge / Mirrant integration", tickets.get(WTP)))
    if rvals and max(rvals) == 0 or any(r["raw"] == "Zero recorded" for r in rows):
        excs.append(exception("High", "Suspected meter or data anomaly - verification pending", "WTP raw water inlet meters",
                              "Inlet meters read zero", "Check whether the zero is real, a meter fault, mapping or absent data",
                              "Instrumentation engineer", tickets.get(WTP)))
    if cl_all in ("Unverified", "No data"):
        excs.append(exception("Critical", "Treated water chlorine unverified", "Clear-water analyser", cl_hint,
                              "Field-test residual chlorine; recalibrate or replace the analyser", "Chemist / WTP in-charge",
                              tickets.get(WTP)))
    if tu_out:
        excs.append(exception("High", "Treated turbidity above 1 NTU", "Clear-water analyser",
                              f"{tu_out} of {tu_n} readings above 1 NTU", "Check filters and coagulation; confirm by lab test",
                              "WTP in-charge"))
    for r in rows:
        if isinstance(r["util"], float) and r["util"] > 100:
            excs.append(exception("Medium", "Production above design capacity", r["day"], f"{r['util']} % of 37 MLD",
                                  "Verify the outlet meter and operating hours", "WTP in-charge"))
    return {"kpis": [kpi("Treated water produced", tot_tp if tvals else "No real data", "m³" if tvals else None,
                         f"{len(tvals)} of {len(exp)} day(s) with readings", "neutral" if tvals else "bad"),
                     kpi("Average per day", _r(avg, 0), "m³", f"{avg / 1000:.1f} MLD" if avg else None),
                     kpi("Capacity utilisation", pct(avg, WTP_DESIGN_M3_PER_DAY), "%", "of 37 MLD plant design capacity"),
                     kpi("Days with real data", f"{days_real} / {len(exp)}", None,
                         "demonstration readings excluded" if not d.include_sample else "sample readings included",
                         "good" if days_real == len(exp) else "warn"),
                     kpi("Treated pH within 6.5-8.5", pct(ph_n - ph_out, ph_n), "%", f"{ph_n:,} readings"),
                     kpi("Treated turbidity ≤ 1 NTU", pct(tu_n - tu_out, tu_n), "%", f"{tu_n:,} readings"),
                     kpi("Residual chlorine compliance", cl_all, "%" if isinstance(cl_all, float) else None, cl_hint, cl_tone)],
            "chart": chart("bar", "day", [("treated", "Treated water produced")],
                           [{"day": r["day"], "treated": r["treated"]} for r in rows], "m³", "Treated water produced per day"),
            "tables": [table("Daily production", [
                col("day", "Day"), col("raw", "Raw water received", "m³", True), col("treated", "Treated produced", "m³", True),
                col("util", "Utilisation", "%", True), col("recovery", "Recovery", "%", True),
                col("hours", "Clear-water pump hours", "h", True), col("kwh", "Energy", "kWh", True),
                col("spec", "Specific energy", "kWh/m³", True), col("sump", "Clear-water sump avg", "m", True),
                col("raw_ph", "Raw pH", num=True), col("raw_tu", "Raw turbidity", "NTU", True),
                col("tr_ph", "Treated pH", num=True), col("tr_tu", "Treated turbidity", "NTU", True),
                col("cl", "Residual chlorine"), col("class", "Data status")],
                rows + [{"day": "Total", "raw": total(rvals), "treated": tot_tp, "class": ""}],
                "'–' means no valid reading, not zero. The total is the sum of the rounded daily figures shown."),
                       table("Meter and instrument status", INSTRUMENT_COLS, inst),
                       table("Plant reference data", REFERENCE_COLS, ref),
                       exceptions_table(excs)],
            "reliability": [{"item": "Days with real production readings", "value": f"{days_real} of {len(exp)}",
                             "status": "Complete" if days_real == len(exp) else "No data" if not days_real else "Partial data"}],
            "notes": ["Treated water produced is the highest daily reading of the WTP outlet meter's 'today volume' counter.",
                      "Capacity utilisation = treated water produced ÷ 37 MLD plant design capacity.",
                      "Recovery = treated produced ÷ raw received; shown only when both meters have real non-zero readings.",
                      f"Quality limits: pH {BIS_PH[0]}-{BIS_PH[1]}, turbidity ≤ {BIS_TURBIDITY_ACCEPTABLE} NTU, residual "
                      "chlorine ≥ 0.2 mg/L (IS 10500:2012). Online analyser values are not laboratory results."]}
