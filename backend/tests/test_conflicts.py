from app.services.conflicts import direction, find_conflicts

LOW = {"area": "Tanks", "name": "Yadiki GLSR: Level", "detail": "low, 0.01 m"}


def test_direction_reads_only_clear_instructions():
    assert direction("Increase pumping to the tank") == "more"
    assert direction("Reduce supply at night") == "less"
    assert direction("Check the closed valve") is None
    assert direction("Do not stop the pump") is None


def test_flag_against_ai_advice():
    advice = {"Energy": [{"site": "x", "action": "Reduce pumping to Yadiki GLSR"}]}
    [c] = find_conflicts([LOW], advice)
    assert c["place"] == "Yadiki GLSR" and c["check_first"] == "Tanks"


def test_flag_against_flag():
    leak = {"area": "Leakage", "name": "Yadiki GLSR", "detail": "high night flow"}
    assert len(find_conflicts([LOW, leak], {})) == 1


def test_no_conflict_when_one_sided():
    assert find_conflicts([LOW], {"Tanks": [{"action": "Start the pump for Yadiki GLSR"}]}) == []
