from datetime import date, datetime, timedelta, timezone

from app.services.spatial_risk import build_risks

NOW = datetime(2026, 12, 28, 12, tzinfo=timezone.utc)


def alert(age_hours):
    return {"site_code": "S1", "rule_code": "CHLORINE_LOW", "rule_name": "Chlorine low", "quantity": "chlorine",
            "severity": "critical", "message": "low", "tag_id": "t", "last_evaluated_at": NOW,
            "reading_at": NOW - timedelta(hours=age_hours)}


def test_fresh_alert_is_confirmed_and_old_one_is_outdated():
    assert build_risks(NOW, alerts=[alert(1)])[0]["status"] == "confirmed"
    old = build_risks(NOW, alerts=[alert(30)])[0]
    assert (old["status"], old["outdated"]) == ("unconfirmed", True)


def test_missing_data_is_a_sensor_issue_not_a_confirmed_risk():
    [r] = build_risks(NOW, devices=[{"site_code": "S1", "name": "D1", "last_at": None}])
    assert (r["type"], r["status"], r["severity"]) == ("sensor_data", "sensor", None)


def test_source_assessment_pending_low_and_ended_shortage():
    a = {"site_code": "S1", "name": "Well", "risk_level": "high", "status": "pending", "reasons": ["dry"],
         "assessed_on": date(2026, 12, 20), "valid_days": 90}
    ended = {"site_code": "S1", "name": "Well", "started_on": date(2026, 1, 1), "ended_on": date(2026, 2, 1),
             "details": "d", "reference": "r"}
    [r] = build_risks(NOW, assessments=[a, {**a, "risk_level": "low"}], shortages=[ended])
    assert r["status"] == "unconfirmed" and not r["outdated"]


def test_dated_and_timed_evidence_merge():
    short = {"site_code": "S1", "name": "Well", "started_on": date(2026, 12, 1), "ended_on": None,
             "details": "dry", "reference": "r"}
    low = {**alert(1), "rule_code": "RESERVOIR_LOW", "quantity": "level"}
    [r] = build_risks(NOW, alerts=[low], shortages=[short])
    assert len(r["evidence"]) == 2 and r["updated_at"].startswith("2026-12-28T11")
