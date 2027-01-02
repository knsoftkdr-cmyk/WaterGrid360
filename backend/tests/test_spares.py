import io
import os
import uuid

import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from app.services.spares import SpareError, read_table

URL = os.environ.get("TEST_DATABASE_URL")


def test_file_needs_the_template_columns():
    with pytest.raises(SpareError):
        read_table(b"name,unit\nSeal,pcs\n", "x.csv")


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
        scheme, tenant = c.execute("select id::text, tenant_id from wg.scheme limit 1").fetchone()
        other = c.execute("insert into wg.tenant(code, name) values (%s,'x') returning id", (n,)).fetchone()[0]
        for name, role, t in (("op", "operator", tenant), ("eng", "engineer", tenant), ("adm", "admin", tenant), ("out", "admin", other)):
            c.execute("insert into wg.app_user(username, full_name, role, password_hash, must_change_password, tenant_id) "
                      "values (%s,%s,%s,%s,false,%s)", (name + n, name, role, hash_password("Passw0rd!x"), t))
    client = TestClient(create_app())

    def login(name):
        r = client.post("/api/v1/auth/login", json={"username": name + n, "password": "Passw0rd!x"})
        return {"Authorization": f"Bearer {r.json()['token']}"}

    op, eng, adm, out = map(login, ("op", "eng", "adm", "out"))
    base = "/api/v1/maintenance/spares"
    part = {"scheme_id": scheme, "name": "Seal " + n, "category": "Pump", "unit": "pcs", "location": "Store A", "quantity": 10, "min_stock": 3}
    assert client.post(f"{base}/parts", json=part, headers=op).status_code == 403
    pid = client.post(f"{base}/parts", json=part, headers=eng).json()["id"]
    assert client.post(f"{base}/parts", json=part, headers=eng).status_code == 409
    assert all(p["id"] != pid for p in client.get(base, headers=out).json()["parts"])

    ask = {"part_id": pid, "quantity": 8, "purpose": "other", "note": "Repair"}
    assert client.post(f"{base}/requests", json=ask, headers=eng).status_code == 201
    assert client.post(f"{base}/requests", json=ask, headers=eng).status_code == 409
    rid = next(q["id"] for q in client.get(base, headers=eng).json()["requests"] if q["part_id"] == pid)
    url = f"{base}/requests/{rid}"
    assert client.post(f"{url}/issue", json={"received_by": "Ravi"}, headers=eng).status_code == 409  # not approved
    assert client.post(f"{url}/decision", json={"approve": True}, headers=eng).status_code == 409  # own request
    assert client.post(f"{url}/decision", json={"approve": True}, headers=adm).status_code == 200
    qty = lambda: next(p for p in client.get(base, headers=eng).json()["parts"] if p["id"] == pid)
    assert qty()["quantity"] == 10  # approval does not deduct
    assert client.post(f"{url}/issue", json={"received_by": "Ravi"}, headers=eng).status_code == 200
    assert client.post(f"{url}/issue", json={"received_by": "Ravi"}, headers=eng).status_code == 409
    assert (qty()["quantity"], qty()["stock"]) == (2, "low")
    back = {"quantity": 3, "note": "Unused", "key": "return-" + n}
    assert client.post(f"{url}/return", json=back, headers=eng).status_code == 200
    assert client.post(f"{url}/return", json=back, headers=eng).status_code == 409  # same submission
    assert client.post(f"{url}/return", json={**back, "quantity": 9, "key": "other-key-" + n}, headers=eng).status_code == 409
    assert qty()["quantity"] == 5
    too_much = {"kind": "adjustment", "quantity": -9, "note": "count", "key": "adj-" + n + "x"}
    assert client.post(f"{base}/parts/{pid}/stock", json=too_much, headers=eng).status_code == 409
    history = [t for t in client.get(base, headers=eng).json()["history"] if t["name"] == part["name"]]
    assert [(t["kind"], t["previous"], t["remaining"]) for t in history] == [("returned", 2, 5), ("issued", 10, 2), ("received", 0, 10)]
    with psycopg.connect(URL) as c, pytest.raises(psycopg.errors.RaiseException):
        c.execute("delete from wg.spare_txn where part_id = %s", (pid,))

    csv = f"name,category,unit,quantity,location\nGasket {n},Pump,pcs,4,Store A\nSeal {n},Pump,pcs,1,Store A\n".encode()
    rows = client.post(f"{base}/import/preview", params={"scheme_id": scheme, "filename": "a.csv"}, content=csv, headers=eng).json()
    assert [bool(r["errors"]) for r in rows] == [False, True]
    assert client.post(f"{base}/import", json={"scheme_id": scheme, "rows": rows}, headers=eng).status_code == 409
    assert client.post(f"{base}/import", json={"scheme_id": scheme, "rows": rows[:1]}, headers=eng).json() == {"added": 1}
    sheet = load_workbook(io.BytesIO(client.get(f"{base}/export/inventory", headers=eng).content)).active
    assert any(f"Gasket {n}" == r[1] for r in sheet.iter_rows(values_only=True))
    db.close_pool()
    config.get_settings.cache_clear()
