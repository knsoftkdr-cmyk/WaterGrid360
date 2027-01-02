"""Water quality non-conformance. The end-to-end test needs TEST_DATABASE_URL."""

import uuid
from datetime import datetime, timedelta, timezone

from app.services.nonconformance import closure_checks, limit_text
from tests.test_location_verification import SITE, env  # noqa: F401

T = datetime(2026, 12, 1, tzinfo=timezone.utc)


def row(day, passed):
    return {"parameter": "ph", "name": "pH", "passed": passed, "collected_at": T + timedelta(days=day)}


def test_closure_needs_action_then_a_later_passing_retest():
    order = {"status": "done", "done_at": T + timedelta(days=2)}
    ok = lambda rows, orders: all(c["done"] for c in closure_checks(rows, orders))  # noqa: E731
    assert not ok([row(0, False), row(3, True)], [])
    assert not ok([row(0, False), row(1, True)], [order])  # sampled before the fix
    assert not ok([row(0, False), row(3, True), row(4, False)], [order])  # newest one fails
    assert not ok([row(0, False), row(3, True)], [order, {"status": "open", "done_at": None}])
    assert ok([row(0, False), row(3, True)], [order])
    assert limit_text(6.5, 8.5, "pH") == "min 6.5, max 8.5 pH"


def test_failed_result_to_closure(env):  # noqa: F811
    client, conn, _ = env
    admin, officer = client("lv_admin"), client("lv_dtu")
    conn.execute("update wg.app_user set role = 'lab_officer' where username = 'lv_dtu'")
    officer = client("lv_dtu")

    def approved(value: float) -> str:
        code = admin.post("/api/v1/lab/samples", json={
            "site": SITE, "water_type": "treated", "seal_number": f"LV-{uuid.uuid4().hex[:8]}",
            "collected_at": datetime.now(timezone.utc).isoformat()}).json()["sample_code"]
        sid = next(s["id"] for s in admin.get("/api/v1/lab/samples").json() if s["sample_code"] == code)
        conn.execute("update wg.lab_sample set status = 'received' where id::text = %s", (sid,))  # custody has its own test
        assert admin.post(f"/api/v1/lab/samples/{sid}/test", json={
            "analyst": "A. Analyst", "results": [{"parameter": "ph", "value": value, "method": "Electrometric"}]}).status_code == 200
        assert officer.post(f"/api/v1/lab/samples/{sid}/review", json={"decision": "approve"}).status_code == 200
        return code

    def linked(code):
        return next(s["incident_ref"] for s in admin.get("/api/v1/lab/samples").json() if s["sample_code"] == code)

    try:
        first = approved(9.4)
        ref = linked(first)
        assert ref and linked(approved(9.2)) == ref  # no second incident for the same open issue
        url = f"/api/v1/incidents/{ref}"
        act = lambda who, **body: who.post(f"{url}/actions", json=body)  # noqa: E731
        assert act(admin, action="assign", assigned_to="lv_admin").status_code == 200
        assert act(admin, action="start").status_code == 200
        order = admin.post(f"{url}/work-orders", json={"task": "Correct the lime dosing"}).json()
        work = order["work_orders"][-1]["id"]
        assert admin.post(f"/api/v1/work-orders/{work}/finish", json={"status": "done", "note": "Dosing corrected"}).status_code == 200
        approved(7.4)
        assert act(admin, action="submit", resolution="Dosing corrected", confirmed_cause="Lime overdose").status_code == 200
        assert act(admin, action="approve").status_code == 409  # not by the person who submitted it
        assert admin.get(url).json()["water_quality"]["eligible"]
        conn.execute("update wg.app_user set role = 'engineer' where username = 'lv_dtu'")
        engineer = client("lv_dtu")
        assert act(engineer, action="approve", note="Retest passed and verified").json()["status"] == "closed"
    finally:
        conn.execute("delete from wg.notification where incident_id in (select incident_id from wg.wq_failure where approved_by like 'lv\\_%')")
        conn.execute("delete from wg.work_order where incident_id in (select incident_id from wg.wq_failure where approved_by like 'lv\\_%')")
        conn.execute("delete from wg.incident where id in (select incident_id from wg.wq_failure where approved_by like 'lv\\_%')")
        conn.execute("delete from wg.lab_sample where collected_by like 'lv\\_%'")
