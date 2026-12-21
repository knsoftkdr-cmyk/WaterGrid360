from datetime import datetime, timedelta, timezone

from app.services.analytics import AnalyticsRepo, best_hourly, is_hourly, registers
from app.services.live_import import bucket_length, disagrees, exported_at, finished, quality_of
from app.services.telemetry_repo import daily_points, with_period_totals

IST = timezone(timedelta(hours=5, minutes=30))
D = datetime(2026, 12, 8, tzinfo=IST)
H = timedelta(hours=1)


def hours(values, start=0):
    return [(D + (start + i) * H, float(v)) for i, v in enumerate(values)]


def test_unfinished_hour_and_day_are_left_out():
    name = "0011_120509__MA263FM_G2_Totaliser - Hourly.csv"
    until = exported_at(name, "2026-12-08")
    assert until == D + timedelta(hours=12, minutes=5, seconds=9)
    assert [ts.hour for ts, _ in finished(hours(range(13)), H, until)] == list(range(12))
    assert bucket_length("0094_124131__X_Totalizer Daily.csv") == timedelta(days=1) and bucket_length("X_D45- Phase.csv") is None
    assert finished([(D, 5.0)], timedelta(days=1), until) == []


def test_glitches_are_flagged_not_dropped():
    assert quality_of(3652990, "volume", 0, None, H) == 8 and quality_of(2294, "volume", 0, None, H) == 0
    assert quality_of(100000, "energy", 0, None, H) == 8 and quality_of(1.02, "runtime", 0, 24, H) == 0
    assert quality_of(36372, "volume", 0, None, timedelta(days=1)) == 0           # a day may hold 24 times as much
    assert quality_of(1e7, "flow_rate", 0, 5000, None) == 1 and quality_of(-5, "flow_rate", 0, 5000, None) == 1
    assert quality_of(0, "level", 0, 10, None) == 0


def test_old_readings_under_the_wrong_tag_are_detected():
    new = hours(range(24))
    assert not disagrees(new, new)
    assert not disagrees(new[:-1] + [(new[-1][0], 0.5)], new)                     # only the unfinished last hour differs
    assert disagrees([(t, v + 1) for t, v in new], new)
    assert disagrees([(t + timedelta(minutes=m), 0.0) for t, _ in new for m in (7, 22)], new)  # raw readings, not hourly
    assert not disagrees([(t - timedelta(days=30), 1.0) for t, _ in new], new)    # no overlap: nothing to judge


def test_best_register_prefers_one_that_moved_then_most_hours():
    assert registers("EM1_DAILY_KWH") == ["EM1_TOTAL_KWH", "EM1_MONTHLY_KWH", "EM1_DAILY_KWH"]
    assert registers("P2_TODAY_RUN_HOURS")[0] == "P2_RUN_HOURS" and registers("FM1_TODAY_VOLUME")[0] == "FM1_TOTALIZER"
    assert best_hourly([("dead", hours([0] * 24)), ("moved", hours([5] * 20))])[0] == "moved"
    assert best_hourly([("total", hours([5] * 24)), ("daily", hours([5] * 23))])[0] == "total"
    assert best_hourly([("a", [])]) is None
    assert is_hourly(hours([1, 2])) and not is_hourly([(D + timedelta(minutes=2), 1.0)])


def test_station_day_uses_hourly_amounts_and_survives_a_dead_daily_register():
    kwh = [0, 100, 250, 120] * 6
    series = {("S", "EM1_TOTAL_KWH"): hours(kwh), ("S", "EM1_DAILY_KWH"): hours([0] * 24), ("S", "P1_RUN_HOURS"): hours([0, 1, 1, 0.5] * 6),
              ("S", "FM1_TOTALIZER"): hours([0, 10, 20, 10] * 6), ("S", "FM1_TODAY_VOLUME"): hours([0, 10, 20, 10] * 5 + [0, 0, 0, 0])}
    day = AnalyticsRepo(None)._station("S", "S", series, [D.date()])["days"][0]
    assert day["energy_kwh"]["value"] == sum(kwh) and day["volume_m3"]["value"] == 240
    assert day["pumps"] == [{"pump": "P1", "hours": 15.0, "starts": 6}] and day["pumping_hours"] == 18
    assert day["kwh_per_m3"]["value"] == round(sum(kwh) / 240, 2)


def test_daily_trend_of_hourly_amounts_is_their_sum():
    rows = [{"t": t, "v": v, "q": 0} for t, v in hours([2] * 24)] + [{"t": D + 25 * H, "v": 9e6, "q": 8}]
    assert daily_points(rows, D + 48 * H, "hourly_total") == [{"t": D, "v": 48.0}, {"t": D + timedelta(days=1), "v": 0.0, "q": 8}]


def test_dashboard_shows_day_and_month_totals_not_one_hour():
    def row(num, code, kind="hourly_total"):
        return {"num": num, "device_code": "D", "tag_code": code, "kind": kind, "value": 7.0, "quality": 8}
    rows = [row(1, "EM1_TOTAL_KWH"), row(2, "EM1_DAILY_KWH"), row(3, "EM1_MONTHLY_KWH"), row(4, "P1_RUN_HOURS"),
            row(5, "FM1_FLOW_RATE", "instant"), row(6, "HOURLY_VOLUME")]
    s = {"v_day": 120.0, "n_day": 9, "v_month": 900.0, "n_month": 400}
    out = {r["tag_code"]: r["value"] for r in with_period_totals(rows, {1: s, 2: {**s, "v_day": 0.0, "v_month": 0.0}})}
    assert out == {"EM1_TOTAL_KWH": None, "EM1_DAILY_KWH": 120.0, "EM1_MONTHLY_KWH": 900.0, "P1_RUN_HOURS": None,
                   "FM1_FLOW_RATE": 7.0, "HOURLY_VOLUME": 7.0}
