"""Maintenance Intelligence rules, API and optional AI advice."""
import json
from datetime import date, timedelta

from app.api.agents import get_llm
from app.services.maintenance_intelligence import assess

from .test_maintenance import BASE, ENG, env  # noqa: F401  (fixture)

TODAY = date(2026, 12, 24)


def _record(days, outcome="completed", schedule=None):
    return {"source": "maintenance", "schedule_ref": schedule, "title": "Repair", "outcome": outcome,
            "performed_on": TODAY - timedelta(days)}


def _incident(days, status="closed", severity="medium"):
    return {"ref": "INC-1", "title": "Trip", "category": "equipment", "severity": severity, "status": status,
            "on": TODAY - timedelta(days)}


def test_priority_rules():
    assert assess([], [], [], TODAY)["priority"] is None
    # an open critical incident without service records is flagged, but gets no invented priority
    r = assess([], [_incident(1, "open", "critical")], [], TODAY)
    assert r["priority"] is None and r["urgency"] == 3
    assert assess([_record(10, schedule="PM-1")], [], [], TODAY)["priority"] == "low"
    assert assess([_record(10), _record(40)], [], [], TODAY)["priority"] == "medium"
    assert assess([_record(10), _record(40)], [_incident(5)], [], TODAY)["priority"] == "high"
    assert assess([_record(200), _record(300)], [], [], TODAY)["priority"] == "low"  # outside the window


def test_only_approved_records_count_and_ai_advice(env):  # noqa: F811
    as_user, device, conn = env
    conn.execute("delete from wg.agent_run where agent = 'maintenance'")
    conn.execute("delete from wg.work_order where incident_id in (select id from wg.incident)")
    conn.execute("delete from wg.incident")

    def row(client):
        return next(d for d in client.get(f"{BASE}/intelligence").json()["devices"] if d["code"] == device)

    op = as_user("pm_op", "incident.work")
    ref = op.post(f"{BASE}/records", json={"device_code": device, "title": "Replaced seal", "outcome": "partial",
                                            "performed_on": str(TODAY - timedelta(1)),
                                            "notes": "Seal replaced, gasket pending"}).json()["ref"]
    assert row(op)["priority"] is None and row(op)["records"] == 0
    assert as_user("pm_boss", *ENG).post(f"{BASE}/records/{ref}/review", json={"approve": True}).status_code == 200
    eng = as_user("pm_eng", *ENG)
    assert row(eng)["priority"] == "medium"

    reply = json.dumps({"actions": [{"device": device, "action": "Fit the pending gasket."},
                                    {"device": "made-up", "action": "x"}]})
    eng.app.dependency_overrides[get_llm] = lambda: (
        lambda payload: {"candidates": [{"content": {"parts": [{"text": reply}]}}]}, "fake")
    assert as_user("pm_op", "incident.work").post(f"{BASE}/intelligence").status_code == 403
    assert as_user("pm_eng", *ENG).post(f"{BASE}/intelligence").json() == {"advised": 1}
    assert row(eng)["ai_action"] == "Fit the pending gasket."
