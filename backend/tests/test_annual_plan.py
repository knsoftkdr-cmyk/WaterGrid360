"""Annual maintenance plan. The workflow test needs TEST_DATABASE_URL."""

from datetime import date

from app.services.annual_plan import build, changes
from tests.test_location_verification import SITE, env  # noqa: F401

TODAY = date(2026, 6, 15)


def schedule(**over):
    return {"ref": "PM-1", "title": "Grease", "component": None, "interval_days": 90, "next_due": date(2026, 5, 1),
            "assigned_to": "a", "active": True, "site": "S", "site_name": "S", "device": None, "device_name": None, **over}


def test_confirmed_projected_and_status():
    done = {"ref": "MR-1", "schedule": "PM-1", "due_on": date(2026, 2, 1), "review_status": "approved", "outcome": "completed"}
    items = build(2026, [schedule()], [done], TODAY)
    assert [(i["due"], i["status"], i["basis"]) for i in items] == [
        ("2026-02-01", "completed", "confirmed"), ("2026-05-01", "overdue", "confirmed"),
        ("2026-07-30", "pending", "projected"), ("2026-10-28", "pending", "projected")]
    assert build(2026, [schedule(active=False)], [], TODAY) == []
    assert changes(items, items) == 0 and changes(items, items[1:]) == 1
    assert [i["basis"] for i in build(2027, [schedule()], [], TODAY)] == ["projected"] * 4


def test_submit_and_independent_approval(env):  # noqa: F811
    client, conn, _ = env
    field, admin = client("lv_field"), client("lv_admin")
    year = date.today().year
    made = admin.post("/api/v1/maintenance/schedules", json={
        "site_code": SITE, "title": "LV annual plan check", "interval_days": 30, "next_due": str(date.today())})
    assert made.status_code == 201, made.text
    try:
        assert field.post("/api/v1/maintenance/plan/submit", json={"year": year}).status_code == 403
        assert admin.post("/api/v1/maintenance/plan/submit", json={"year": year}).status_code == 201
        assert admin.post("/api/v1/maintenance/plan/submit", json={"year": year}).status_code == 409
        plan = admin.get(f"/api/v1/maintenance/plan?year={year}").json()["versions"][0]
        url = f"/api/v1/maintenance/plan/{plan['id']}/review"
        assert admin.post(url, json={"decision": "approve"}).status_code == 403  # not one's own
        conn.execute("update wg.app_user set role = 'engineer' where username = 'lv_dtu'")
        officer = client("lv_dtu")
        assert officer.post(url, json={"decision": "approve"}).status_code == 200
        assert officer.get(f"/api/v1/maintenance/plan?year={year}").json()["changed_since_approval"] == 0
    finally:
        conn.execute("delete from wg.maintenance_plan where submitted_by like 'lv\\_%'")
        conn.execute("delete from wg.notification where schedule_id in (select id from wg.maintenance_schedule where title = 'LV annual plan check')")
        conn.execute("delete from wg.work_order where maintenance_schedule_id in (select id from wg.maintenance_schedule where title = 'LV annual plan check')")
        conn.execute("delete from wg.maintenance_schedule where title = 'LV annual plan check'")
