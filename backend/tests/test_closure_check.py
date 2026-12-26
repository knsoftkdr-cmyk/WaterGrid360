from datetime import datetime, timedelta, timezone

import pytest

from app.services.closure_check import judge, judge_day
from app.services.incident_flow import WorkflowError, plan

T = datetime(2026, 12, 18, 6, 0, tzinfo=timezone.utc)
M = lambda n: T + timedelta(minutes=n)  # noqa: E731
HOLD = timedelta(minutes=60)


def low(points, as_of):
    return judge(points, T, as_of, "below", 0.3, 0.5, HOLD)


def test_no_readings_after_the_fix():
    assert low([(M(-30), 2.0)], M(-5)) == ("no_data", None)
    assert low([], M(90))[0] == "no_data"


def test_normal_only_after_the_hold_time():
    assert low([(M(-10), 0.1), (M(5), 1.2)], M(120)) == ("normal", 1.2)
    assert low([(M(-10), 0.1), (M(5), 1.2)], M(30)) == ("no_data", 1.2)


def test_unchanged_value_holds_after_the_fix():
    assert low([(M(-10), 0.1)], M(120)) == ("not_normal", 0.1)
    assert low([(M(-10), 1.5)], M(120)) == ("normal", 1.5)


def test_between_limit_and_clear_level_is_not_normal():
    assert low([(M(5), 0.4)], M(120)) == ("not_normal", 0.4)


def test_bad_reading_is_not_trusted():
    assert low([(M(5), 1.2), (M(80), None)], M(120))[0] == "no_data"
    assert low([(M(5), 1.2), (M(80), None), (M(100), 1.2)], M(120)) == ("no_data", 1.2)


def test_pump_trip_state():
    assert judge([(M(-5), 1), (M(2), 0)], T, M(10), "above", 0.5, None, timedelta(0)) == ("normal", 0)


def day(e, v, r=None):
    return {"energy_kwh": e and {"value": e}, "volume_m3": None if v is None else {"value": v}, "kwh_per_m3": {"value": r}}


def test_daily_rules():
    assert judge_day("power_no_flow", 50, day(120.0, 0))[0] == "not_normal"
    assert judge_day("power_no_flow", 50, day(120.0, 300.0))[0] == "normal"
    assert judge_day("power_no_flow", 50, day(5.0, 0))[0] == "no_data"
    assert judge_day("power_no_flow", 50, None)[0] == "no_data"
    assert judge_day("energy_per_m3", 0.6, day(1.0, 1.0, 0.7))[0] == "not_normal"


@pytest.mark.parametrize("status", ["not_normal", "no_data"])
def test_approver_must_say_why_when_readings_are_not_normal(status):
    with pytest.raises(WorkflowError):
        plan("approve", "pending_approval", "EE", resolved_by="ravi", telemetry=status)
    assert plan("approve", "pending_approval", "EE", resolved_by="ravi", telemetry=status,
                note="Checked at site by hand").to_status == "closed"


def test_normal_or_unlinked_needs_no_reason():
    for s in ("normal", "not_linked", None):
        assert plan("approve", "pending_approval", "EE", resolved_by="ravi", telemetry=s).to_status == "closed"


def test_confirmed_cause_needed_once_the_column_exists():
    kw = {"resolution": "Closed the valve", "evidence_count": 1}
    with pytest.raises(WorkflowError):
        plan("submit", "in_progress", "ravi", cause_required=True, **kw)
    s = plan("submit", "in_progress", "ravi", cause_required=True, confirmed_cause=" Valve left open ", ai_verdict="partly", **kw)
    assert s.sets["confirmed_cause"] == "Valve left open" and s.sets["ai_verdict"] == "partly"
    assert "confirmed_cause" not in plan("submit", "in_progress", "ravi", **kw).sets
