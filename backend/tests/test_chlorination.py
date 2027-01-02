import os
import uuid
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app.services.chlorination import equipment_state, frc_state, reading_state

URL = os.environ.get("TEST_DATABASE_URL")
NOW = datetime(2026, 5, 1, tzinfo=timezone.utc)


def test_missing_data_is_never_healthy():
    assert reading_state(None)["state"] == "no_data"
    assert equipment_state([], [])["state"] == "no_data"
    assert frc_state([], [], 0, NOW)["state"] == "no_data"
    base = {"value": 0.5, "validity": "valid", "limit": "within", "calibration": "approved"}
    assert reading_state(base)["state"] == "normal"
    assert reading_state({**base, "calibration": "not_approved"})["state"] == "pending"
    assert reading_state({**base, "validity": "invalid"})["state"] == "invalid"


@pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")
def test_workflow(monkeypatch):
    import psycopg

    from app import config, db
    from app.cli import main as cli
    from app.main import create_app
    from app.services.auth import hash_password
    from app.services.maintenance import run_due

    monkeypatch.setenv("DATABASE_URL", URL)
    config.get_settings.cache_clear()
    db.close_pool()
    cli(["setup"])
    n = uuid.uuid4().hex[:6]
    with psycopg.connect(URL, autocommit=True) as c:
        tenant = c.execute("select tenant_id from wg.scheme limit 1").fetchone()[0]
        for name, role in (("op", "operator"), ("eng", "engineer"), ("view", "viewer")):
            c.execute("insert into wg.app_user(username, full_name, role, password_hash, must_change_password, tenant_id) "
                      "values (%s,%s,%s,%s,false,%s)", (name + n, name, role, hash_password("Passw0rd!x"), tenant))
    client = TestClient(create_app())

    def login(name):
        r = client.post("/api/v1/auth/login", json={"username": name + n, "password": "Passw0rd!x"})
        return {"Authorization": f"Bearer {r.json()['token']}"}

    op, eng, view_user = map(login, ("op", "eng", "view"))
    base = "/api/v1/chlorination/WTP-BALAPPAKONA"
    unit = {"name": "Chlorinator " + n, "installation_ref": "Handover 1", "installed_on": "2026-01-10"}
    assert client.post(f"{base}/units", json=unit, headers=op).status_code == 403
    assert client.post(f"{base}/units", json=unit, headers=eng).status_code == 201
    assert client.post(f"{base}/units", json=unit, headers=eng).status_code == 409
    d = client.get(base, headers=op).json()
    uid = next(u["id"] for u in d["units"] if u["name"] == unit["name"])
    assert d["cards"]["equipment"]["state"] == "pending"
    assert client.post(f"/api/v1/chlorination/approve/unit/{uid}", headers=eng).status_code == 409  # own entry
    record = {"kind": "dosing", "happened_at": "2026-05-01T10:00:00+05:30", "note": "Shift dosing"}
    assert client.post(f"{base}/records", json=record, headers=op).status_code == 409  # no quantity
    dosed = {**record, "quantity": 2, "quantity_unit": "kg", "chemical": "Chlorine", "unit_id": uid}
    assert client.post(f"{base}/records", json=dosed, headers=view_user).status_code == 403
    assert client.post(f"{base}/records", json=dosed, headers=op).status_code == 201
    assert client.post(f"{base}/records", json={**record, "kind": "corrective"}, headers=op).status_code == 201
    first = client.post(f"{base}/incidents/equipment", headers=op).json()["ref"]
    assert client.post(f"{base}/incidents/equipment", headers=op).json()["ref"] == first  # no duplicate
    d = client.get(base, headers=op).json()
    assert any(a["issue"] == "retest" for a in d["actions"])
    for view, count in (("hourly", 48), ("daily", 2), ("monthly", 1)):
        t = client.get(f"{base}/trend", params={"view": view, "start": "2001-01-01", "end": "2001-01-02"}, headers=view_user).json()
        assert t["view"] == view and len(t["points"]) in (0, count)
        assert all(p["value"] is None for p in t["points"])  # nothing is filled in for missing data
    assert client.get(f"{base}/trend", params={"start": "2001-01-01", "end": "2002-01-01"}, headers=view_user).status_code == 409
    with psycopg.connect(URL, row_factory=psycopg.rows.dict_row) as c:
        run_due(c)
        assert run_due(c)["notifications"] == 0  # once a day per issue
    db.close_pool()
    config.get_settings.cache_clear()
