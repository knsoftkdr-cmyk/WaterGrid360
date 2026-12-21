from app.services.pump_signals import apply_pump_signals, signal_code


def row(device, code, value):
    return {"device_code": device, "tag_code": code, "value": value, "ts": f"{code}-time", "quality": 0}


def test_pump_state_comes_from_the_digital_input():
    assert [signal_code(f"P{n}_STATUS") for n in (1, 2, 4, 5)] == ["D45", "D46", "D48", None] and signal_code("P1_TRIP") is None
    rows = apply_pump_signals([row("PH", "P1_STATUS", 0), row("PH", "P2_STATUS", 0), row("PH", "D45", 1), row("PH", "D46", 0),
                               row("WTP", "P1_STATUS", 1), row("DEV-MA264FM_VM_N2", "P1_STATUS", 0)])
    by = {(r["device_code"], r["tag_code"]): r for r in rows}
    assert by["PH", "P1_STATUS"]["value"] == 1 and by["PH", "P1_STATUS"]["ts"] == "D45-time" and by["PH", "P1_STATUS"]["signal"] == "D45"
    assert by["PH", "P2_STATUS"]["value"] == 0
    assert by["WTP", "P1_STATUS"]["value"] == 1                              # no digital input: its own status is used
    assert by["DEV-MA264FM_VM_N2", "P1_STATUS"]["value"] is None             # unknown, not "stopped"
