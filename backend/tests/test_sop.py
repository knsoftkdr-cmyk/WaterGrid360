import json
import os
import uuid

import pytest
from fastapi.testclient import TestClient
from fpdf import FPDF

from app.services.sop import extract, read_pages, review_reason, scope

LINE = "Inspect the dosing pump seals every 30 days and replace any damaged seal."
PAGES = [LINE, ""]


def reply(tasks):
    return lambda payload: {"candidates": [{"content": {"parts": [{"text": json.dumps({"tasks": tasks})}]}}]}


def test_unsupported_ai_output_is_dropped():
    good = {"kind": "inspection", "text": "Inspect the dosing pump seals", "page": 1, "quote": LINE, "frequency": "every 30 days"}
    tasks, warnings = extract(PAGES, reply([good, {**good, "quote": "Grease the bearings weekly"},
                                            {**good, "text": "Inspect seals every 7 days"}, {**good, "frequency": "daily"}]))
    assert [t["frequency"] for t in tasks] == ["every 30 days", None]
    assert any("2 proposed item(s)" in w for w in warnings) and any("Page 2" in w for w in warnings)


def test_purpose_and_model_reach_the_prompt():
    seen = []

    def call(payload):
        seen.append(payload["systemInstruction"]["parts"][0]["text"])
        return reply([])(payload)

    extract(PAGES, call, "storage_preservation", "Model X")
    assert "storage, preservation" in seen[0] and '"Model X"' in seen[0] and "Leave other instructions out" in seen[0]
    assert "Leave other instructions out" not in scope("complete_manual", "")


def test_unclear_instructions_are_flagged():
    assert review_reason("Grease the bearing", "Grease the bearing as required.", "", None, None)
    assert "condition" in review_reason("Open the valve", "Open the valve only after isolation.", "", None, None)
    assert "not on the page" in review_reason("Check seals", "Check seals.", "daily", None, None)
    assert review_reason("Check seals every 30 days", "Check seals every 30 days.", "every 30 days", "every 30 days", None) is None


URL = os.environ.get("TEST_DATABASE_URL")


@pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")
def test_workflow(monkeypatch):
    import psycopg

    from app import config, db
    from app.api import sop as api
    from app.cli import main as cli
    from app.main import create_app
    from app.services.auth import hash_password

    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=10)
    pdf.multi_cell(0, 6, LINE)
    data = bytes(pdf.output())
    assert "dosing pump" in read_pages(data)[0]

    monkeypatch.setenv("DATABASE_URL", URL)
    config.get_settings.cache_clear()
    db.close_pool()
    cli(["setup"])
    monkeypatch.setattr(api, "_caller", lambda: reply([{"kind": "task", "text": "Inspect the dosing pump seals", "page": 1,
                                                          "quote": "Inspect the dosing pump seals", "frequency": None}]))
    n = uuid.uuid4().hex[:6]
    with psycopg.connect(URL, autocommit=True) as c:
        scheme, tenant = c.execute("select id::text, tenant_id from wg.scheme limit 1").fetchone()
        site = c.execute("select code from wg.site order by code limit 1").fetchone()[0]
        for name, role in (("a", "engineer"), ("b", "admin"), ("op", "operator")):
            c.execute("insert into wg.app_user(username, full_name, role, password_hash, must_change_password, tenant_id) "
                      "values (%s,%s,%s,%s,false,%s)", (name + n, name, role, hash_password("Passw0rd!x"), tenant))
    client = TestClient(create_app())

    def login(name):
        r = client.post("/api/v1/auth/login", json={"username": name + n, "password": "Passw0rd!x"})
        return {"Authorization": f"Bearer {r.json()['token']}"}

    a, b, op = map(login, ("a", "b", "op"))
    base = "/api/v1/maintenance/sops"
    meta = {"title": "Pump SOP " + n, "equipment": "Dosing pump", "effective_date": "2026-01-01", "scheme_id": scheme, "filename": "s.pdf"}
    assert client.post(base, params=meta, content=data, headers={**op, "Content-Type": "application/pdf"}).status_code == 403
    sid = client.post(base, params=meta, content=data, headers={**a, "Content-Type": "application/pdf"}).json()["id"]
    assert client.get(f"{base}/{sid}", headers=op).status_code == 404  # drafts are not for operators
    assert client.post(f"{base}/{sid}/extract", headers=a).status_code == 200
    assert client.post(f"{base}/{sid}/extract", headers=a).status_code == 409  # saved, not repeated
    again = {"purpose": "preventive_maintenance", "replace": True}
    assert client.post(f"{base}/{sid}/extract", json=again, headers=a).status_code == 200
    assert client.get(f"{base}/{sid}", headers=a).json()["purpose"] == "preventive_maintenance"
    assert client.post(f"{base}/{sid}/tasks", json={"text": "Wear gloves", "kind": "safety"}, headers=a).status_code == 201
    ids = [t["id"] for t in client.get(f"{base}/{sid}", headers=a).json()["tasks"]]
    assert client.post(f"{base}/{sid}/order", json={"ids": ids[::-1]}, headers=a).status_code == 200
    assert client.post(f"{base}/{sid}/submit", headers=a).status_code == 200
    assert client.post(f"{base}/{sid}/decision/approve", json={}, headers=a).status_code == 409  # own work
    assert client.post(f"{base}/{sid}/decision/approve", json={}, headers=b).status_code == 200
    assert client.delete(f"{base}/{sid}/tasks/{ids[0]}", headers=a).status_code == 409
    assert client.post(f"{base}/{sid}/extract", json=again, headers=a).status_code == 409  # approved: never changed

    plan = {"title": "Pump service " + n, "site_code": site, "interval_days": 30, "next_due": "2026-02-01", "priority": "medium"}
    schedule = client.post("/api/v1/maintenance/schedules", json=plan, headers=a).json()["id"]
    assert client.post(f"{base}/{sid}/links", json={"kind": "schedule", "target": schedule}, headers=a).status_code == 201
    work = {"due_on": "2026-02-01", "performed_on": "2026-02-01", "outcome": "completed", "notes": "Checked and cleaned"}
    assert client.post(f"/api/v1/maintenance/schedules/{schedule}/complete", json=work, headers=a).status_code == 409
    sheet = {"sop_id": sid, "done": ids[:1], "acknowledged": True, "note": None}
    assert client.post(f"{base}/maintenance/{schedule}", json={**work, "checklists": [sheet]}, headers=a).status_code == 409
    done = client.post(f"{base}/maintenance/{schedule}", json={**work, "checklists": [{**sheet, "done": ids}]}, headers=a)
    assert done.status_code == 201, done.text

    new = client.post(f"{base}/{sid}/revise", headers=a).json()["id"]
    assert client.post(f"{base}/{new}/submit", headers=a).status_code == 200
    assert client.post(f"{base}/{new}/decision/approve", json={}, headers=b).status_code == 200
    assert client.get(f"{base}/{sid}", headers=a).json()["status"] == "superseded"
    with psycopg.connect(URL) as c:
        used = c.execute("select e.sop_id::text from wg.sop_execution e join wg.maintenance_record r on r.id = e.record_id "
                         "where r.ref = %s", (done.json()["record_ref"],)).fetchone()[0]
    assert used == sid
    db.close_pool()
    config.get_settings.cache_clear()
