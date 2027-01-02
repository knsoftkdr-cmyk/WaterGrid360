import os
import uuid

import pytest
from fastapi.testclient import TestClient

from app.services.pipelines import NetworkError, check_geometry


def test_geometry_rules():
    assert check_geometry({"type": "LineString", "coordinates": [[78, 15], [78.01, 15]]}) == "pipeline"
    for bad in ([[78, 15], [78, 15]], [[500000, 1600000], [500100, 1600000]]):
        with pytest.raises(NetworkError):
            check_geometry({"type": "LineString", "coordinates": bad})


URL = os.environ.get("TEST_DATABASE_URL")


@pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")
def test_import_review_and_links(monkeypatch):
    import psycopg

    from app import config, db
    from app.cli import main as cli
    from app.main import create_app
    from app.services.auth import hash_password
    from app.services.network_graph import verified_links

    monkeypatch.setenv("DATABASE_URL", URL)
    config.get_settings.cache_clear()
    db.close_pool()
    cli(["setup"])
    n = uuid.uuid4().hex[:6]
    with psycopg.connect(URL, autocommit=True) as c:
        scheme, tenant = c.execute("select id, tenant_id from wg.scheme order by created_at limit 1").fetchone()
        for name, role in (("eng", "engineer"), ("adm", "admin"), ("view", "viewer")):
            c.execute("insert into wg.app_user(username, full_name, role, password_hash, must_change_password, tenant_id) "
                      "values (%s,%s,%s,%s,false,%s)", (name + n, name, role, hash_password("Passw0rd!x"), tenant))
        for code, kind in (("A", "office"), ("B", "office")):
            c.execute("insert into wg.site(scheme_id, code, name, site_type) values (%s,%s,%s,%s)",
                      (scheme, code + n, code + n, kind))
    client = TestClient(create_app())

    def login(name):
        r = client.post("/api/v1/auth/login", json={"username": name + n, "password": "Passw0rd!x"})
        return {"Authorization": f"Bearer {r.json()['token']}"}

    eng, adm, view = map(login, ("eng", "adm", "view"))
    url = "/api/v1/map/network"
    line = {"type": "Feature", "geometry": {"type": "LineString", "coordinates": [[78, 15], [78.01, 15]]},
            "properties": {"code": "P" + n, "from_code": "A" + n, "to_code": "B" + n, "villages": "X, Y"}}
    body = {"source_ref": "Survey 1", "collection": {"type": "FeatureCollection", "features": [line]}}
    assert client.post(url + "/import", json=body, headers=view).status_code == 403
    bad = {**line, "properties": {"code": "Q" + n, "from_code": "NOPE"}}
    assert client.post(url + "/import", json={**body, "collection": {"type": "FeatureCollection", "features": [line, bad]}},
                       headers=eng).status_code == 409
    assert client.get(url, headers=eng).json() == [] or all(f["code"] != "P" + n for f in client.get(url, headers=eng).json())
    assert client.post(url + "/import", json=body, headers=eng).json()["added"] == 1
    assert client.post(url + "/import", json=body, headers=eng).json()["skipped_existing"] == ["P" + n]
    assert all(f["code"] != "P" + n for f in client.get(url, headers=view).json())
    row = next(f for f in client.get(url, headers=eng).json() if f["code"] == "P" + n)
    assert 1050 < row["length_m"] < 1100 and row["villages"] == ["X", "Y"]
    assert client.post(url + "/review", json={"ids": [row["id"]], "action": "verify"}, headers=eng).status_code == 403
    assert client.post(url + "/review", json={"ids": [row["id"]], "action": "verify"}, headers=adm).status_code == 200
    with psycopg.connect(URL, row_factory=psycopg.rows.dict_row) as c:
        assert ("A" + n, "B" + n) in verified_links(c)
    db.close_pool()
    config.get_settings.cache_clear()
