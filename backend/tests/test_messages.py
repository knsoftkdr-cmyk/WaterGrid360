from app.services.messages import TREATMENT_PLANT, agent_messages

TANK = {"area": "Tanks", "name": f"{TREATMENT_PLANT}: Level", "detail": "check sensor"}
PLANT = {"area": "Treatment", "name": "Raw water level", "detail": "No level reading"}


def test_two_agents_at_one_place_tell_each_other():
    got = {(m["from"], m["to"]) for m in agent_messages([TANK, PLANT])}
    assert got == {("Tanks", "Treatment"), ("Treatment", "Tanks")}


def test_one_agent_alone_sends_nothing():
    assert agent_messages([TANK]) == []
