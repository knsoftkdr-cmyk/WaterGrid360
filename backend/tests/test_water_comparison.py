from app.services.water_comparison import MIN_DAYS, deteriorated, season_stats


def days(n, value):
    return [{"mean": value, "low": value - 1, "high": value + 1} for _ in range(n)]


def test_too_few_days_is_insufficient():
    assert season_stats(days(MIN_DAYS - 1, 7)) is None
    assert season_stats(days(MIN_DAYS, 7)) == {"average": 7, "min": 6, "max": 8, "days": MIN_DAYS}


def test_deterioration_uses_the_configured_limits():
    assert deteriorated("turbidity", 0.8, 1.3, None, 1.0)
    assert not deteriorated("turbidity", 0.3, 0.9, None, 1.0)  # still inside the limit
    assert not deteriorated("turbidity", 5.0, 3.0, None, 1.0)  # improved
    assert deteriorated("ph", 7.0, 8.8, 6.5, 8.5)
    assert not deteriorated("chlorine", 0.5, 0.0, 0.2, 1.0)
