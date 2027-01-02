"""Contractors and AMC. The workflow test needs TEST_DATABASE_URL."""

from datetime import date, datetime, timedelta, timezone

from app.services.contracts import first_due, performance
from tests.test_location_verification import env  # noqa: F401

TODAY = date(2026, 6, 15)


def test_first_service_is_never_invented_in_the_past():
    assert first_due(date(2026, 6, 1), 30, TODAY) == date(2026, 7, 1)
    assert first_due(date(2026, 1, 1), 30, TODAY) == date(2026, 6, 30)


def visit(due, done, status="approved", outcome="completed"):
    return {"review_status": status, "outcome": outcome, "due_on": due, "performed_on": done, "sla_days": 2}


def test_sla_counts_missed_rounds_and_only_approved_work():
    assert performance([], [], TODAY)["sla_percent"] is None
    visits = [visit(date(2026, 3, 1), date(2026, 3, 2)), visit(date(2026, 4, 1), date(2026, 4, 9)),
              visit(date(2026, 5, 1), date(2026, 5, 1), status="submitted")]
    missed = {"active": True, "next_due": TODAY - timedelta(days=10), "sla_days": 2, "waiting": False}
    out = performance(visits, [missed], TODAY)
    assert (out["completed"], out["overdue"], out["measured"], out["sla_percent"]) == (2, 1, 3, 33)


def test_contract_to_approved_visit(env):  # noqa: F811
    client, conn, _ = env
    admin, field = client("lv_admin"), client("lv_field")
    base = "/api/v1/maintenance/contracts"
    device = conn.execute("select code from wg.device order by code limit 1").fetchone()["code"]
    try:
        who = {"name": "LV Services", "contact_person": "Person", "phone": "9000000000"}
        assert field.post(f"{base}/contractors", json=who).status_code == 403
        made = admin.post(f"{base}/contractors", json=who)
        assert made.status_code == 201 and admin.post(f"{base}/contractors", json=who).status_code == 409
        contract = {"contractor_id": made.json()["id"], "kind": "amc", "number": "LV-1", "officer": "lv_admin",
                    "start_date": str(date.today() - timedelta(days=30)), "end_date": str(date.today() + timedelta(days=300)),
                    "frequency_days": 30, "first_service": str(date.today()), "assets": [device]}
        cid = admin.post(base, json=contract).json()["id"]
        assert admin.post(base, json={**contract, "number": "LV-2"}).status_code == 409  # asset already covered
        row = next(c for c in admin.get(base).json()["contracts"] if c["id"] == cid)
        body = {"schedule_id": row["assets"][0]["schedule_id"], "technician": "Tech", "outcome": "completed",
                "visit_at": datetime.now(timezone.utc).isoformat(), "work": "Serviced and checked the unit"}
        record = admin.post(f"{base}/{cid}/visits", json=body).json()["record"]
        assert admin.post(f"{base}/{cid}/visits", json=body).status_code == 409  # no duplicate for the round
        conn.execute("update wg.app_user set role = 'engineer' where username = 'lv_dtu'")
        engineer = client("lv_dtu")
        assert engineer.post(f"/api/v1/maintenance/records/{record}/review", json={"approve": True}).status_code == 200
        after = admin.get(base).json()
        assert next(k for k in after["contractors"] if k["name"] == "LV Services")["performance"]["completed"] == 1
    finally:
        # schedules and service records stay: they are permanent history in the test database
        conn.execute("delete from wg.contract_visit where created_by like 'lv\\_%'")
        conn.execute("delete from wg.contract_asset where contract_id in (select id from wg.contract where number like 'LV-%')")
        conn.execute("delete from wg.contract where number like 'LV-%'")
        conn.execute("delete from wg.contractor where name = 'LV Services'")
