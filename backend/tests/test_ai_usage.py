from app.services.ai_usage import cost_usd, summarise


def row(**kw):
    return {"day": "2026-12-22", "agent": "ask", "actor": "a", "model": "gemini-3.5-flash-lite", "runs": 1, "failed": 0,
            "unmetered": 0, "tokens_in": 1_000_000, "tokens_out": 1_000_000, **kw}


def test_cost_uses_list_price_and_never_guesses():
    assert abs(cost_usd("gemini-3.5-flash-lite", 1_000_000, 1_000_000) - 2.80) < 1e-9
    assert cost_usd("some-new-model", 1000, 1000) is None


def test_summary_groups_and_counts_runs_without_a_cost():
    s = summarise([row(), row(agent="triage", runs=2, tokens_out=0),
                   row(model="old-model", failed=1, unmetered=1, tokens_in=0, tokens_out=0)])
    assert s["total"]["runs"] == 4 and s["total"]["failed"] == 1 and s["total"]["unpriced_runs"] == 1
    assert abs(s["total"]["cost_usd"] - 3.10) < 1e-9
    assert [g["agent"] for g in s["by_agent"]] == ["ask", "triage"]


def test_unmetered_run_of_a_priced_model_is_reported():
    assert summarise([row(unmetered=1, tokens_in=0, tokens_out=0)])["total"]["unpriced_runs"] == 1
