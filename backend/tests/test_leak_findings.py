from app.services.leak_findings import assess, nrw

NONE = {"pump": None, "demand": None, "storage": None, "calibrated": {"D1", "D2"}, "incidents": []}


def signal(kind, device, trust="trusted"):
    return {"kind": kind, "text": "x", "device": device, "trust": trust}


def test_two_reliable_signals_give_suspicion_never_confirmation():
    f = assess("S", "Site", [signal("flow", "D1"), signal("pressure", "D2")], ["B"], NONE)
    assert (f["issue"], f["confidence"]) == ("Suspected leakage (not confirmed)", "medium")
    assert assess("S", "Site", [signal("flow", "D1")], [], NONE)["confidence"] == "low"


def test_alternatives_and_unreliable_sensors_lower_the_finding():
    pump = assess("S", "Site", [signal("pressure", "D2")], [], {**NONE, "pump": "Pump trip"})
    assert pump["confidence"] == "low" and "another cause" in pump["issue"]
    dead = assess("S", "Site", [signal("pressure", "D2", "silent")], [], NONE)
    assert (dead["issue"], dead["confidence"]) == ("Not enough reliable data", "none")


def test_non_revenue_water_is_not_invented():
    out = nrw([{"code": "DISTRIBUTION", "verified": False, "outflow_complete": False}])
    assert out["value_pct"] is None and len(out["missing"]) == 3
