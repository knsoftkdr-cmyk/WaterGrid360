"""Water testing calendar. The API test needs TEST_DATABASE_URL."""

from datetime import date

from app.services.testing_calendar import due_date, schedule
from tests.test_location_verification import SITE, env  # noqa: F401


def target(**over):
    return {"id": 1, "site": "S", "site_name": "S", "test_type": "laboratory", "water_type": "treated",
            "frequency": "monthly", "tests_per_period": 10, "priority": "high", "first_due": date(2026, 12, 31),
            "ended_on": None, **over}


def test(i, day, **over):
    return {"id": i, "test_type": "laboratory", "site": "S", "water_type": "treated", "day": day, **over}


def test_eight_of_ten_is_eighty_percent_without_double_counting():
    done = [test(i, date(2026, 12, i)) for i in range(1, 9)]
    others = [test(20, date(2026, 11, 30)), test(21, date(2026, 12, 5), test_type="field")]
    s = schedule([target()], done + done + others, date(2026, 12, 15))["summary"]
    assert s == {"planned": 10, "approved": 8, "pending": 2, "overdue": 0, "percent": 80.0}
    two = schedule([target(tests_per_period=8), target(id=2, tests_per_period=8)], done, date(2026, 12, 15))
    assert two["summary"]["approved"] == 8  # the same eight records fill only one target


def test_overdue_month_ends_and_stopping():
    weekly = target(frequency="weekly", tests_per_period=1, first_due=date(2026, 12, 7))
    s = schedule([weekly], [], date(2026, 12, 15))["summary"]
    assert (s["overdue"], s["planned"], s["percent"]) == (2, 5, 0.0)
    assert due_date(date(2026, 12, 31), "monthly", 2) == date(2027, 2, 28)
    assert schedule([target(ended_on=date(2026, 12, 10))], [], date(2026, 12, 15))["summary"]["planned"] == 0
    assert schedule([], [], date(2026, 12, 15))["summary"]["percent"] is None


def test_only_officers_configure_targets(env):  # noqa: F811
    client, conn, _ = env
    field, officer = client("lv_field"), client("lv_dtu")
    body = {"site": SITE, "test_type": "laboratory", "water_type": "treated", "frequency": "monthly",
            "tests_per_period": 2, "priority": "high", "first_due": str(date.today()), "reference": "LV order 1"}
    try:
        assert field.post("/api/v1/testing/targets", json=body).status_code == 403
        assert officer.post("/api/v1/testing/targets", json=body).status_code == 201
        assert officer.post("/api/v1/testing/targets", json=body).status_code == 409
        got = field.get("/api/v1/testing/schedule?test_type=laboratory").json()
        assert any(t["reference"] == "LV order 1" for t in got["targets"])
        from app.services.testing_calendar import send_reminders

        send_reminders(conn)
        assert send_reminders(conn) == 0  # a second run sends nothing new
    finally:
        conn.execute("delete from wg.notification where kind in ('test_due', 'test_overdue')")
        conn.execute("delete from wg.test_target where reference = 'LV order 1'")
