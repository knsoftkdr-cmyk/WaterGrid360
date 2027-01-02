"""Seasonal assessments on PostgreSQL: sensor vs manual rules, review, comparison and the Task 071 link."""

import os
import uuid
from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.services.seasonal import compare

URL = os.environ.get("TEST_DATABASE_URL")


def test_levels_from_different_methods_are_not_compared():
    base = {"year": 2026, "status": "verified", "availability_mld": None, "official_mld": None, "official_level": None,
            "level": 5, "level_unit": "m", "level_basis": "depth", "tag_id": None, "data_source": "manual"}
    rows = [{**base, "season": "pre_monsoon", "level": 9}, {**base, "season": "post_monsoon"}]
    assert compare(rows)[0]["level_note"].startswith("More water")
    rows[1]["data_source"] = "sensor"
    assert compare(rows)[0]["level_change"] is None


@pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")
def test_flow(monkeypatch):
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
        one = lambda sql, *a: c.execute(sql, a).fetchone()[0]
        scheme, tenant = c.execute("select id::text, tenant_id from wg.scheme order by created_at limit 1").fetchone()
        for name, role in (("op", "operator"), ("eng", "engineer")):
            c.execute("insert into wg.app_user(username, full_name, role, password_hash, must_change_password, tenant_id) "
                      "values (%s,%s,%s,%s,false,%s)", (name + n, name, role, hash_password("Passw0rd!x"), tenant))
        ids = {}
        for kind in ("intake", "sump"):
            site = one("insert into wg.site(scheme_id, code, name, site_type) values (%s,%s,%s,%s) returning id::text",
                       scheme, kind + n, kind + n, kind)
            dev = one("insert into wg.device(site_id, code, name) values (%s,%s,'d') returning id::text", site, kind + n)
            ids[kind] = c.execute("insert into wg.tag(device_id, code, name, quantity, unit, kind) "
                                  "values (%s,'L','Level','level','m','instant') returning id::text, num", (dev,)).fetchone()
        tag, num = ids["intake"]
        # one good reading, one later sample reading that must be ignored
        c.execute("insert into wg.observation(tag_num, ts, value, quality) values "
                  "(%s,'2026-05-10 10:00+05:30',3.5,0), (%s,'2026-05-20 10:00+05:30',9.9,64)", (num, num))

    client = TestClient(create_app())

    def login(name):
        r = client.post("/api/v1/auth/login", json={"username": name + n, "password": "Passw0rd!x"})
        return {"Authorization": f"Bearer {r.json()['token']}"}

    op, eng = login("op"), login("eng")
    base = "/api/v1/sources"
    sid = client.post(base, json={"scheme_id": scheme, "name": "S" + n, "source_type": "river", "location": "Test"}, headers=op).json()["id"]
    mapping = {"tag_id": ids["sump"][0], "basis": "height", "note": "confirmed on site visit"}
    assert client.post(f"{base}/{sid}/sensor", json=mapping, headers=eng).status_code == 409  # tank sensor refused
    assert client.post(f"{base}/{sid}/sensor", json={**mapping, "tag_id": tag}, headers=op).status_code == 403
    assert client.post(f"{base}/{sid}/sensor", json={**mapping, "tag_id": tag}, headers=eng).status_code == 200

    def schedule(season, start, end):
        body = {"season": season, "window_start": start, "window_end": end, "due_date": end}
        return client.post(f"{base}/{sid}/seasonal", json=body, headers=op).json()["id"]

    pre = schedule("pre_monsoon", "2026-05-01", "2026-05-31")
    post = schedule("post_monsoon", "2026-11-01", "2026-11-30")
    listed = client.get(f"{base}/{sid}/seasonal", headers=op).json()["assessments"]
    assert {a["state"] for a in listed} == {"overdue"}
    assert next(a for a in listed if a["id"] == pre)["sensor_reading"]["value"] == 3.5

    q = {"observations": "ok", "availability_mld": 4, "availability_ref": "Reg 1"}
    q["observations"] = "Checked"
    assert client.post(f"{base}/seasonal/{pre}/readings", params={**q, "level": 8}, headers=op).status_code == 409
    assert client.post(f"{base}/seasonal/{pre}/readings", params=q, headers=op).status_code == 200
    review = {"approve": True, "official_mld": 5, "official_ref": "Register 9"}
    assert client.post(f"{base}/seasonal/{pre}/review", json=review, headers=eng).status_code == 409  # needs a note
    assert client.post(f"{base}/seasonal/{pre}/review", json={**review, "note": "register differs"}, headers=eng).status_code == 200

    manual = {**q, "availability_mld": 10, "measured_on": "2026-11-05", "level": 6, "level_unit": "m", "level_basis": "height"}
    pdf = {**op, "Content-Type": "application/pdf"}
    assert client.post(f"{base}/seasonal/{post}/readings", params=manual, headers=op).status_code == 409  # no evidence
    assert client.post(f"{base}/seasonal/{post}/readings", params={**manual, "filename": "a.pdf"}, content=b"%PDF-1",
                       headers=pdf).status_code == 200
    figures = {"assessed_on": str(date.today()), "required_quantity": 10, "seasonal_year": 2026}
    assert client.post(f"{base}/{sid}/assessments", json=figures, headers=op).status_code == 409  # post not verified
    assert client.post(f"{base}/seasonal/{post}/review", json={"approve": True}, headers=eng).status_code == 200
    view = client.get(f"{base}/{sid}/seasonal", headers=op).json()
    assert view["comparisons"][0]["change_mld"] == 5 and view["comparisons"][0]["level_change"] is None
    assert client.post(f"{base}/{sid}/assessments", json=figures, headers=op).status_code == 201
    used = client.get(f"{base}/{sid}", headers=op).json()["assessments"][0]
    assert used["factors"]["availability_pct"] == 50 and used["factors"]["seasonal_drop_pct"] == 50
    assert client.get(f"{base}/inspections/{post}/file", headers=op).content == b"%PDF-1"
    db.close_pool()
    config.get_settings.cache_clear()
