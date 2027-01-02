from app.services.forecast import backtest, evaluate, forecast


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


def test_missing_days_are_gaps_not_zeros_or_shortcuts():
    f = forecast([100] * 12 + [None, 100])
    assert f["value"] == 100.0 and f["mae"] == 0
    # yesterday is missing: "same as last day" must not reach back to an older value
    assert forecast([10] * 8 + [50] * 8 + [None])["method"] == "7-day average"


def test_too_little_recent_or_overall_data_gives_no_number():
    assert forecast([100] * 10 + [None] * 7) is None
    assert forecast([None, 100, None] * 10) is None


def test_backtest_never_sees_the_future():
    values = [10, 12, 11, 13, 12, 14, 13, 15, 14, 16]
    before, _ = backtest(values)
    after, _ = backtest(values[:-3] + [900, 900, 900])
    assert all(before[t] == after[t] for t in before if t <= len(values) - 3)


def test_range_needs_enough_tests_and_reports_coverage():
    assert forecast([100] * 9)["low"] is None
    r = evaluate([80, 120] * 10 + [None] * 2)
    assert r["coverage"] == 91
    f = evaluate([80, 120] * 10)["forecast"]
    assert f["low"] <= f["value"] <= f["high"]
