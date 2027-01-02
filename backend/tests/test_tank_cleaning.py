from datetime import date, datetime, timezone

from app.services.tank_cleaning import add_months, compliance, quality_check


def record(day, review="approved", outcome="completed"):
    return {"performed_on": day, "review_status": review, "outcome": outcome}


def test_only_verified_cleaning_counts():
    today = date(2026, 7, 1)
    assert compliance([], 6, today) == ("insufficient", None)
    assert compliance([record(today, "submitted"), record(today, "returned"), record(today, outcome="partial")], 6, today)[0] == "insufficient"
    assert compliance([record(date(2026, 1, 1))], 6, today)[0] == "compliant"
    assert compliance([record(date(2025, 12, 31))], 6, today)[0] == "overdue"
    assert add_months(date(2025, 8, 31), 6) == date(2026, 2, 28)


def test_water_quality_is_linked_only_after_cleaning():
    result = lambda day, outcome, water="treated": {"water_type": water, "outcome": outcome, "collected_at": datetime(2026, 6, day, tzinfo=timezone.utc)}
    assert quality_check([result(1, "fail")], date(2026, 6, 2))[0] == "none"
    assert quality_check([result(3, "pass"), result(4, "fail", "raw")], date(2026, 6, 2))[0] == "pass"
    assert quality_check([result(3, "pass"), result(4, "fail")], date(2026, 6, 2))[0] == "fail"
    assert quality_check([result(3, "pass")], None) == ("none", [])
