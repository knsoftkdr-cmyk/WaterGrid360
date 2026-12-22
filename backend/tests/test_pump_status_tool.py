from datetime import datetime, timezone

from app.services.agent_tools import AgentTools

NOW = datetime(2026, 12, 19, 8, 0, tzinfo=timezone.utc)


def row(tag, value, device="DEV-X"):
    return {"name": "Yadiki", "device_code": device, "tag_code": tag, "value": value, "quality": 0, "ts": NOW}


class Conn:
    def execute(self, *a):
        return self

    def fetchall(self):
        return [row("D45", 1), row("P1_STATUS", 0), row("P2_STATUS", 0),
                row("P1_STATUS", 0, "DEV-MA264FM_VM_N2")]


def test_running_comes_from_the_digital_input():
    r = AgentTools(Conn()).pump_status()
    assert (r["running"], r["total"], len(r["state_unknown"])) == (1, 2, 1)
