"""Pressure and leakage correlation by fixed rules. A finding is always a suspicion: nothing here confirms a leak,
raises an alert or estimates a missing reading."""

from datetime import timedelta

from .network_graph import verified_links

PUMP_RULES = ("PUMP_TRIP", "POWER_NO_FLOW")
UNUSABLE = ("silent", "unreliable")
DEMAND_RISE = 1.25  # the day's volume this far above the site's usual day is a possible demand change


def nrw(boundaries: list[dict]) -> dict:
    """Non-revenue water needs verified input AND verified consumption. No billed-consumption record exists in the
    system, so it is never calculated; the reasons say what is missing."""
    b = next((x for x in boundaries if x["code"] == "DISTRIBUTION"), None)
    missing = ["No verified billed or authorised consumption records are stored."]
    if not b or not b.get("verified"):
        missing.append("The distribution boundary is not confirmed by engineering drawings.")
    if not b or b.get("outflow_complete") is False:
        missing.append("Not every outlet is metered (village supply from the reservoirs has no meter).")
    return {"available": False, "value_pct": None, "missing": missing}


def assess(site: str, name: str, signals: list[dict], linked: list[str], others: dict) -> dict:
    """signals: kind, text, device, trust. others: demand, pump, storage (text when seen, else None), calibrated
    (devices with a valid certificate), incidents."""
    usable = [s for s in signals if s["trust"] not in UNUSABLE]
    causes = [
        {"cause": "Sensor or meter fault", "seen": any(s["trust"] != "trusted" for s in signals),
         "detail": ", ".join(sorted({f"{s['device']} is {s['trust'].replace('_', ' ')}" for s in signals
                                     if s["trust"] != "trusted"})) or "Devices are trusted by the data quality checks"},
        {"cause": "Pump or power fault", "seen": bool(others["pump"]),
         "detail": others["pump"] or "No active pump or power alert here or upstream"},
        {"cause": "Change in demand", "seen": bool(others["demand"]),
         "detail": others["demand"] or "No large rise in the day's volume seen, or no volume meter to check"},
        {"cause": "Tank storage change", "seen": bool(others["storage"]),
         "detail": others["storage"] or "No tank level change to explain it, or no level sensor to check"},
    ]
    uncalibrated = sorted({s["device"] for s in signals if s["device"] not in others["calibrated"]})
    kinds = {s["kind"] for s in usable}
    other_seen = any(c["seen"] for c in causes)
    limits = []
    if uncalibrated:
        limits.append(f"No valid calibration certificate for {', '.join(uncalibrated)}: meter accuracy is unknown.")
    if len(kinds) < 2:
        limits.append("Only one kind of evidence: pressure and flow have not both confirmed the change.")
    if not linked:
        limits.append("No verified network connection is recorded for this site.")
    if not usable:
        issue, confidence, why = "Not enough reliable data", "none", "Every supporting device is silent or unreliable."
        action = "Repair or check the listed devices first, then review the readings again."
    elif other_seen:
        issue, confidence = "Unusual pressure or flow: another cause is possible", "low"
        why = "At least one other explanation is present, so leakage cannot be singled out."
        action = "Rule out the causes marked below, then inspect the line if the change continues."
    else:
        issue = "Suspected leakage (not confirmed)"
        confidence = "medium" if len(kinds) >= 2 else "low"
        why = ("Pressure and flow both changed and no other cause was seen." if len(kinds) >= 2
               else "A single kind of evidence changed.")
        action = f"Inspect the pipeline and valves at {name}" + (f" and towards {', '.join(linked)}" if linked else "") + "."
    return {"site": site, "name": name, "issue": issue, "confidence": confidence, "why": why, "action": action,
            "signals": signals, "causes": causes, "limitations": limits, "incidents": others["incidents"]}


def findings(tools, leakage: dict) -> dict:
    """Correlates the leakage and pressure checks already made by fixed rules."""
    from .report_library import CONSUMER_TYPES, Data, _bulk
    from .water_balance import WTP, compute

    conn, now = tools.conn, tools.data_now()
    pressure = tools.pressure_status()
    end = now.date() - timedelta(days=1)
    d = Data(conn, end - timedelta(days=13), end, False, now)
    boundaries = compute(d)["boundaries"]
    tags = {str(t["num"]): t for t in d.tags()}
    trust = {r["code"]: r["state"] for r in tools.data_quality_status()["devices"]}
    found: dict = {}

    def add(site, kind, text, device):
        found.setdefault(site, []).append({"kind": kind, "text": text, "device": device,
                                           "trust": trust.get(device, "not_checked")})

    for item in leakage["items"]:
        if item["state"] != "investigate":
            continue
        if item["check"] == "Night flow":
            meters = {t["device"] for t in d.tags() if t["site"] == item["code"] and t["code"] in ("HOURLY_VOLUME", "FLOW_RATE")}
            for device in sorted(meters):
                add(item["code"], "flow", f"{item['detail']} ({leakage['day']})", device)
        else:  # a water balance boundary: its meters are at the plant and intake
            for device in sorted({t["device"] for t in d.tags() if t["site"] == WTP and t["quantity"] in ("flow_rate", "volume")}):
                add(WTP, "flow", f"{item['name']}: {item['detail']}", device)
    for p in pressure["sensors"]:
        if p["state"] == "low" and p["id"] in tags:
            t = tags[p["id"]]
            add(t["site"], "pressure", f"Pressure {p['bar']} bar, usual {p['usual']} bar ({p['change_pct']}%) on {pressure['day']}",
                t["device"])

    links = verified_links(conn)  # (from site name, to site name)
    names = {t["site"]: t["site_name"] for t in d.tags()}
    codes = {n.lower(): c for c, n in names.items()}
    calibrated = {r["code"] for r in conn.execute(
        "select distinct v.code from wg.meter_certificate c join wg.device v on v.id = c.device_id"
        " where c.expiry_date >= %s", (end,)).fetchall()}
    points, daily = _bulk(d, CONSUMER_TYPES)
    out = []
    for site, signals in found.items():
        here = names.get(site, site).lower()
        upstream = {codes[a.lower()] for a, b in links if b.lower() == here and a.lower() in codes}
        linked = sorted({b for a, b in links if a.lower() == here})
        near = [site, *upstream]
        pump = conn.execute(
            "select r.name, s.name as site from wg.alert a join wg.alert_rule r on r.code = a.rule_code"
            " join wg.site s on s.id = a.site_id where a.status <> 'cleared' and a.rule_code = any(%s) and s.code = any(%s)",
            (list(PUMP_RULES), near)).fetchall()
        volumes = daily.get(site, {})
        earlier = sorted(v["m3"] for k, v in volumes.items() if k < end)
        demand = None
        if end in volumes and len(earlier) >= 4 and volumes[end]["m3"] > DEMAND_RISE * earlier[len(earlier) // 2]:
            demand = f"The day's volume was {volumes[end]['m3']:.0f} m3 against a usual {earlier[len(earlier) // 2]:.0f} m3"
        level = next((b for b in boundaries if b["code"] == "TREATMENT"), None) if site == WTP else None
        store = level and level["days"] and level["days"][-1].get("storage")
        moved = [f"{x['change_m']} m" for x in (store or {}).get("level_change_m", []) if abs(x["change_m"]) >= 0.2]
        incidents = conn.execute(
            "select i.ref, i.title, i.status, i.confirmed_cause from wg.incident i join wg.site s on s.id = i.site_id"
            " where s.code = %s and (i.status <> 'closed' or i.confirmed_cause is not null) order by i.updated_at desc"
            " limit 5", (site,)).fetchall()
        out.append(assess(site, names.get(site, site), signals, linked, {
            "pump": "; ".join(f"{r['name']} at {r['site']}" for r in pump) or None, "demand": demand,
            "storage": f"Plant tank level changed by {', '.join(moved)}" if moved else None,
            "calibrated": calibrated, "incidents": incidents}))
    villages: dict = {}
    for r in conn.execute("select s.code, f.villages from wg.network_feature f join wg.site s on s.id = f.site_id"
                          " where f.kind = 'service_area' and f.status = 'verified'").fetchall():
        villages.setdefault(r["code"], []).extend(r["villages"])
    for f in out:
        f["villages"] = sorted(set(villages.get(f["site"], [])))
    order = {"medium": 0, "low": 1, "none": 2}
    return {"findings": sorted(out, key=lambda f: order[f["confidence"]]), "nrw": nrw(boundaries)}
