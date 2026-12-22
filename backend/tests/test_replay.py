from datetime import datetime, timedelta, timezone

from app.services.alerts import evaluate
from app.services.replay import episodes

T = datetime(2026, 12, 1, tzinfo=timezone.utc)
H = timedelta(minutes=15)


def at(*values):
    return [(T + timedelta(hours=i), v) for i, v in enumerate(values)]


def test_lists_every_spell_and_agrees_with_the_live_engine():
    points = at(1.0, 0.1, 0.05, 1.0, 0.4, 0.2, None, 0.2)
    end = T + timedelta(hours=9)
    found = episodes(points, end, "below", 0.3, 0.5, H)
    assert [(e["start"].hour, e["end"] and e["end"].hour, e["worst"]) for e in found] == [(1, 3, 0.05), (5, None, 0.2)]
    live = evaluate(points, end, "below", 0.3, 0.5, H)
    assert live.active and live.started == found[-1]["start"]


def test_short_dip_is_ignored():
    points = [(T, 1.0), (T + timedelta(minutes=5), 0.1), (T + timedelta(minutes=10), 1.0)]
    assert episodes(points, T + timedelta(hours=1), "below", 0.3, 0.5, H) == []
