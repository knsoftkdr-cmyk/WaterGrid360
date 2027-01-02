import os
import uuid
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.services.rsfp import indicator

URL = os.environ.get("TEST_DATABASE_URL")
TODAY = date(2026, 5, 1)


def test_never_green_without_an_approved_complete_inspection():
    ok = {"review_status": "approved", "not_inspected": 0}
    assert indicator(0, None, TODAY, TODAY)[0] == "grey"
    assert indicator(0, {**ok, "not_inspected": 1}, TODAY, TODAY)[0] == "grey"
    assert indicator(0, {**ok, "review_status": "submitted"}, TODAY, TODAY)[0] == "orange"
    assert indicator(0, ok, TODAY - timedelta(days=1), TODAY)[0] == "orange"
    assert indicator(1, ok, TODAY, TODAY)[0] == "red" and indicator(0, ok, TODAY, TODAY)[0] == "green"


@pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")
def test_workflow(monkeypatch):
    import psycopg

    from app import config, db
    from app.cli import main as cli
    from app.main import create_app
    from app.services.auth import hash_password

    monkeypatch.setenv("DATABASE_URL", URL)
    config.get_settings.cache_clear()
    db.close_pool()
    cli(["setup"])
    n = uuid.uuid4().hex[:6]
    with psycopg.connect(URL, autocommit=True) as c:
        scheme, tenant = c.execute("select id, tenant_id from wg.scheme limit 1").fetchone()
        for name, role in (("op", "operator"), ("eng", "engineer")):
            c.execute("insert into wg.app_user(username, full_name, role, password_hash, must_change_password, tenant_id) "
                      "values (%s,%s,%s,%s,false,%s)", (name + n, name, role, hash_password("Passw0rd!x"), tenant))
        fid = c.execute("insert into wg.sop_file(filename, sha256, data, pages, uploaded_by) values ('a.pdf','x','x','[]','t') returning id").fetchone()[0]
        family = uuid.uuid4()
        sop = c.execute("insert into wg.sop_document(scheme_id, family, version, title, equipment, effective_date, file_id, status, created_by) "
                        "values (%s,%s,1,'RSFP SOP','Filter','2026-01-01',%s,'approved','t') returning id", (scheme, family, fid)).fetchone()[0]
        for pos, text in ((1, "Check filter media for channeling"), (2, "Check gallery hygiene")):
            c.execute("insert into wg.sop_task(sop_id, position, kind, text, source) values (%s,%s,'inspection',%s,'manual')", (sop, pos, text))
    client = TestClient(create_app())

    def login(name):
        r = client.post("/api/v1/auth/login", json={"username": name + n, "password": "Passw0rd!x"})
        return {"Authorization": f"Bearer {r.json()['token']}"}

    op, eng = login("op"), login("eng")
    base, site = "/api/v1/maintenance/rsfp", "WTP-BALAPPAKONA"
    item = {"name": "Filter " + n, "category": "filter_media", "sop_family": str(family), "interval_days": 7, "next_due": "2026-01-05"}
    assert client.post(f"{base}/{site}/items", json=item, headers=op).status_code == 403
    iid = client.post(f"{base}/{site}/items", json=item, headers=eng).json()["id"]
    assert client.post(f"{base}/{site}/items", json=item, headers=eng).status_code == 409
    form = client.get(f"{base}/items/{iid}/form", headers=op).json()
    a, b = [t["id"] for t in form["tasks"]]
    schedules = client.get("/api/v1/maintenance/schedules", headers=eng).json()
    sid = next(s["id"] for s in schedules if s["title"] == f"Inspect {item['name']}")
    work = {"due_on": "2026-01-05", "performed_on": str(date.today()), "outcome": "completed", "notes": "bypass attempt here"}
    assert client.post(f"/api/v1/maintenance/schedules/{sid}/complete", json=work, headers=eng).status_code == 409

    body = {"sop_id": form["sop_id"], "results": [{"task_id": a, "result": "defect"}]}
    url = f"{base}/items/{iid}/inspections"
    assert client.post(url, json=body, headers=op).status_code == 409  # a point is missing
    body["results"] = [{"task_id": a, "result": "defect", "note": "Channel seen near inlet", "severity": "high"},
                       {"task_id": b, "result": "normal"}]
    first = client.post(url, json=body, headers=op)
    assert first.status_code == 201, first.text
    ref = first.json()["defects"][0]["incident"]
    assert client.post(url, json=body, headers=op).status_code == 409  # previous one awaits review
    record = first.json()["record_ref"]
    assert client.post(f"/api/v1/maintenance/records/{record}/review", json={"approve": True}, headers=eng).status_code == 200
    second = client.post(url, json=body, headers=op).json()
    assert second["defects"] == [{"task_id": a, "incident": ref, "existing": True}]

    d = client.get(f"{base}/{site}", headers=eng).json()
    mine = next(i for i in d["items"] if i["id"] == iid)
    assert mine["colour"] == "red" and sum(x["incident"] == ref for x in d["defects"]) == 1
    assert [x for x in d["defects"] if x["incident"] == ref][0]["assigned_to"]
    assert len([h for h in d["history"] if h["item"] == item["name"]]) == 2
    db.close_pool()
    config.get_settings.cache_clear()
