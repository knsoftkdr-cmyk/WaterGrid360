"""Task 47: agent permissions. Which read-only tools each AI agent may use. The model is only shown its own
tools, and a call to any other tool is refused and saved with the run. Advice agents are not listed: they get
their data from code and call no tools. An agent that is not listed gets no tools."""

from __future__ import annotations

from .agent_tools import DECLARATIONS

_ALL = [d["name"] for d in DECLARATIONS]

AGENT_TOOLS: dict[str, frozenset[str]] = {
    "ask": frozenset(_ALL),
    "investigator": frozenset(_ALL) - {"open_page"},  # there is no user screen to move
    "triage": frozenset({"quality_issues", "site_status", "tag_history", "list_sites"}),
}


def allowed(agent: str) -> frozenset[str]:
    return AGENT_TOOLS.get(agent, frozenset())


def declarations(agent: str) -> list[dict]:
    return [d for d in DECLARATIONS if d["name"] in allowed(agent)]
