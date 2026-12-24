"""Task 46: messages between agents cannot loop."""
import copy

from app.services.messages import agent_messages

ITEMS = [{"area": a, "name": "Site A: check", "detail": f"{a} finding"} for a in ("Tanks", "Energy", "Pressure")]


def test_each_pair_gets_one_message_and_none_to_itself():
    got = agent_messages(ITEMS)
    pairs = [(m["from"], m["to"], m["place"]) for m in got]
    assert len(pairs) == len(set(pairs)) == 6
    assert all(m["from"] != m["to"] for m in got)


def test_messages_are_not_fed_back_as_findings():
    items = copy.deepcopy(ITEMS)
    first = agent_messages(items)
    assert items == ITEMS
    assert agent_messages(items) == first
