from app.services.forecast import forecast


def test_too_few_days_gives_no_number():
    assert forecast([1, 2, None, 3]) is None


def test_steady_series_has_no_error():
    f = forecast([100] * 10)
    assert (f["value"], f["error_pct"]) == (100.0, 0)


def test_noisy_series_prefers_the_average():
    f = forecast([80, 120] * 8)
    assert f["method"] == "7-day average" and f["error_pct"] > 0


def test_step_change_prefers_the_last_day():
    assert forecast([10] * 8 + [50] * 8)["method"] == "same as last day"
