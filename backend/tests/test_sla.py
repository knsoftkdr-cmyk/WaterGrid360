"""WG-032 SLA and escalation engine. Database tests need TEST_DATABASE_URL (a disposable database)."""
import os
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.services.maintenance import today_ist
from app.services.sla import SlaRepo, evaluate

NOW = datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc)


def _item(**kw):
    base = dict(kind="incident", response_due=None, responded_at=None, resolved_at=None, warn_minutes=60,
                escalate_after_minutes=30, escalate_admin_after_minutes=120,
                resolution_due=NOW + timedelta(hours=5))
    return {**base, **kw}


def test_status_rules():
    assert evaluate(_item(), NOW)["status"] == "on_track"
    assert evaluate(_item(resolution_due=NOW + timedelta(minutes=45)), NOW)["status"] == "due_soon"
    late = evaluate(_item(resolution_due=NOW - timedelta(minutes=10)), NOW)
    assert late["status"] == "overdue" and late["escalate_1_at"] == NOW + timedelta(minutes=20)
    assert evaluate(_item(resolution_due=NOW - timedelta(minutes=31)), NOW)["status"] == "breached"
    # a missed response counts even if the resolution deadline is far away, until someone responds
    miss = _item(response_due=NOW - timedelta(minutes=40))
    assert evaluate(miss, NOW)["status"] == "breached" and evaluate(miss, NOW)["deadline_kind"] == "response"
    assert evaluate({**miss, "responded_at": NOW - timedelta(minutes=1)}, NOW)["status"] == "on_track"
    done = _item(resolved_at=NOW - timedelta(hours=1), resolution_due=NOW)
    assert evaluate(done, NOW)["status"] == "met"
    assert evaluate({**done, "resolution_due": NOW - timedelta(hours=2)}, NOW)["status"] == "breached"


@pytest.fixture
def env():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL not set")
    import psycopg
    from psycopg.rows import dict_row

    from app.api.deps import active_user, current_user, get_maintenance_repo, get_sla_repo
    from app.main import create_app
    from app.migrate import apply_migrations
    from app.services.auth import User
    from app.services.maintenance import MaintenanceRepo
    from app.services.registry_seed import seed_registry

    apply_migrations(url)
    with psycopg.connect(url, row_factory=dict_row, autocommit=True) as conn:
        seed_registry(conn)
        conn.execute("truncate wg.sla_escalation, wg.maintenance_record, wg.maintenance_schedule cascade")
        conn.execute("delete from wg.notification")
        for name, role in (("sla_tech", "operator"), ("sla_eng", "engineer"), ("sla_admin", "admin")):
            conn.execute("insert into wg.app_user(username, full_name, role, password_hash) values (%s, %s, %s, 'x')"
                         " on conflict do nothing", (name, name, role))
        device = conn.execute("select code from wg.device order by code limit 1").fetchone()["code"]
        app = create_app()
        app.dependency_overrides[get_sla_repo] = lambda: SlaRepo(conn)
        app.dependency_overrides[get_maintenance_repo] = lambda: MaintenanceRepo(conn)

        def as_user(name, *permissions):
            user = User("00000000-0000-0000-0000-000000000000", name, name, "test", "Test", False, set(permissions))
            app.dependency_overrides[active_user] = app.dependency_overrides[current_user] = lambda: user
            return TestClient(app)

        yield as_user, device, conn


def _incident(conn, device, severity, age, *, assigned=True, title="Pump fault"):
    """An incident that was opened `age` ago. Assigned ones were assigned and acknowledged straight away."""
    from app.services.incident_repo import IncidentRepo
    inc = IncidentRepo(conn).create(title=title, severity=severity, category="equipment", actor="sla_eng",
                                    device_code=device, assigned_to="sla_tech" if assigned else None)
    conn.execute("update wg.incident set created_at = now() - %s, level_since = now() - %s where ref = %s",
                 (age, age, inc["ref"]))
    if assigned:
        conn.execute("update wg.incident set acknowledged_by = 'sla_tech', acknowledged_at = created_at where ref = %s",
                     (inc["ref"],))
    conn.execute("update wg.incident_event set at = now() - %s where incident_id = %s", (age, inc["id"]))
    return inc


def _mine(conn, kind, ref):
    return conn.execute("select username, kind from wg.notification where title like %s and kind = %s order by 1",
                        (f"%{ref}%", kind)).fetchall()


def test_warning_overdue_and_escalation_happen_once(env):
    _, device, conn = env
    repo = SlaRepo(conn)
    # critical: respond in 15 min, resolve in 4 h, warn 1 h before. Opened 3.5 h ago and already responded to.
    soon = _incident(conn, device, "critical", timedelta(hours=3, minutes=30))
    repo.run()
    repo.run()
    assert [(n["username"]) for n in _mine(conn, "sla_warning", soon["ref"])] == ["sla_tech"]
    assert not _mine(conn, "sla_overdue", soon["ref"])

    # 6 h old: 2 h past the 4 h deadline, grace is 60 min, so breached and escalated to the supervisor level
    # (nobody has that role here, so its fallback, the engineer, is told)
    late = _incident(conn, device, "critical", timedelta(hours=6), title="Valve stuck")
    first = repo.run()
    assert first["escalations"] >= 1
    again = repo.run()
    assert again["escalations"] == 0
    rows = conn.execute("select level, notified from wg.sla_escalation where item_ref = %s", (late["ref"],)).fetchall()
    assert [r["level"] for r in rows] == [2] and "sla_eng" in rows[0]["notified"]
    told = [n["username"] for n in _mine(conn, "escalated", late["ref"])]
    assert "sla_eng" in told and len(told) == len(set(told))  # once each, however often the engine runs
    assert len(_mine(conn, "sla_overdue", late["ref"])) == 1
    events = conn.execute("select count(*) n from wg.incident_event where incident_id = %s and action like 'escalated to %%'",
                          (late["id"],)).fetchone()["n"]
    assert events == 1

    # the next step (operations manager, or an administrator) comes 4 h after the first, not in the same run
    older = _incident(conn, device, "critical", timedelta(hours=10), title="Tank leak")
    repo.run()
    repo.run()
    conn.execute("update wg.incident set level_since = now() - interval '5 hours' where ref = %s", (older["ref"],))
    repo.run()
    repo.run()
    levels = conn.execute("select level, notified from wg.sla_escalation where item_ref = %s order by level",
                          (older["ref"],)).fetchall()
    assert [r["level"] for r in levels] == [2, 3] and "sla_admin" in levels[1]["notified"]


def test_unanswered_incident_escalates_on_response_deadline(env):
    _, device, conn = env
    repo = SlaRepo(conn)
    inc = _incident(conn, device, "high", timedelta(hours=4), assigned=False, title="Unowned fault")
    item = next(i for i in repo.open_items() if i["ref"] == inc["ref"])
    assert item["status"] == "breached" and item["deadline_kind"] == "response"
    repo.run()
    esc = conn.execute("select reason from wg.sla_escalation where item_ref = %s", (inc["ref"],)).fetchall()
    assert [e["reason"] for e in esc] == ["response"]
    assert conn.execute("select count(*) n from wg.notification where kind = 'sla_overdue' and title like %s",
                        (f"%{inc['ref']}%",)).fetchone()["n"] == 0  # nobody to tell: it has no owner


def test_work_orders_and_maintenance_are_tracked(env):
    as_user, device, conn = env
    from app.services.incident_repo import IncidentRepo
    repo = SlaRepo(conn)
    inc = _incident(conn, device, "low", timedelta(hours=1), title="Low fault")
    wo = IncidentRepo(conn).add_work_order(inc["ref"], "sla_eng", "Check cable", "sla_tech",
                                           datetime.now(timezone.utc) - timedelta(minutes=5))["work_orders"][0]
    item = next(i for i in repo.open_items(kind="work_order") if i["ref"] == wo["ref"])
    assert item["status"] == "overdue"  # its own due date was 5 minutes ago

    eng = as_user("sla_eng", "incident.work", "incident.assign", "incident.approve")
    sched = eng.post("/api/v1/maintenance/schedules", json={
        "device_code": device, "title": "Service pump", "interval_days": 30, "priority": "critical",
        "next_due": str(today_ist() - timedelta(days=2)), "assigned_to": "sla_tech"}).json()
    m = next(i for i in repo.open_items(kind="maintenance") if i["ref"] == sched["ref"])
    assert m["level"] == "critical" and m["status"] == "breached"  # 1 day allowed after the due date, 2 passed
    # work done and submitted stops the clock; an approved, completed round counts as met
    op = as_user("sla_tech", "incident.work")
    due = str(today_ist() - timedelta(days=2))
    rec = op.post(f"/api/v1/maintenance/schedules/{sched['id']}/complete", json={
        "due_on": due, "performed_on": str(today_ist()), "outcome": "completed", "notes": "Serviced and tested"}).json()
    assert not [i for i in repo.open_items(kind="maintenance") if i["ref"] == sched["ref"]]
    summary = repo.summary(30)
    assert summary["by_kind"]["maintenance"]["late"] >= 1  # finished, but after its deadline
    assert rec["record_ref"]


def test_policy_changes_are_admin_only_and_validated(env):
    as_user, _, conn = env
    body = {"response_minutes": 30, "resolution_minutes": 600, "warn_minutes": 90,
            "escalate_after_minutes": 45, "escalate_admin_after_minutes": 200}
    url = "/api/v1/sla/policies/incident/medium"
    assert as_user("sla_eng", "incident.assign").put(url, json=body).status_code == 403
    admin = as_user("sla_admin", "sla.manage")
    assert admin.put(url, json=body).json()["resolution_minutes"] == 600
    assert admin.put(url, json={**body, "response_minutes": 700}).status_code == 422
    assert admin.put(url, json={**body, "warn_minutes": 600}).status_code == 422
    assert admin.put("/api/v1/sla/policies/work_order/low", json=body).status_code == 422  # no response deadline there
    assert admin.put("/api/v1/sla/policies/nothing/low", json=body).status_code == 404
    assert conn.execute("select count(*) n from wg.audit_log where entity = 'sla' and action = 'policy changed'"
                        ).fetchone()["n"] >= 1
    assert any(p["kind"] == "incident" for p in as_user("sla_tech").get("/api/v1/sla/policies").json())
    conn.execute("update wg.sla_policy set response_minutes = 240, resolution_minutes = 4320, warn_minutes = 720,"
                 " escalate_after_minutes = 240, escalate_admin_after_minutes = 1440"
                 " where kind = 'incident' and level = 'medium'")


def test_dashboard_endpoints_and_tenant_isolation(env):
    as_user, device, conn = env
    inc = _incident(conn, device, "critical", timedelta(hours=6), title="Dashboard fault")
    SlaRepo(conn).run()
    client = as_user("sla_eng", "incident.work")
    assert any(i["ref"] == inc["ref"] and i["status"] == "breached" for i in client.get("/api/v1/sla/items").json())
    assert client.get("/api/v1/sla/items", params={"status": "breached", "kind": "incident"}).status_code == 200
    assert client.get("/api/v1/sla/summary", params={"days": 7}).json()["counts"]["breached"] >= 1
    assert any(e["item_ref"] == inc["ref"] for e in client.get("/api/v1/sla/escalations").json())

    own = str(conn.execute("select id from wg.tenant order by created_at limit 1").fetchone()["id"])
    try:
        conn.execute("set role wg_tenant_app")
        conn.execute("select set_config('wg.tenant_id', %s, false)", (own,))
        assert any(i["ref"] == inc["ref"] for i in client.get("/api/v1/sla/items").json())
        conn.execute("select set_config('wg.tenant_id', '00000000-0000-0000-0000-000000000009', false)")
        assert client.get("/api/v1/sla/items").json() == []
        assert client.get("/api/v1/sla/escalations").json() == []
        assert client.get("/api/v1/sla/policies").status_code == 200  # shared settings
    finally:
        conn.execute("reset role")
