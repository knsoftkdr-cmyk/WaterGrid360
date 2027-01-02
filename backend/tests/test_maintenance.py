"""WG-030 preventive maintenance. Database tests need TEST_DATABASE_URL (a disposable database)."""
import os
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.services import mailer
from app.services.maintenance import MaintenanceRepo, due_state, run_due, send_emails, today_ist


def test_due_state():
    t = date(2026, 12, 21)
    assert due_state(t - timedelta(1), True, t) == "overdue"
    assert due_state(t, True, t) == "due_soon"
    assert due_state(t + timedelta(7), True, t) == "due_soon"
    assert due_state(t + timedelta(8), True, t) == "scheduled"
    assert due_state(t - timedelta(1), False, t) == "paused"


def small_photo(kind: str) -> bytes:
    """A real photo: uploads are checked, so made-up bytes are refused."""
    import io

    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (4, 4), "blue").save(out, kind)
    return out.getvalue()


@pytest.fixture
def env():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL not set")
    import psycopg
    from psycopg.rows import dict_row

    from app.api.deps import active_user, current_user, get_maintenance_repo
    from app.main import create_app
    from app.migrate import apply_migrations
    from app.services.auth import User
    from app.services.registry_seed import seed_registry

    apply_migrations(url)
    with psycopg.connect(url, row_factory=dict_row, autocommit=True) as conn:
        seed_registry(conn)
        conn.execute("truncate wg.maintenance_record, wg.maintenance_schedule cascade")
        for name, role in (("pm_eng", "engineer"), ("pm_boss", "engineer"), ("pm_op", "operator")):
            conn.execute("insert into wg.app_user(username, full_name, role, password_hash, email) values (%s, %s, %s, 'x', %s)"
                         " on conflict do nothing", (name, name, role, f"{name}@example.com"))
        device = conn.execute("select code from wg.device order by code limit 1").fetchone()["code"]
        app = create_app()
        app.dependency_overrides[get_maintenance_repo] = lambda: MaintenanceRepo(conn)

        def as_user(name, *permissions):
            user = User("00000000-0000-0000-0000-000000000000", name, name, "test", "Test", False, set(permissions))
            app.dependency_overrides[active_user] = app.dependency_overrides[current_user] = lambda: user
            return TestClient(app)

        yield as_user, device, conn


BASE = "/api/v1/maintenance"
PNG = small_photo("PNG")
ENG = ("incident.work", "incident.assign", "incident.approve")


def _plan(as_user, device, due, owner="pm_op"):
    r = as_user("pm_eng", *ENG).post(f"{BASE}/schedules", json={
        "device_code": device, "title": "Clean sensor", "interval_days": 30, "next_due": str(due), "assigned_to": owner})
    assert r.status_code == 201, r.text
    return r.json()


def _count(conn, sql):
    return conn.execute(f"select count(*) n from {sql}").fetchone()["n"]


def test_work_orders_and_notifications_are_raised_once(env):
    as_user, device, conn = env
    today = today_ist()
    s = _plan(as_user, device, today + timedelta(3))
    assert s["work_order_ref"] is None  # not due yet
    assert run_due(conn) == {"work_orders": 0, "notifications": 0}  # "upcoming" was sent on creation
    eng = as_user("pm_eng", *ENG)
    moved = eng.patch(f"{BASE}/schedules/{s['id']}", json={"next_due": str(today - timedelta(1))}).json()
    assert moved["work_order_ref"]
    run_due(conn)
    wo = conn.execute("select assigned_to from wg.work_order where maintenance_schedule_id = %s", (s["id"],)).fetchall()
    assert [w["assigned_to"] for w in wo] == ["pm_op"]
    kinds = [n["kind"] for n in as_user("pm_op", "incident.work").get(f"{BASE}/notifications").json()]
    assert sorted(kinds) == ["overdue", "upcoming"]
    eng = as_user("pm_eng", *ENG)
    assert eng.patch(f"{BASE}/schedules/{s['id']}", json={"active": False}).json()["work_order_ref"] is None


def test_submit_return_resubmit_approve(env):
    as_user, device, conn = env
    today = today_ist()
    s = _plan(as_user, device, today)
    work = {"due_on": str(today), "performed_on": str(today), "outcome": "completed", "notes": "Cleaned the probe"}
    op = as_user("pm_op", "incident.work")
    first = op.post(f"{BASE}/schedules/{s['id']}/complete", json=work).json()
    assert first["next_due"] == str(today)  # submitting moves nothing
    assert op.post(f"{BASE}/schedules/{s['id']}/complete", json=work).status_code == 409
    ref = first["record_ref"]
    png = {"content-type": "image/png"}
    assert op.post(f"{BASE}/records/{ref}/files?filename=a.png", content=b"not a png", headers=png).status_code == 415
    assert op.post(f"{BASE}/records/{ref}/files?filename=a.png", content=PNG, headers=png).status_code == 201
    assert op.post(f"{BASE}/records/{ref}/review", json={"approve": True}).status_code == 403
    assert as_user("pm_op", *ENG).post(f"{BASE}/records/{ref}/review", json={"approve": True}).status_code == 409
    boss = as_user("pm_boss", *ENG)
    assert boss.post(f"{BASE}/records/{ref}/review", json={"approve": False}).status_code == 409  # needs a note
    assert boss.post(f"{BASE}/records/{ref}/review", json={"approve": False, "note": "Add a photo"}).status_code == 200
    assert boss.get(f"{BASE}/schedules").json()[0]["next_due"] == str(today)
    op = as_user("pm_op", "incident.work")
    assert op.post(f"{BASE}/records/{ref}/files?filename=b.png", content=PNG, headers=png).status_code == 409
    second = op.post(f"{BASE}/schedules/{s['id']}/complete", json=work).json()["record_ref"]
    boss = as_user("pm_boss", *ENG)
    assert boss.post(f"{BASE}/records/{second}/review", json={"approve": True}).status_code == 200
    assert boss.post(f"{BASE}/records/{second}/review", json={"approve": True}).status_code == 409
    assert boss.get(f"{BASE}/schedules").json()[0]["next_due"] == str(today + timedelta(30))
    assert conn.execute("select status, done_by from wg.work_order where maintenance_schedule_id = %s",
                        (s["id"],)).fetchone() == {"status": "done", "done_by": "pm_op"}
    old = [h for h in boss.get(f"{BASE}/history").json() if h["ref"] == ref][0]
    assert old["review_status"] == "returned"
    assert boss.get(f"{BASE}/files/{old['files'][0]['id']}").content == PNG


def test_emails_are_sent_once(env, monkeypatch):
    as_user, device, conn = env
    _plan(as_user, device, today_ist())
    sent = []
    monkeypatch.setattr(mailer, "configured", lambda: True)
    monkeypatch.setattr(mailer, "send", lambda to, subject, text: sent.append(to))
    assert send_emails(conn) == 1 and send_emails(conn) == 0
    assert sent == ["pm_op@example.com"]


def test_completed_work_orders_appear_in_history(env):
    as_user, device, conn = env
    from app.services.incident_repo import IncidentRepo
    incidents = IncidentRepo(conn)
    inc = incidents.create(title="Sensor fault", severity="low", category="equipment", actor="eng", device_code=device)
    inc = incidents.add_work_order(inc["ref"], "eng", "Check cable", None, None)
    incidents.finish_work_order(inc["work_orders"][0]["ref"], "eng", "done", "Cable joint was remade")
    history = as_user("eng").get("/api/v1/maintenance/history", params={"device": device}).json()
    assert any(h["source"] == "work_order" and h["incident_ref"] == inc["ref"] for h in history)


def test_other_tenant_sees_and_changes_nothing(env):
    """Runs under the restricted role from 0023, the way real requests do."""
    as_user, device, conn = env
    eng = as_user("eng", *ENG)
    body = {"device_code": device, "title": "Clean sensor", "interval_days": 30, "next_due": str(today_ist())}
    assert eng.post("/api/v1/maintenance/schedules", json=body).status_code == 201
    rec = eng.post("/api/v1/maintenance/records", json={"device_code": device, "title": "Fuse", "performed_on": str(today_ist()),
                   "outcome": "completed", "notes": "Fuse was replaced"}).json()["ref"]
    assert eng.post("/api/v1/maintenance/schedules", json={**body, "assigned_to": "nobody"}).status_code == 422
    own = str(conn.execute("select s.tenant_id id from wg.device d join wg.site t on t.id = d.site_id join wg.scheme s on s.id = t.scheme_id where d.code = %s", (device,)).fetchone()["id"])
    try:
        conn.execute("set role wg_tenant_app")
        conn.execute("select set_config('wg.tenant_id', %s, false)", (own,))
        assert len(eng.get("/api/v1/maintenance/schedules").json()) == 1
        # writes made through the restricted role must be permitted by the grants
        other = as_user("pm_boss", *ENG)
        png = {"content-type": "image/png"}
        assert eng.post(f"{BASE}/schedules", json={**body, "title": "Second task"}).status_code == 201
        assert other.post(f"{BASE}/records/{rec}/review", json={"approve": True}).status_code == 200
        assert other.post(f"{BASE}/notifications/read").status_code == 200
        eng = as_user("eng", *ENG)
        conn.execute("select set_config('wg.tenant_id', '00000000-0000-0000-0000-000000000009', false)")
        assert eng.get("/api/v1/maintenance/schedules").json() == []
        assert eng.get("/api/v1/maintenance/history").json() == []
        assert eng.post(f"{BASE}/records/{rec}/review", json={"approve": True}).status_code == 404
        assert eng.post("/api/v1/maintenance/schedules", json=body).status_code == 404
    finally:
        conn.execute("reset role")
