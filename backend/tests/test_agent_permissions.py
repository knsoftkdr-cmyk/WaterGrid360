from app.services.agent_permissions import allowed, declarations
from app.services.agents import Agent


def test_each_agent_sees_only_its_tools():
    assert {d["name"] for d in declarations("triage")} == allowed("triage")
    assert "open_page" not in allowed("investigator") and allowed("unknown") == frozenset()


def test_tool_outside_the_list_is_refused():
    replies = iter([[{"functionCall": {"name": "list_incidents", "args": {}}}], [{"text": "done"}]])
    agent = Agent(None, lambda payload: {"candidates": [{"content": {"parts": next(replies)}}]}, "m")
    agent.tools.data_now = lambda: None
    agent.fns["list_incidents"] = lambda: (_ for _ in ()).throw(AssertionError("must not run"))
    import app.services.agents as module
    original, module.ist = module.ist, lambda value: "now"
    try:
        _, calls, _ = agent._loop("triage", "task", [{"role": "user", "parts": [{"text": "q"}]}])
    finally:
        module.ist = original
    assert calls[0]["ok"] is False
