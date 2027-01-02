"""Task 061, geotagging. The workflow tests use real sign-ins, the tenant role and PostGIS; they need TEST_DATABASE_URL."""

import base64
import io
import os
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from PIL import Image

SITE = "INTAKE"
PASSWORD = "Field-pass-2026"
USERS = {"lv_field": "operator", "lv_engineer": "engineer", "lv_dtu": "dtu_officer", "lv_admin": "admin", "lv_view": "viewer",
         "lv_outsider": "dtu_officer"}


def _photo(colour="blue") -> str:
    out = io.BytesIO()
    Image.new("RGB", (64, 48), colour).save(out, "JPEG")
    return base64.b64encode(out.getvalue()).decode()


def _capture(**changes) -> dict:
    return {"client_id": str(uuid.uuid4()), "lat": 14.81500, "lon": 78.22900, "accuracy_m": 6.5,
            "captured_at": datetime.now(timezone.utc).isoformat(), "note": "at the gate", "photos": [], **changes}


@pytest.fixture
def env(monkeypatch):
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL not set")
    import psycopg
    from psycopg.rows import dict_row

    from app.config import get_settings
    from app.db import close_pool
    from app.main import create_app
    from app.migrate import apply_migrations
    from app.services.auth import hash_password
    from app.services.registry_seed import seed_registry

    monkeypatch.setenv("DATABASE_URL", url)
    close_pool()
    get_settings.cache_clear()
    apply_migrations(url)
    with psycopg.connect(url, row_factory=dict_row, autocommit=True) as conn:
        seed_registry(conn)

        def clean():
            conn.execute("delete from wg.location_verification where submitted_by like 'lv\\_%'")
            conn.execute("delete from wg.app_user where username like 'lv\\_%'")
            conn.execute("delete from wg.tenant where code = 'LV-OTHER'")

        clean()
        before = conn.execute("select location, location_source, location_note, location_updated_by, location_updated_at"
                              " from wg.site where code = %s", (SITE,)).fetchone()
        tenant = conn.execute("select tenant_id from wg.scheme s join wg.site x on x.scheme_id = s.id where x.code = %s",
                              (SITE,)).fetchone()["tenant_id"]
        other = conn.execute("insert into wg.tenant(code, name) values ('LV-OTHER', 'Other') returning id").fetchone()["id"]
        for name, role in USERS.items():
            conn.execute("insert into wg.app_user(username, full_name, role, password_hash, must_change_password, tenant_id)"
                         " values (%s, %s, %s, %s, false, %s)",
                         (name, name, role, hash_password(PASSWORD), other if name == "lv_outsider" else tenant))
        app = create_app()

        def client(name) -> TestClient:
            c = TestClient(app)
            token = c.post("/api/v1/auth/login", json={"username": name, "password": PASSWORD}).json()["token"]
            c.headers["Authorization"] = f"Bearer {token}"
            return c

        yield client, conn, app
        conn.execute("update wg.site set location = %s, location_source = %s, location_note = %s, location_updated_by = %s,"
                     " location_updated_at = %s where code = %s", (*before.values(), SITE))
        clean()
    close_pool()
    get_settings.cache_clear()


def _position(client):
    d = client.get(f"/api/v1/sites/{SITE}/location-verifications").json()
    return d["status"], d["lat"], d["lon"]


URL = f"/api/v1/sites/{SITE}/location-verifications"


def test_capture_review_history_and_status(env):
    client, conn, _ = env
    field, dtu = client("lv_field"), client("lv_dtu")
    status, lat, lon = _position(field)
    assert status == "not_verified"

    sent = field.post(URL, json=_capture(photos=[_photo(), _photo("red")]))
    assert sent.status_code == 201, sent.text
    record = sent.json()
    assert record["status"] == "pending" and len(record["photo_ids"]) == 2 and record["accuracy_m"] == 6.5
    assert _position(field) == ("pending", lat, lon)  # nothing moves before approval
    assert next(s for s in dtu.get("/api/v1/map/sites").json() if s["code"] == SITE)["verification"] == "pending"
    picture = dtu.get(f"/api/v1/location-photos/{record['photo_ids'][0]}")
    assert picture.status_code == 200 and picture.content.startswith(b"\xff\xd8\xff")

    done = dtu.post(f"/api/v1/location-verifications/{record['id']}/review", json={"decision": "approve"})
    assert done.status_code == 200, done.text
    assert done.json()["replaced_lat"] == pytest.approx(lat) and done.json()["reviewed_by"] == "lv_dtu"
    status, new_lat, new_lon = _position(field)
    assert status == "verified" and new_lat == pytest.approx(14.815) and new_lon == pytest.approx(78.229)
    assert dtu.post(f"/api/v1/location-verifications/{record['id']}/review", json={"decision": "approve"}).status_code == 409

    second = field.post(URL, json=_capture(lat=14.9, lon=78.3)).json()
    review = f"/api/v1/location-verifications/{second['id']}/review"
    assert dtu.post(review, json={"decision": "reject", "note": "  "}).status_code == 422
    assert dtu.post(review, json={"decision": "reject", "note": "Taken from the road"}).status_code == 200
    d = field.get(URL).json()
    assert d["status"] == "verified" and d["lat"] == pytest.approx(14.815)  # the approved position stands
    assert [h["status"] for h in d["history"]] == ["rejected", "verified"]
    actions = {r["action"] for r in conn.execute("select action from wg.audit_log where actor like 'lv\\_%'")}
    assert {"submit location", "approve location", "reject location", "set location"} <= actions

    # a later hand correction is no longer the verified position
    admin = client("lv_admin")
    assert admin.patch(f"/api/v1/sites/{SITE}/location", json={"lat": 14.82, "lon": 78.23}).status_code == 200
    assert _position(field)[0] == "rejected"  # the latest review was a rejection


def test_rejected_first_capture_shows_rejected(env):
    client, _, _ = env
    field, dtu = client("lv_field"), client("lv_dtu")
    before = _position(field)
    record = field.post(URL, json=_capture()).json()
    dtu.post(f"/api/v1/location-verifications/{record['id']}/review", json={"decision": "reject", "note": "Wrong place"})
    assert _position(field) == ("rejected", before[1], before[2])


def test_repeated_and_simultaneous_uploads_make_one_record(env):
    client, conn, _ = env
    field = client("lv_field")
    body = _capture(photos=[_photo(), _photo()])  # the same photo twice is stored once
    with ThreadPoolExecutor(4) as pool:
        replies = list(pool.map(lambda _: field.post(URL, json=body), range(4)))
    assert sorted(r.status_code for r in replies) == [200, 200, 200, 201]
    assert len({r.json()["id"] for r in replies}) == 1 and len(replies[0].json()["photo_ids"]) == 1
    assert client("lv_engineer").post(URL, json=body).status_code == 409  # someone else cannot reuse the ID
    n = conn.execute("select count(*) as n from wg.location_verification where client_id = %s", (body["client_id"],))
    assert n.fetchone()["n"] == 1


def test_permissions_and_tenant_isolation(env):
    client, _, app = env
    field, viewer, dtu = client("lv_field"), client("lv_view"), client("lv_dtu")
    assert TestClient(app).get(URL).status_code == 401
    assert viewer.post(URL, json=_capture()).status_code == 403
    assert dtu.post(URL, json=_capture()).status_code == 403
    record = field.post(URL, json=_capture(photos=[_photo()])).json()
    review = f"/api/v1/location-verifications/{record['id']}/review"
    for who in (field, viewer, client("lv_engineer")):
        assert who.post(review, json={"decision": "approve"}).status_code == 403
    outsider = client("lv_outsider")
    assert outsider.get(URL).status_code == 404
    assert outsider.post(review, json={"decision": "approve"}).status_code == 404
    assert outsider.get(f"/api/v1/location-photos/{record['photo_ids'][0]}").status_code == 404
    admin = client("lv_admin")
    own = admin.post(URL, json=_capture()).json()
    refused = admin.post(f"/api/v1/location-verifications/{own['id']}/review", json={"decision": "approve"})
    assert refused.status_code == 403  # nobody approves their own capture


@pytest.mark.parametrize("change", [
    {"lat": 17.49, "lon": 78.40}, {"accuracy_m": 900}, {"accuracy_m": -1}, {"client_id": "x"},
    {"captured_at": "2026-12-28T10:00:00"},  # no time zone
    {"captured_at": (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()},
    {"photos": ["not base64!"]}, {"photos": [base64.b64encode(b"<html>").decode()]}, {"photos": ["a"] * 4},
])
def test_bad_captures_are_refused(env, change):
    client, _, _ = env
    assert client("lv_field").post(URL, json=_capture(**change)).status_code == 422
