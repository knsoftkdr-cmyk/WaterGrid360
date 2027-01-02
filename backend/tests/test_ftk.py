"""Task 088. The workflow test needs TEST_DATABASE_URL (it shares the Task 061 fixture)."""

import uuid
from datetime import date, datetime, timedelta, timezone

from app.services.ftk import flags, submission_problem
from tests.test_location_verification import SITE, env  # noqa: F401


def test_flags():
    day = date(2026, 12, 29)
    assert flags(day, day, day, True) == []
    assert flags(day, None, day, True) == ["Kit not registered"]
    before = day - timedelta(days=1)
    assert flags(day, before, before, False) == ["Kit expired", "Reagent expired", "Operator not verified"]


def test_who_may_submit():
    day, ago, ahead = date(2026, 12, 29), date(2026, 1, 1), date(2027, 12, 31)
    assert submission_problem(day, ahead, ahead, [(ago, ahead)]) is None
    assert submission_problem(day, ahead, ahead, []).startswith("Training required")
    assert submission_problem(day, ahead, ahead, [(ago, date(2026, 6, 1))]).startswith("Training expired")
    assert "kit" in submission_problem(day, None, ahead, [(ago, ahead)])
    assert "reagent" in submission_problem(day, ahead, ago, [(ago, ahead)])


def test_training_is_required_then_submit_once_and_approve(env):  # noqa: F811
    client, conn, _ = env
    field, officer = client("lv_field"), client("lv_dtu")
    today = date.today()
    test = {"client_id": str(uuid.uuid4()), "site": SITE, "water_type": "treated", "kit_code": "LV-KIT",
            "reagent_lot": "L1", "reagent_expiry": str(today + timedelta(days=30)), "lat": 14.815, "lon": 78.229,
            "accuracy_m": 8, "captured_at": datetime.now(timezone.utc).isoformat(),
            "results": [{"parameter": "ph", "value": 7.2}]}
    training = {"username": "lv_field", "reference": "T-1"}

    def send():
        return field.post("/api/v1/ftk/tests", json=test)

    try:
        assert officer.post("/api/v1/ftk/kits", json={"code": "LV-KIT", "valid_until": str(today)}).status_code == 200
        assert send().json()["detail"].startswith("Training required")
        old = {**training, "trained_on": str(today - timedelta(days=400)), "valid_until": str(today - timedelta(days=30))}
        assert officer.post("/api/v1/ftk/training", json=old).status_code == 200
        assert send().json()["detail"].startswith("Training expired")
        new = {**training, "trained_on": str(today - timedelta(days=5)), "valid_until": str(today + timedelta(days=300))}
        assert officer.post("/api/v1/ftk/training", json=new).status_code == 200
        code = send().json()["test_code"]
        assert send().json()["test_code"] == code  # sent twice, stored once
        row = next(t for t in officer.get("/api/v1/ftk").json()["tests"] if t["test_code"] == code)
        assert row["status"] == "pending" and row["flags"] == []
        review = f"/api/v1/ftk/tests/{row['id']}/review"
        assert field.post(review, json={"decision": "approve"}).status_code == 403
        assert officer.post(review, json={"decision": "approve"}).status_code == 200
    finally:
        conn.execute("delete from wg.ftk_test where tested_by like 'lv\\_%'")
        conn.execute("delete from wg.ftk_training where username like 'lv\\_%'")
        conn.execute("delete from wg.ftk_kit where code = 'LV-KIT'")
