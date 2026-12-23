import json

from app.services.second_model import MAX_DATA_CHARS, check_answer, second_call


def reply(obj):
    return lambda payload: {"candidates": [{"content": {"parts": [{"text": json.dumps(obj)}]}}]}


def test_verdict_is_reported():
    got = check_answer(reply({"verdict": "disagree", "reason": "wrong"}), "m2", "q", "a", ["data"])
    assert got == {"model": "m2", "verdict": "disagree", "reason": "wrong"}


def test_no_data_no_call():
    assert check_answer(None, "m2", "q", "a", []) is None


def test_failure_does_not_raise():
    assert check_answer(reply({"verdict": "maybe"}), "m2", "q", "a", ["d"])["verdict"] == "unavailable"


def test_large_data_is_not_judged():
    assert check_answer(None, "m2", "q", "a", ["x" * (MAX_DATA_CHARS + 1)])["verdict"] == "unsure"


def test_saved_entry_keeps_verdict():
    entry = second_call({"model": "m2", "verdict": "disagree", "reason": "r"})
    assert entry["tool"] == "second_model" and entry["ok"] is False and entry["verdict"] == "disagree"
