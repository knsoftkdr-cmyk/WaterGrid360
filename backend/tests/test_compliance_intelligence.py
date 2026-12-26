"""Compliance Intelligence: nothing is compliant without evidence; AI advice never changes a status."""
import json

from app.api.agents import get_llm
from app.api.reports import get_repo
from app.services.reports import ReportRepo

from .test_maintenance import ENG, env  # noqa: F401  (fixture)

URL = "/api/v1/reports/compliance?start=2026-01-01&end=2026-01-07"


def test_missing_evidence_is_never_compliant(env):  # noqa: F811
    as_user, device, conn = env
    conn.execute("delete from wg.agent_run where agent = 'compliance'")
    client = as_user("pm_eng", *ENG)
    client.app.dependency_overrides[get_repo] = lambda: ReportRepo(conn, "export")
    data = client.get(URL).json()
    items = {x["id"]: x for x in data["items"]}
    for code in ("PH", "TURBIDITY", "CHLORINE", "lab", "network"):
        assert items[f"water:{code}"]["status"] == "needs_verification"  # no readings or results in this period
    assert items["control:Multi-factor authentication"]["status"] == "non_compliant"
    assert all(x["action"] for x in data["items"] if x["status"] != "compliant")
    assert client.get("/api/v1/reports/compliance?start=2026-01-01&end=2026-12-01").status_code == 400

    reply = json.dumps({"items": [{"id": "water:lab", "risk": "Contamination could go unnoticed.", "action": "Test now.",
                                   "status": "compliant"}, {"id": "made-up", "risk": "x", "action": "y"}]})
    client.app.dependency_overrides[get_llm] = lambda: (
        lambda payload: {"candidates": [{"content": {"parts": [{"text": reply}]}}]}, "fake")
    assert client.post(URL).json() == {"advised": 1}
    after = {x["id"]: x for x in client.get(URL).json()["items"]}["water:lab"]
    assert after["status"] == "needs_verification" and after["ai"]["action"] == "Test now."
    viewer = as_user("pm_op", "incident.work")
    assert viewer.post(URL).status_code == 403
