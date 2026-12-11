from datetime import datetime, timedelta, timezone

from app.services.sample_data import SampleTag, generate


def _tag(code, quantity="x", kind="instant", rmax=None):
    return SampleTag("id", 1, code, quantity, kind, rmax)


def test_pump_station_sample_is_consistent():
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    end = start + timedelta(days=2)
    tags = [_tag("P1_STATUS", "state", "state"), _tag("FLOW_RATE", "flow_rate"), _tag("TOTALIZER", "volume", "counter"),
            _tag("P1_TODAY_RUN_HOURS", "runtime", "daily_counter"), _tag("SUMP_LEVEL", "level", rmax=4.0),
            _tag("HOURLY_VOLUME", "volume", "hourly_total")]
    s = generate("Test Pump House", tags, start, end, seed="x")
    status = dict(s["P1_STATUS"])
    flow = dict(s["FLOW_RATE"])
    assert set(status.values()) == {0.0, 1.0}
    assert all((flow[t] > 0) == bool(status[t]) for t in status)            # flow only while the pump runs
    tot = [v for _, v in s["TOTALIZER"]]
    assert all(b >= a for a, b in zip(tot, tot[1:]))                         # counter never decreases
    assert max(v for _, v in s["P1_TODAY_RUN_HOURS"]) <= 24                  # resets daily
    assert all(0 < v <= 4.0 for _, v in s["SUMP_LEVEL"])                     # inside the tank
    assert len(s["HOURLY_VOLUME"]) >= 47
    assert generate("Test Pump House", tags, start, end, seed="x") == s      # reproducible
