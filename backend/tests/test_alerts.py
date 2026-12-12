from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient

from app.api.deps import active_user, get_alert_repo
from app.main import create_app
from app.services.alerts import evaluate
from app.services.auth import User

T0 = datetime(2026, 12, 1, tzinfo=timezone.utc)
HOLD = timedelta(minutes=30)


def at(minutes: int) -> datetime:
    return T0 + timedelta(minutes=minutes)


def test_short_dip_does_not_raise():
    pts = [(at(0), 0.5), (at(10), 0.1), (at(25), 0.5)]  # below 0.2 for only 15 minutes
    assert not evaluate(pts, at(120), "below", 0.2, 0.3, HOLD).active


def test_raises_after_hold_and_tracks_worst():
    pts = [(at(0), 0.5), (at(10), 0.15), (at(20), 0.05), (at(30), 0.1)]
    c = evaluate(pts, at(60), "below", 0.2, 0.3, HOLD)
    assert c.active and c.started == at(10) and c.worst == 0.05 and c.value == 0.1


def test_hysteresis_needs_clear_level_to_clear():
    # back above the limit (0.25) but not above the clear level (0.3): stays active
    pts = [(at(0), 0.1), (at(60), 0.25)]
    assert evaluate(pts, at(240), "below", 0.2, 0.3, HOLD).active
    # above the clear level for the hold time: clears
    pts = [(at(0), 0.1), (at(60), 0.4)]
    c = evaluate(pts, at(240), "below", 0.2, 0.3, HOLD)
    assert not c.active and c.cleared == at(60)
    # above the clear level only briefly: still active
    pts = [(at(0), 0.1), (at(60), 0.4), (at(70), 0.1)]
    assert evaluate(pts, at(240), "below", 0.2, 0.3, HOLD).active


def test_above_and_state():
    assert evaluate([(at(0), 7.0)], at(60), "above", 5, 4, HOLD).active
    assert not evaluate([(at(0), 7.0), (at(20), 3.0)], at(60), "above", 5, 4, HOLD).active
    assert evaluate([(at(0), 1.0)], at(1), "above", 0.5, None, timedelta(0)).active  # trip signal on
    assert not evaluate([], at(60), "above", 5, 4, HOLD).active  # no good readings: nothing to say


def test_bad_readings_make_the_condition_unknown():
    # last good reading was high, then the sensor only sent bad values: no alert on a stale value
    pts = [(at(0), 9.9), (at(5), None)]
    assert not evaluate(pts, at(600), "above", 4, 3.5, HOLD).active
    # an active alert is not cleared by bad readings either
    pts = [(at(0), 9.9), (at(60), None)]
    c = evaluate(pts, at(600), "above", 4, 3.5, HOLD)
    assert c.active and c.value == 9.9


class FakeAlerts:
    def acknowledge(self, *a):
        return {"id": "a1", "status": "acknowledged"}

    def update_rule(self, *a):
        return {"code": "PH_LOW"}


def _user(role, perms):
    return User("id", "ravi", "Ravi", role, role.title(), False, perms)


def test_alert_permissions():
    app = create_app()
    app.dependency_overrides[get_alert_repo] = lambda: FakeAlerts()
    c = TestClient(app)
    app.dependency_overrides[active_user] = lambda: _user("viewer", set())
    assert c.post("/api/v1/alerts/a1/acknowledge", json={}).status_code == 403
    app.dependency_overrides[active_user] = lambda: _user("operator", {"alerts.acknowledge", "incident.create"})
    assert c.post("/api/v1/alerts/a1/acknowledge", json={}).status_code == 200
    assert c.patch("/api/v1/alerts/rules/PH_LOW", json={"threshold": 6.4}).status_code == 403
    app.dependency_overrides[active_user] = lambda: _user("engineer", {"alerts.manage"})
    assert c.patch("/api/v1/alerts/rules/PH_LOW", json={"threshold": 6.4}).status_code == 200
