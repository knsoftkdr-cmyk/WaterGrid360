from app.services.ai_accuracy import summarise


def test_rates():
    s = summarise([{"agent": "ask", "runs": 8, "failed": 2, "last": None}],
                  [{"status": "accepted", "n": 3}, {"status": "rejected", "n": 1}, {"status": "pending", "n": 5}], 30)
    assert s["agents"][0]["failed_pct"] == 25
    assert s["suggestions"]["accepted_pct"] == 75 and s["suggestions"]["pending"] == 5


def test_nothing_decided_gives_no_percentage():
    assert summarise([], [], 30)["suggestions"]["accepted_pct"] is None
