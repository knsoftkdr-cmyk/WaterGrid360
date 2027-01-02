from io import BytesIO

import pytest
from fastapi.testclient import TestClient

from app.api.deps import active_user, get_incident_repo
from app.main import create_app
from app.services.auth import User
from app.services.incident_flow import WorkflowError, plan
from app.services.report import operations_workbook

PERMS = {
    "viewer": set(),
    "operator": {"incident.create", "incident.work"},
    "engineer": {"incident.create", "incident.work", "incident.assign", "incident.approve"},
}


def user(role, name="ravi"):
    return User("id", name, name.title(), role, role.title(), False, PERMS[role])


def test_open_work_orders_block_submit():
    with pytest.raises(WorkflowError, match="work order"):
        plan("submit", "in_progress", "ravi", resolution="Fixed", evidence_count=1, open_work_orders=2)
    assert plan("submit", "in_progress", "ravi", resolution="Fixed", evidence_count=1).to_status == "pending_approval"


class FakeRepo:
    conn = None

    def __init__(self):
        self.saved = None

    def get(self, _id):
        return {"ref": "INC-0001", "status": "in_progress", "assigned_to": "ravi"}

    def add_evidence(self, *a, file=None):
        self.saved = file
        return {"ref": "INC-0001"}

    def work_order(self, _id):
        return {"ref": "WO-0001", "assigned_to": "sita", "incident_owner": "ravi"}

    def finish_work_order(self, *a):
        return {"ref": "INC-0001"}


def _client(repo, u):
    app = create_app()
    app.dependency_overrides[get_incident_repo] = lambda: repo
    app.dependency_overrides[active_user] = lambda: u
    return TestClient(app)


from .test_maintenance import small_photo  # noqa: E402

JPEG = small_photo("JPEG")


def test_photo_upload_checks_type_owner_and_content():
    repo = FakeRepo()
    url = "/api/v1/incidents/INC-0001/evidence/file?description=Relay%20reset&filename=C:%5Cpics%5Cpump.jpg"
    c = _client(repo, user("operator"))
    r = c.post(url, content=JPEG, headers={"Content-Type": "image/jpeg"})
    assert r.status_code == 201 and repo.saved["filename"] == "pump.jpg" and len(repo.saved["sha256"]) == 64
    assert c.post(url, content=b"<html>", headers={"Content-Type": "image/jpeg"}).status_code == 415  # not a JPEG
    assert c.post(url, content=JPEG, headers={"Content-Type": "text/html"}).status_code == 415
    other = _client(FakeRepo(), user("operator", "sita"))  # not the incident owner
    assert other.post(url, content=JPEG, headers={"Content-Type": "image/jpeg"}).status_code == 403


def test_work_order_permissions():
    c = _client(FakeRepo(), user("operator", "sita"))  # work order is assigned to sita
    assert c.post("/api/v1/work-orders/WO-0001/finish", json={"status": "done"}).status_code == 200
    assert c.post("/api/v1/work-orders/WO-0001/finish", json={"status": "cancelled"}).status_code == 403
    c = _client(FakeRepo(), user("operator", "gopi"))
    assert c.post("/api/v1/work-orders/WO-0001/finish", json={"status": "done"}).status_code == 403
    assert c.post("/api/v1/incidents/INC-0001/work-orders", json={"task": "Check cable"}).status_code == 403


def test_report_workbook_has_all_sheets():
    from openpyxl import load_workbook

    fig = lambda v: {"value": v, "method": "m", "coverage": 1.0, "note": None}  # noqa: E731
    ops = {
        "window": {"first_day": "2026-12-08", "last_day": "2026-12-08", "days": 1, "data_end": "2026-12-09"},
        "stations": [{"site_name": "Yadiki", "has_real_data": True, "days": [
            {"day": "2026-12-08", "energy_kwh": fig(100), "volume_m3": fig(400), "kwh_per_m3": fig(0.25),
             "pumping_hours": 8, "pumps": [{"pump": "P1", "hours": 8, "starts": 1}]}]}],
        "bulk": [{"site_name": "Arjas", "days": [{"day": "2026-12-08", "m3": 1500}]}],
        "balance": {"rules": ["r"], "boundaries": [{"name": "Raw water main", "from": "Intake", "to": "WTP",
                    "summary": {"days": 1, "days_measured": 0, "difference_m3": None, "difference_pct": None},
                    "days": [{"day": "2026-12-08", "inflow_m3": 0, "outflow_m3": 1500, "difference_m3": None,
                              "difference_pct": None, "verdict": "meter_anomaly", "reason": "inlet meter"}]}]},
        "reservoirs": [{"site_name": "GLSR", "note": None, "days": [
            {"day": "2026-12-08", "min": 1, "avg": 2, "max": 3, "readings": 10}]}],
        "rules": {"excluded_quality_bits": "x", "min_coverage": 0.8},
    }
    wb = load_workbook(BytesIO(operations_workbook(ops, "Test", "now")))
    assert wb.sheetnames == ["Summary", "Water balance", "Pump stations", "Pump runtime", "Bulk supply", "Reservoir levels"]
    assert wb["Summary"]["B8"].value == 0.25
    assert wb["Water balance"]["G2"].value == "meter_anomaly"
