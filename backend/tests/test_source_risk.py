"""Source Risk Assessment: rule engine, and the whole flow on PostgreSQL. Thresholds here are test fixtures only."""

import os
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.services.source_risk import classify, compute_factors

RULES = [{"level": "high", "factor": "availability_pct", "op": "lt", "value": 50},
         {"level": "medium", "factor": "shortage_count", "op": "gte", "value": 1},
         {"level": "low", "factor": "availability_pct", "op": "gte", "value": 100}]
OK = {"availability_pct": 120, "shortage_count": 0, "field_condition": "adequate",
      "seasonal_drop_pct": None, "shortage_days": None}


@pytest.mark.parametrize("change,level", [
    ({}, "low"), ({"availability_pct": 40}, "high"), ({"shortage_count": 2}, "medium"),
    ({"availability_pct": 40, "shortage_count": None}, "high"),
    ({"shortage_count": None}, "insufficient"), ({"availability_pct": None}, "insufficient"),
    ({"field_condition": None}, "insufficient"), ({"availability_pct": 80}, "insufficient"),
])
def test_classify(change, level):
    assert classify(RULES, {**OK, **change})[0] == level


def test_no_rules_and_shortage_days_not_double_counted():
    assert classify(None, OK)[0] == "insufficient"
    rows = [{"started_on": date(2026, 4, 1), "ended_on": date(2026, 4, 10)},
            {"started_on": date(2026, 4, 5), "ended_on": date(2026, 4, 12)}]
    f = compute_factors({"shortage_history_checked": True}, rows, None, date(2026, 12, 1), 3)
    assert (f["shortage_count"], f["shortage_days"], f["availability_pct"]) == (2, 12, None)
    assert compute_factors({}, rows, None, date(2026, 12, 1), 3)["shortage_count"] is None


URL = os.environ.get("TEST_DATABASE_URL")


@pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")
def test_flow_permissions_and_tenant_isolation(monkeypatch):
    import uuid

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
        scheme = str(c.execute("select id from wg.scheme where code <> '' order by created_at limit 1").fetchone()[0])
        tenant = c.execute("select tenant_id from wg.scheme where id = %s", (scheme,)).fetchone()[0]
        other = c.execute("insert into wg.tenant(code, name) values (%s,'x') returning id", (n,)).fetchone()[0]
        for name, role, t in (("op", "operator", tenant), ("eng", "engineer", tenant), ("adm", "admin", tenant),
                              ("view", "viewer", tenant), ("out", "admin", other)):
            c.execute("insert into wg.app_user(username, full_name, role, password_hash, must_change_password, tenant_id) "
                      "values (%s,%s,%s,%s,false,%s)", (name + n, name, role, hash_password("Passw0rd!x"), t))
    client = TestClient(create_app())

    def login(name):
        r = client.post("/api/v1/auth/login", json={"username": name + n, "password": "Passw0rd!x"})
        return {"Authorization": f"Bearer {r.json()['token']}"}

    op, eng, adm, view, out = map(login, ("op", "eng", "adm", "view", "out"))
    base = "/api/v1/sources"
    src = {"scheme_id": scheme, "name": "Test " + n, "source_type": "river", "location": "Test"}
    assert client.get(base).status_code == 401
    assert client.post(base, json=src, headers=view).status_code == 403
    sid = client.post(base, json=src, headers=op).json()["id"]
    assert client.get(f"{base}/{sid}", headers=out).status_code == 404
    assert all(r["id"] != sid for r in client.get(base, headers=out).json())

    figures = {"assessed_on": str(date.today()), "normal_availability": 10, "lean_availability": 4,
               "required_quantity": 10, "availability_reference": "Register 1", "shortage_history_checked": True}
    rule_set = {"scheme_id": scheme, "title": "Test rules", "approval_reference": "TEST", "rules": RULES,
                "inspection_valid_days": 90, "shortage_lookback_years": 3}
    rid = client.post(f"{base}/rules", json=rule_set, headers=eng).json()["id"]
    assert client.post(f"{base}/rules/{rid}/approve", headers=eng).status_code == 409  # own entry
    assert client.post(f"{base}/rules/{rid}/approve", headers=adm).status_code == 200
    first = client.post(f"{base}/{sid}/assessments", json=figures, headers=op).json()
    assert first["risk_level"] == "insufficient"

    q = {"inspected_on": str(date.today()), "inspector": "AE", "condition": "reduced", "observations": "Low flow",
         "filename": "a.pdf"}
    iid = client.post(f"{base}/{sid}/inspections", params=q, content=b"%PDF-1",
                      headers={**op, "Content-Type": "application/pdf"}).json()["id"]
    assert client.post(f"{base}/inspections/{iid}/decision", json={"approve": True}, headers=op).status_code == 403
    assert client.post(f"{base}/inspections/{iid}/decision", json={"approve": True}, headers=eng).status_code == 200
    assert client.get(f"{base}/inspections/{iid}/file", headers=eng).content == b"%PDF-1"
    second = client.post(f"{base}/{sid}/assessments", json=figures, headers=op).json()
    assert second["risk_level"] == "high"
    assert client.post(f"{base}/assessments/{second['id']}/decision", json={"approve": True}, headers=eng).status_code == 200
    assert client.patch(f"{base}/{sid}/priority", json={"priority": "P1"}, headers=eng).status_code == 409
    assert client.patch(f"{base}/{sid}/priority", json={"priority": "P1", "reference": "GO 1"}, headers=eng).status_code == 200
    row = next(r for r in client.get(base, headers=view).json() if r["id"] == sid)
    assert (row["risk_level"], row["status"], row["priority"]) == ("high", "approved", "P1")
    db.close_pool()
    config.get_settings.cache_clear()
