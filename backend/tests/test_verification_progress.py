from datetime import datetime, timedelta, timezone

from app.services.verification_progress import asset_counts, pipeline_counts

T = datetime(2026, 12, 1, tzinfo=timezone.utc)


def at(days):
    return T + timedelta(days=days)


def test_latest_submission_decides_as_of_the_cutoff():
    records = [{"asset_id": 1, "submitted_at": at(1), "reviewed_at": at(5), "status": "verified"},
               {"asset_id": 2, "submitted_at": at(2), "reviewed_at": at(3), "status": "rejected"}]
    early = asset_counts([1, 2, 3], records, at(4), T)
    assert (early["pending"], early["rejected"], early["untagged"], early["verified"]) == (1, 1, 1, 0)
    late = asset_counts([1, 2, 3], records, at(9), T)
    assert (late["verified"], late["percent"], late["new"]) == (1, 33.3, 2)
    assert asset_counts([], [], at(9), T)["percent"] is None


def pipe(code, status, created, reviewed, metres=1000):
    return {"scheme_id": 1, "code": code, "status": status, "length_m": metres, "created_at": at(created),
            "reviewed_at": None if reviewed is None else at(reviewed)}


def test_pipeline_length_skips_replaced_and_retired_records():
    rows = [pipe("A", "rejected", 1, 2), pipe("A", "verified", 3, 4), pipe("B", "pending", 1, None, 3000),
            pipe("C", "retired", 1, 2)]
    now = pipeline_counts(rows, at(9))
    assert (now["total_km"], now["verified_km"], now["percent"]) == (4.0, 1.0, 25.0)
    assert pipeline_counts(rows, at(1.5))["percent"] is None  # before C was retired
