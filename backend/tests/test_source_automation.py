"""Calendar, sensor, incident and automatic-result flow on PostgreSQL. All dates and limits are test fixtures."""

import os
import uuid
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.services.seasonal import SYSTEM, today
from app.services.source_automation import season_dates

URL = os.environ.get("TEST_DATABASE_URL")


def test_season_dates_handle_leap_day():
    c = {"start_month": 2, "start_day": 1, "end_month": 2, "end_day": 29, "due_days": 1}
    assert season_dates(c, 2027) == (date(2027, 2, 1), date(2027, 2, 28), date(2027, 3, 1))


@pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")
def test_end_to_end(monkeypatch):
    import psycopg

    from app import config, db
    from app.cli import main as cli
    from app.main import _refresh_sources, create_app
    from app.services.auth import hash_password

    monkeypatch.setenv("DATABASE_URL", URL)
    config.get_settings.cache_clear()
    db.close_pool()
    cli(["setup"])
    n = uuid.uuid4().hex[:6]
    year = today().year
    with psycopg.connect(URL, autocommit=True) as c:
        one = lambda sql, *a: c.execute(sql, a).fetchone()[0]
        scheme, tenant = c.execute("select id::text, tenant_id from wg.scheme order by created_at limit 1").fetchone()
        for name, role in (("op", "operator"), ("eng", "engineer"), ("adm", "admin"), ("view", "viewer")):
            c.execute("insert into wg.app_user(username, full_name, role, password_hash, must_change_password, tenant_id) "
                      "values (%s,%s,%s,%s,false,%s)", (name + n, name, role, hash_password("Passw0rd!x"), tenant))
        site = one("insert into wg.site(scheme_id, code, name, site_type) values (%s,%s,%s,'intake') returning id::text",
                   scheme, "in" + n, "Intake " + n)
        dev = one("insert into wg.device(site_id, code, name) values (%s,%s,'d') returning id::text", site, "in" + n)
        tag, num = c.execute("insert into wg.tag(device_id, code, name, quantity, unit, kind) "
                             "values (%s,'L','Level','level','m','instant') returning id::text, num", (dev,)).fetchone()
        c.execute("insert into wg.observation(tag_num, ts, value, quality) values (%s,%s,3.5,0), (%s,%s,7.5,0)",
                  (num, f"{year}-01-10 10:00+05:30", num, f"{year}-02-10 10:00+05:30"))
        inc = one("insert into wg.incident(title, category, severity, status, site_id, reported_by, approved_by, "
                  "confirmed_cause, closed_at) values ('No water','supply','high','closed',%s,'a','b','River ran low', now()) "
                  "returning id::text", site)

    client = TestClient(create_app())

    def login(name):
        r = client.post("/api/v1/auth/login", json={"username": name + n, "password": "Passw0rd!x"})
        return {"Authorization": f"Bearer {r.json()['token']}"}

    op, eng, adm, view = map(login, ("op", "eng", "adm", "view"))
    base = "/api/v1/sources"

    def post(path, who, code=(200, 201), **kw):
        r = client.post(base + path, headers=who, **kw)
        assert r.status_code in code, (path, r.status_code, r.text)
        return r.json()

    sid = post("", op, json={"scheme_id": scheme, "site_id": site, "name": "River " + n, "source_type": "river",
                             "location": "Test"})["id"]
    work = lambda: client.get(f"{base}/{sid}/workspace", headers=view).json()
    assert work()["suggested_sensors"][0]["id"] == tag
    post(f"/{sid}/sensor", eng, json={"tag_id": tag, "basis": "height"})
    assert work()["history"]["latest"]["value"] == 7.5

    for season, month in (("pre_monsoon", 1), ("post_monsoon", 2)):
        body = {"scheme_id": scheme, "season": season, "start_month": month, "start_day": 1, "end_month": month,
                "end_day": 20, "due_days": 7, "approval_reference": "TEST"}
        cid = post("/calendar", eng, json=body)["id"]
        post(f"/calendar/{cid}/approve", eng, code=(409,))
        # windows that closed before approval are not back-filled, so move the fixture's approval date back
        post(f"/calendar/{cid}/approve", adm)
    with psycopg.connect(URL, autocommit=True) as c:
        c.execute("update wg.season_calendar set approved_at = %s where scheme_id = %s", (f"{year}-01-01", scheme))
    _refresh_sources()
    _refresh_sources()  # idempotent
    rows = client.get(f"{base}/{sid}/seasonal", headers=view).json()["assessments"]
    assert len(rows) == 2 and {r["status"] for r in rows} == {"submitted"} and {r["submitted_by"] for r in rows} == {SYSTEM}

    rules = [{"level": "high", "factor": "availability_pct", "op": "lt", "value": 50},
             {"level": "medium", "factor": "shortage_count", "op": "gte", "value": 1},
             {"level": "low", "factor": "availability_pct", "op": "gte", "value": 100}]
    rid = post("/rules", eng, json={"scheme_id": scheme, "title": "Test rules", "approval_reference": "TEST", "rules": rules,
                                    "inspection_valid_days": 90, "shortage_lookback_years": 3})["id"]
    post(f"/rules/{rid}/approve", adm)
    assert work()["evaluation"]["level"] == "insufficient"
    assert client.get(f"{base}/{sid}", headers=view).json()["assessments"] == []  # nothing invented

    for r, mld in zip(sorted(rows, key=lambda r: r["window_start"]), (8, 12)):
        post(f"/seasonal/{r['id']}/review", eng, json={"approve": True, "official_mld": mld, "official_ref": "Reg 1"})
    client.put(f"{base}/{sid}/requirement", headers=op, json={"required_mld": 10, "reference": "DPR 4"})
    q = {"inspected_on": str(today() - timedelta(days=1)), "inspector": "AE", "condition": "adequate",
         "observations": "Fine", "filename": "a.pdf"}
    iid = post(f"/{sid}/inspections", {**op, "Content-Type": "application/pdf"}, params=q, content=b"%PDF-1")["id"]
    assert [m["key"] for m in work()["evaluation"]["missing"]] == ["verify_inspection", "shortages"]
    post(f"/inspections/{iid}/decision", eng, json={"approve": True})
    post(f"/{sid}/shortage-from-incident", view, code=(403,), json={"incident_id": inc, "started_on": str(today())})
    assert work()["incidents"][0]["id"] == inc
    post(f"/{sid}/shortage-from-incident", op, json={"incident_id": inc, "started_on": str(today())})
    assert work()["incidents"] == []
    post(f"/{sid}/shortage-check", op)

    found = work()
    assert found["evaluation"]["level"] == "medium"  # one confirmed shortage
    aid = found["current_assessment_id"]
    detail = client.get(f"{base}/{sid}", headers=view).json()
    assert len(detail["assessments"]) == 1 and detail["assessments"][0]["assessed_by"] == SYSTEM
    decide = f"/assessments/{aid}/decision"
    post(decide, op, code=(403,), json={"approve": True})
    post(decide, eng, code=(409,), json={"approve": True})  # entered the availability figures
    post(decide, adm, json={"approve": True})
    _refresh_sources()
    assert len(client.get(f"{base}/{sid}", headers=view).json()["assessments"]) == 1
    row = next(r for r in client.get(base, headers=view).json() if r["id"] == sid)
    assert (row["risk_level"], row["status"]) == ("medium", "approved")
    with psycopg.connect(URL, autocommit=True) as c:  # other tests share this database
        c.execute("update wg.season_calendar set status = 'retired'")
        c.execute("update wg.source_risk_rule_set set status = 'retired'")
    db.close_pool()
    config.get_settings.cache_clear()
