"""P1 emergency escalation. Database tests need TEST_DATABASE_URL (a disposable database)."""
import json
import os
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.services.escalation import is_equipment_control, next_step

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
POLICY = {"response_minutes": 15, "resolution_minutes": 240, "escalate_after_minutes": 60,
          "escalate_admin_after_minutes": 120}
RULE = {"start_level": 1, "max_level": 3, "level2_ack_minutes": 30}


def _inc(**kw):
    return {**dict(status="open", escalation_level=1, level_since=NOW, created_at=NOW, acknowledged_at=None), **kw}


def test_timer_rules():
    m = lambda n: NOW + timedelta(minutes=n)  # noqa: E731
    assert next_step(_inc(), POLICY, RULE) == (m(15), "response")
    assert next_step(_inc(escalation_level=2), POLICY, RULE) == (m(30), "response")
    # acknowledged: the resolution SLA plus its grace
    assert next_step(_inc(acknowledged_at=m(5)), POLICY, RULE) == (m(300), "resolution")
    # acknowledged very late: the person still gets the grace time
    assert next_step(_inc(acknowledged_at=m(900)), POLICY, RULE) == (m(960), "resolution")
    # once escalated for resolution, the repeat interval applies
    assert next_step(_inc(acknowledged_at=m(5), escalation_level=2, level_since=m(300)), POLICY, RULE,
                     "resolution") == (m(420), "resolution")
    for stopped in ("pending_approval", "closed"):
        assert next_step(_inc(status=stopped), POLICY, RULE) is None
    assert next_step(_inc(escalation_level=3), POLICY, RULE) is None
    assert next_step(_inc(escalation_level=2), POLICY, {**RULE, "max_level": 2}) is None


@pytest.mark.parametrize("text,expected", [
    ("Restart pump 2 after inspection", True), ("Close the outlet valve", True), ("Switch off chlorine dosing", True),
    ("Increase the chlorine dose", True), ("Turn the standby motor on", True), ("Pump off", True),
    ("Check the flow meter or a closed valve", False), ("Take a manual chlorine sample", False),
    ("Check that the pumps are running", False), ("Inspect the starter panel", False),
])
def test_equipment_control_detection(text, expected):
    assert is_equipment_control(text) is expected


USERS = (("esc_op", "operator"), ("esc_op2", "operator"), ("esc_sup", "supervisor"), ("esc_ops", "ops_manager"),
         ("esc_eng", "engineer"), ("esc_admin", "admin"))


class FakeLLM:
    def __call__(self, payload):
        answer = {"summary": "Verify the reading first.", "safety_note": "", "actions": [
            {"action": "Stop the high lift pump", "why": "protect consumers", "priority": "immediate",
             "equipment_control": False},  # the model says no: the code must still ask for approval
            {"action": "Take a sample", "why": "confirm", "priority": "soon", "equipment_control": False}]}
        return {"candidates": [{"content": {"parts": [{"text": json.dumps(answer)}]}}], "usageMetadata": {}}


@pytest.fixture
def env():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL not set")
    import psycopg
    from psycopg.rows import dict_row

    from app.api import agents as agents_api
    from app.api.deps import active_user, current_user, get_alert_repo, get_incident_repo, get_sla_repo
    from app.main import create_app
    from app.migrate import apply_migrations
    from app.services.alerts import AlertRepo
    from app.services.auth import AuthRepo, User
    from app.services.incident_repo import IncidentRepo
    from app.services.registry_seed import seed_registry
    from app.services.sla import SlaRepo

    apply_migrations(url)
    with psycopg.connect(url, row_factory=dict_row, autocommit=True) as conn:
        seed_registry(conn)
        conn.execute("truncate wg.sla_escalation, wg.work_order, wg.incident cascade")
        conn.execute("delete from wg.notification")
        conn.execute("delete from wg.app_user where username like 'sla\\_%' or username like 'esc\\_%'")
        others = [r["id"] for r in conn.execute("select id from wg.app_user where active")]
        conn.execute("update wg.app_user set active = false where id = any(%s)", (others,))
        for name, role in USERS:
            conn.execute("insert into wg.app_user(username, full_name, role, password_hash) values (%s,%s,%s,'x')",
                         (name, name, role))
        device = conn.execute("select code from wg.device order by code limit 1").fetchone()["code"]
        app = create_app()
        app.dependency_overrides[get_incident_repo] = lambda: IncidentRepo(conn)
        app.dependency_overrides[get_sla_repo] = lambda: SlaRepo(conn)
        app.dependency_overrides[get_alert_repo] = lambda: AlertRepo(conn)
        app.dependency_overrides[agents_api.get_conn] = lambda: conn
        app.dependency_overrides[agents_api.get_llm] = lambda: (FakeLLM(), "fake")
        app.dependency_overrides[agents_api.get_verifier] = lambda: None
        client = TestClient(app)

        def as_user(name):
            u = AuthRepo(conn)
            role = conn.execute("select role from wg.app_user where username = %s", (name,)).fetchone()["role"]
            perms = {r["permission"] for r in u.conn.execute(
                "select permission from wg.role_permission where role = %s", (role,))}
            user = User("00000000-0000-0000-0000-000000000000", name, name, role, role, False, perms)
            app.dependency_overrides[active_user] = app.dependency_overrides[current_user] = lambda: user
            return client

        yield as_user, device, conn
        conn.execute("truncate wg.sla_escalation, wg.work_order, wg.incident cascade")
        conn.execute("delete from wg.notification")
        conn.execute("delete from wg.app_user where username like 'esc\\_%'")
        conn.execute("update wg.app_user set active = true where id = any(%s)", (others,))


def _new(as_user, device, severity="critical", **kw):
    r = as_user("esc_eng").post("/api/v1/incidents", json={"title": "Chlorine low", "severity": severity,
                                "category": "water_quality", "device_code": device, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def _age(conn, inc, minutes):
    """Move the incident's clocks into the past."""
    d = timedelta(minutes=minutes)
    conn.execute("update wg.incident set created_at = created_at - %s, level_since = level_since - %s,"
                 " acknowledged_at = acknowledged_at - %s where id = %s", (d, d, d, inc["id"]))


def _told(conn, inc, kind):
    return [r["username"] for r in conn.execute(
        "select username from wg.notification where incident_id = %s and kind = %s order by username",
        (inc["id"], kind))]


def _run(conn):
    from app.services.sla import SlaRepo
    return SlaRepo(conn).run()


def _steps(as_user, inc):
    got = as_user("esc_eng").get(f"/api/v1/incidents/{inc['ref']}").json()
    return got, [(e["level"], e["reason"], e["escalated_by"]) for e in got["escalations"]]


def test_unacknowledged_incident_climbs_one_level_per_window(env):
    as_user, device, conn = env
    inc = _new(as_user, device)
    assert inc["escalation"]["level_name"] == "Operator" and inc["escalation"]["next_reason"] == "response"
    # critical also tells the level above for information
    assert _told(conn, inc, "incident_new") == ["esc_op", "esc_op2", "esc_sup"]
    _run(conn)
    assert _steps(as_user, inc)[1] == []
    _age(conn, inc, 600)                      # long overdue: still only one level per run
    _run(conn)
    _run(conn)
    assert _steps(as_user, inc)[1] == [(2, "response", None)]
    assert "esc_sup" in _told(conn, inc, "escalated")
    _age(conn, inc, 16)
    _run(conn)
    _run(conn)
    got, steps = _steps(as_user, inc)
    assert steps == [(2, "response", None), (3, "response", None)]
    assert got["escalation"]["level_name"] == "Operations Manager" and got["escalation"]["next_at"] is None
    n = conn.execute("select count(*) n from wg.notification where incident_id = %s", (inc["id"],)).fetchone()["n"]
    _run(conn)
    assert conn.execute("select count(*) n from wg.notification where incident_id = %s",
                        (inc["id"],)).fetchone()["n"] == n


def test_acknowledge_then_resolution_sla_then_resolve_stops_timers(env):
    as_user, device, conn = env
    inc = _new(as_user, device)
    got = as_user("esc_op").post(f"/api/v1/incidents/{inc['ref']}/actions", json={"action": "acknowledge"}).json()
    assert got["acknowledged_by"] == "esc_op" and got["assigned_to"] == "esc_op" and got["status"] == "assigned"
    assert as_user("esc_sup").post(f"/api/v1/incidents/{inc['ref']}/actions",
                                   json={"action": "acknowledge"}).status_code == 409
    assert as_user("esc_op2").post(f"/api/v1/incidents/{inc['ref']}/actions",
                                   json={"action": "acknowledge"}).status_code == 403
    _age(conn, inc, 200)                      # past the response window, inside the resolution SLA
    _run(conn)
    assert _steps(as_user, inc)[1] == []
    _age(conn, inc, 110)                      # 240 min SLA + 60 grace passed
    _run(conn)
    _run(conn)
    assert _steps(as_user, inc)[1] == [(2, "resolution", None)]

    op = as_user("esc_op")
    url = f"/api/v1/incidents/{inc['ref']}"
    op.post(url + "/actions", json={"action": "start"})
    op.post(url + "/evidence", json={"kind": "note", "description": "DPD test 0.8 mg/L"})
    done = op.post(url + "/actions", json={"action": "submit", "resolution": "Cleaned the probe"}).json()
    assert done["status"] == "pending_approval" and done["escalation"]["stopped"]
    assert not conn.execute("select 1 from wg.notification where incident_id = %s and kind = 'escalated'"
                            " and read_at is null", (inc["id"],)).fetchone()
    _age(conn, inc, 10000)
    _run(conn)
    assert len(_steps(as_user, inc)[1]) == 1
    assert as_user("esc_sup").post(url + "/escalate", json={"from_level": 2, "note": "too late"}).status_code == 409
    closed = as_user("esc_sup").post(url + "/actions", json={"action": "approve"}).json()
    assert closed["status"] == "closed"
    # reopening starts a fresh round
    again = as_user("esc_sup").post(url + "/actions", json={"action": "reopen", "note": "fault is back"}).json()
    assert again["escalation"]["level"] == 1 and again["acknowledged_at"] is None


def test_manual_escalation_history_and_no_duplicates(env):
    as_user, device, conn = env
    inc = _new(as_user, device, "high")
    url = f"/api/v1/incidents/{inc['ref']}/escalate"
    assert as_user("esc_op").post(url, json={"from_level": 1, "note": "  "}).status_code in (409, 422)
    got = as_user("esc_op").post(url, json={"from_level": 1, "note": "Need help on site"}).json()
    assert got["escalation_level"] == 2
    step = got["escalations"][0]
    assert step["escalated_by"] == "esc_op" and step["note"] == "Need help on site" and step["created_at"]
    assert step["notified"] == ["esc_sup"]
    assert as_user("esc_op").post(url, json={"from_level": 1, "note": "double click"}).status_code == 409
    assert as_user("esc_sup").post(url, json={"from_level": 2, "note": "call the manager"}).status_code == 200
    assert as_user("esc_sup").post(url, json={"from_level": 3, "note": "higher"}).status_code == 409
    assert _told(conn, inc, "escalated") == ["esc_ops", "esc_sup"]


def test_settings_are_admin_only_and_used(env):
    as_user, device, conn = env
    body = {"start_level": 2, "max_level": 3, "level2_ack_minutes": 5, "notify_next_level": False}
    assert as_user("esc_ops").put("/api/v1/sla/escalation-rules/medium", json=body).status_code == 403
    admin = as_user("esc_admin")
    assert admin.put("/api/v1/sla/escalation-rules/medium", json={**body, "max_level": 1}).status_code == 422
    assert admin.put("/api/v1/sla/escalation-levels/2", json={"name": "Shift lead", "role": "viewer",
                     "fallback_role": "engineer"}).status_code == 422  # a viewer cannot acknowledge
    try:
        assert admin.put("/api/v1/sla/escalation-rules/medium", json=body).status_code == 200
        assert admin.put("/api/v1/sla/escalation-levels/2", json={"name": "Shift lead", "role": "supervisor",
                         "fallback_role": "engineer"}).status_code == 200
        inc = _new(as_user, device, "medium")
        assert inc["escalation"]["level"] == 2 and inc["escalation"]["level_name"] == "Shift lead"
        assert _told(conn, inc, "incident_new") == ["esc_sup"]
    finally:
        admin = as_user("esc_admin")
        admin.put("/api/v1/sla/escalation-rules/medium", json={**body, "start_level": 1, "level2_ack_minutes": 240})
        admin.put("/api/v1/sla/escalation-levels/2", json={"name": "Supervisor", "role": "supervisor",
                  "fallback_role": "engineer"})


def test_equipment_work_needs_a_second_persons_approval(env):
    import psycopg
    as_user, device, conn = env
    inc = _new(as_user, device)
    url = f"/api/v1/incidents/{inc['ref']}/work-orders"
    wo = as_user("esc_eng").post(url, json={"task": "Restart pump 2"}).json()["work_orders"][0]
    assert wo["equipment_control"] and wo["approval_status"] == "pending"
    assert "esc_eng" not in _told(conn, inc, "equipment_request") and "esc_sup" in _told(conn, inc, "equipment_request")
    finish = f"/api/v1/work-orders/{wo['id']}/finish"
    done = {"status": "done", "note": "Restarted and running normally"}
    assert as_user("esc_eng").post(finish, json=done).status_code == 409
    approval = f"/api/v1/work-orders/{wo['id']}/approval"
    assert as_user("esc_op").post(approval, json={"approve": True}).status_code == 403
    assert as_user("esc_eng").post(approval, json={"approve": True}).status_code == 409  # own request
    with pytest.raises(psycopg.errors.CheckViolation):  # the database refuses it too
        conn.execute("update wg.work_order set status = 'done' where id = %s", (wo["id"],))
    assert as_user("esc_sup").post(approval, json={"approve": True}).status_code == 200
    assert as_user("esc_eng").post(finish, json=done).status_code == 200
    ticked = as_user("esc_eng").post(url, json={"task": "Operate the bypass", "equipment_control": True}).json()
    other = [w for w in ticked["work_orders"] if w["approval_status"] == "pending"][0]
    refused = as_user("esc_sup").post(f"/api/v1/work-orders/{other['id']}/approval",
                                      json={"approve": False, "note": "Not safe yet"}).json()
    assert [w["status"] for w in refused["work_orders"] if w["id"] == other["id"]] == ["cancelled"]


def test_emergency_recommendations(env):
    as_user, device, conn = env
    inc = _new(as_user, device)
    url = f"/api/v1/incidents/{inc['ref']}/emergency"
    got = as_user("esc_op").get(url).json()
    assert got["severity"] == "critical" and got["assets"]["device"] and got["ai"] is None
    assert got["actions"][0]["priority"] == "immediate" and any(a["equipment_control"] for a in got["actions"])
    ai = as_user("esc_op").post(url).json()
    assert [a["equipment_control"] for a in ai["actions"]] == [True, False]
    assert as_user("esc_op").get(url).json()["ai"]["summary"] == "Verify the reading first."
    assert not conn.execute("select 1 from wg.work_order where incident_id = %s", (inc["id"],)).fetchone()


def test_alert_incidents_start_the_hierarchy(env):
    from app.services.alerts import AlertRepo
    as_user, device, conn = env
    conn.execute("delete from wg.alert where fingerprint = 'esc-test'")
    alert = conn.execute(
        "insert into wg.alert(rule_code, fingerprint, severity, message, started_at) values"
        " ('CHLORINE_LOW', 'esc-test', 'critical', 'Test: chlorine low', now()) returning id").fetchone()["id"]
    got = AlertRepo(conn).open_incident(str(alert), "esc_eng")
    assert got["incident_level"] == 1 and got["incident_acknowledged_at"] is None
    assert conn.execute("select 1 from wg.notification where kind = 'incident_new' and username = 'esc_op'").fetchone()
    conn.execute("update wg.alert set status = 'cleared' where id = %s", (alert,))


def test_signed_in_tenant_role_can_use_it(env):
    """The API runs under wg_tenant_app: the grants and row-level security must allow the new writes."""
    as_user, device, conn = env
    inc = _new(as_user, device)
    tenant = str(conn.execute("select id from wg.tenant order by created_at limit 1").fetchone()["id"])
    try:
        conn.execute("set role wg_tenant_app")
        conn.execute("select set_config('wg.tenant_id', %s, false)", (tenant,))
        url = f"/api/v1/incidents/{inc['ref']}"
        assert as_user("esc_sup").post(url + "/escalate", json={"from_level": 1, "note": "tenant"}).status_code == 200
        wo = as_user("esc_eng").post(url + "/work-orders", json={"task": "Stop pump 1"}).json()["work_orders"][0]
        assert as_user("esc_sup").post(f"/api/v1/work-orders/{wo['id']}/approval", json={"approve": True}).status_code == 200
        assert as_user("esc_sup").post(url + "/actions", json={"action": "acknowledge"}).status_code == 200
        assert as_user("esc_op").post(url + "/emergency").status_code == 200
        assert as_user("esc_admin").put("/api/v1/sla/escalation-rules/low", json={
            "start_level": 1, "max_level": 2, "level2_ack_minutes": 1440, "notify_next_level": False}).status_code == 200
    finally:
        conn.execute("reset role")
