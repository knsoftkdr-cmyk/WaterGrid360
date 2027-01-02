from datetime import datetime, timedelta, timezone

from app.services.ai_evidence import limitations

NOW = datetime(2026, 12, 30, tzinfo=timezone.utc)


def signal(age_hours, good=5, bad=0, previous=1.0):
    return {"latest_at": NOW - timedelta(hours=age_hours), "good_24h": good, "bad_24h": bad, "previous": previous}


def test_weak_data_is_stated():
    assert limitations([signal(1)], NOW) == []
    assert "No sensor signal" in limitations([], NOW)[0]
    text = " ".join(limitations([signal(30, good=0), signal(1, bad=3, previous=None)], NOW))
    assert "1 of 2 signals" in text and "3 readings" in text and "no earlier 24 hours" in text
