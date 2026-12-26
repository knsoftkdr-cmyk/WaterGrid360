"""Emergency recommendations for an incident, from its severity and the assets it affects.

The actions come from fixed rules, so they are there at once and without an AI key. The AI agent may add advice on top
(services/agents.py, emergency_advice). Both only recommend: WaterGrid never operates equipment, and every action marked
equipment_control needs an authorised person's approval before anyone carries it out.
"""
from .escalation import is_equipment_control
from .network_graph import NOTE as NETWORK_UNCONFIRMED
from .network_graph import network

URGENT = ("critical", "high")


def affected_assets(conn, incident: dict) -> dict:
    """What the incident touches: site, device, its latest readings, open alerts, other incidents, places downstream."""
    ids = conn.execute("select id, site_id, device_id from wg.incident where id = %s", (incident["id"],)).fetchone()
    readings = []
    if ids["device_id"] or ids["site_id"]:
        readings = conn.execute(
            "select d.code as device, t.name as tag, t.unit, l.value, l.ts, (l.quality & 73) = 0 as reliable"
            " from wg.tag_latest l join wg.tag t on t.id = l.tag_id join wg.device d on d.id = t.device_id"
            " where case when %s::uuid is not null then d.id = %s else d.site_id = %s end"
            " order by d.code, t.name limit 30",
            (ids["device_id"], ids["device_id"], ids["site_id"])).fetchall()
    alerts = others = []
    if ids["site_id"]:
        alerts = conn.execute(
            "select a.severity, a.status, a.message, a.started_at from wg.alert a where a.site_id = %s"
            " and a.status <> 'cleared' order by a.started_at desc limit 10", (ids["site_id"],)).fetchall()
        others = conn.execute(
            "select ref, title, severity, status from wg.incident where site_id = %s and id <> %s and status <> 'closed'"
            " order by created_at desc limit 10", (ids["site_id"], ids["id"])).fetchall()
    downstream = network(incident["site_name"]).get("sends_water_to", []) if incident.get("site_name") else []
    return {"site": incident.get("site_name"), "device": incident.get("device_name") or incident.get("device_code"),
            "readings": readings, "open_alerts": alerts, "other_incidents": others, "downstream": downstream,
            "downstream_note": NETWORK_UNCONFIRMED if downstream else None}


def _action(text: str, why: str, priority: str = "soon", equipment: bool = False) -> dict:
    return {"action": text, "why": why, "priority": priority,
            "equipment_control": equipment or is_equipment_control(text)}


def playbook(incident: dict, assets: dict) -> list[dict]:
    """Fixed first actions by category, then by severity and what is affected."""
    urgent = incident["severity"] in URGENT
    first = "immediate" if urgent else "soon"
    where = assets["site"] or "the affected location"
    what = assets["device"] or "the affected equipment"
    by_category = {
        "water_quality": [
            _action(f"Take a manual sample at {where} and test it", "Confirms whether the reading is real before anything else is changed", first),
            _action(f"Check the analyser on {what} (probe, sample flow, calibration)", "A faulty sensor looks the same as a water problem", first),
            _action(f"If the sample confirms it, stop supply from {where} until the water is corrected", "Keeps suspect water away from consumers", first, True),
            _action("If the sample confirms it, adjust the chlorine dose or treatment at the plant", "Corrects the cause at source", "soon", True),
        ],
        "supply": [
            _action(f"Check the actual water level at {where}", "Confirms the level sensor", first),
            _action(f"Check that the inflow and the pumps feeding {where} are running", "Finds why the level is low", first),
            _action("Start the standby pump if the duty pump has failed", "Restores supply", "soon", True),
        ],
        "equipment": [
            _action(f"Go to {what} and check the trip indication, starter panel and power supply", "Find the cause before any restart", first),
            _action(f"Restart the pump on {what} only after the cause is cleared", "A restart into a fault can burn out the motor", "soon", True),
            _action("Change over to the standby pump if there is one", "Keeps water moving while the fault is fixed", first, True),
        ],
        "energy": [
            _action(f"Check the flow meter and its cable at {where}", "Power without flow is usually a meter fault", first),
            _action(f"Check valve positions at {where}", "A closed valve also gives power without flow", first),
        ],
        "data_quality": [
            _action(f"Check power and communication to {what}", "Missing or wrong data hides real problems", first),
            _action("Record manual readings until the data is good again", "Keeps the plant under watch", "soon"),
        ],
    }
    actions = by_category.get(incident["category"]) or [
        _action(f"Send a technician to {where} and record what is found", "The cause is not yet known", first)]
    if urgent:
        actions.insert(0, _action("Acknowledge the incident and name one person in charge; escalate manually if help is needed",
                                  f"{incident['severity'].capitalize()} severity has a short response time", "immediate"))
    if urgent and assets["downstream"]:
        actions.append(_action(f"Warn the operators downstream: {', '.join(assets['downstream'][:6])}",
                               "They may be affected (links not confirmed by field records)", "immediate"))
    if assets["other_incidents"]:
        refs = ", ".join(o["ref"] for o in assets["other_incidents"][:4])
        actions.append(_action(f"Compare with the other open incidents at this site: {refs}", "They may share one cause"))
    if any(not r["reliable"] for r in assets["readings"]):
        actions.append(_action("Do not rely on the readings marked unreliable; confirm them on site",
                               "Some latest readings failed the quality checks", first))
    return actions
