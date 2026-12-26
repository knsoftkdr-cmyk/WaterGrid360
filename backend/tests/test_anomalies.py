from datetime import date, timedelta

from app.services.anomalies import judge

DAY = date(2026, 12, 18)


def days(*values):
    return {DAY - timedelta(days=len(values) - n): v for n, v in enumerate(values)}


def test_normal_day_and_unusual_days():
    base = days(3.0, 3.1, 2.9, 3.0, 3.2, 3.0, 3.1, 2.9)
    assert judge({**base, DAY: 3.2}, DAY, "level")["state"] == "usual"
    assert judge({**base, DAY: 1.0}, DAY, "level")["state"] == "low"
    high = judge({**base, DAY: 6.0}, DAY, "level")
    assert high["state"] == "high" and high["change_pct"] == 100


def test_one_old_spike_does_not_hide_a_problem():
    assert judge({**days(3, 3, 3, 90, 3, 3, 3, 3), DAY: 5.0}, DAY, "level")["state"] == "high"


def test_sensor_noise_around_zero_is_not_reported():
    assert judge({**days(*[0.01] * 8), DAY: 0.05}, DAY, "level")["state"] == "usual"


def test_unknown_stays_unknown():
    assert judge({**days(3, 3, 3), DAY: 9}, DAY, "level")["state"] == "not_enough_days"
    assert judge(days(*[3.0] * 10), DAY, "level")["state"] == "no_data"


def test_later_days_are_not_used():
    values = {**days(*[3.0] * 8), DAY: 3.0, DAY + timedelta(days=1): 50.0}
    assert judge(values, DAY, "level")["days_used"] == 8
