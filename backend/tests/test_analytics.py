from datetime import date, datetime, timedelta

import pytest

from app.services.analytics import (
    IST, DayValue, counter_increase, hourly_sum, integrate_rate, kwh_per_m3, starts_from_hours,
)

DAY = date(2026, 12, 5)


def at(h: float) -> datetime:
    return datetime.combine(DAY, datetime.min.time(), IST) + timedelta(hours=h)


def test_hourly_sum_and_coverage():
    v = hourly_sum([(at(h), 100.0) for h in range(12)])
    assert v.value == 1200 and v.coverage == 0.5


def test_counter_skips_resets_and_jumps():
    pts = [(at(0), 1000.0), (at(1), 1040.0), (at(2), 5.0), (at(3), 45.0), (at(4), 9_000.0)]
    v = counter_increase(pts, max_step=1000)
    assert v.value == 80  # 40 before the reset + 40 after; the drop and the jump are skipped
    assert "2 meter" in v.note


def test_rate_integration_holds_values_but_not_across_gaps():
    # 120 m³/h for 1 h (readings every 10 min), then silence: only the 15-minute hold after the last reading counts
    pts = [(at(m / 60), 120.0) for m in range(0, 61, 10)]
    v = integrate_rate(pts, DAY, hold=timedelta(minutes=15))
    assert v.value == pytest.approx(120 * (1 + 0.25))
    assert v.coverage == pytest.approx(1.25 / 24)


def test_starts_from_hourly_runtime():
    assert starts_from_hours([0, 1, 1, 0, 0.5, 0, 0, 1]) == 3
    assert starts_from_hours([0, 0, 0]) == 0


def test_kwh_per_m3_only_when_both_meters_agree():
    e, v = DayValue(700, "m", 1.0), DayValue(1700, "m", 1.0)
    assert kwh_per_m3(e, v).value == pytest.approx(0.41, abs=0.01)
    assert "flow meter read zero" in kwh_per_m3(DayValue(500, "m", 1), DayValue(0, "m", 1)).note
    assert "energy meter did not move" in kwh_per_m3(DayValue(0, "m", 1), DayValue(600, "m", 1)).note
    assert kwh_per_m3(DayValue(0, "m", 1), DayValue(0, "m", 1)).note == "no pumping"
    partial = kwh_per_m3(DayValue(300, "m", 0.5), DayValue(700, "m", 1))
    assert partial.value is None and "50%" in partial.note
    assert kwh_per_m3(None, v).note == "no energy reading"
