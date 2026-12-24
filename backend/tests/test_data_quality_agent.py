import contextlib
import json
import os
from datetime import datetime, timezone

import pytest

from app.services.agent_tools import data_trust_state
from app.services.agents import Agent, AgentError, link_devices


def test_trust_state_rules():
    assert data_trust_state([("COMM_LOSS", "critical")], 100, True) == "silent"
    assert data_trust_state([("OUT_OF_RANGE", "critical")], 100, True) == "unreliable"
    assert data_trust_state([("FLATLINE", "warning")], 100, True) == "doubtful"
    assert data_trust_state([], 80.0, True) == "doubtful"
    assert data_trust_state([("CAL_UNKNOWN", "info")], 99, True) == "trusted"
    assert data_trust_state([], None, False) == "not_checked"  # never evaluated is not the same as good


def fake_agent(devices, reply=None):
    def llm(payload):
        assert reply is not None, "the model must not be called"
        return {"candidates": [{"content": {"parts": [{"text": json.dumps(reply)}]}}]}

    a = Agent(None, llm, "fake-model")
    a.tools.data_quality_status = lambda: {"data_as_of": "x", "devices": devices}
    a._system = lambda area=None: "rules"
    a.saved = []
    a._record = lambda agent, *args, **kw: a.saved.append(agent) or "run-1"
    return a


def test_advice_is_cleaned_and_saved():
    a = fake_agent([{"code": "D1", "state": "silent"}],
                   {"summary": "One device.", "actions": [{"code": "D1", "action": "Check power."}, "junk"]})
    out = a.data_quality_advice("eng")
    assert out["actions"] == [{"code": "D1", "action": "Check power."}] and a.saved == ["data_quality"]


def test_no_ai_call_when_everything_is_trusted():
    with pytest.raises(AgentError):
        fake_agent([{"code": "D1", "state": "trusted"}]).data_quality_advice("eng")


def test_triage_links_causes_to_known_devices_in_one_call():
    group = {"title": "Probe fault", "issues": ["FLATLINE INTAKE P1_PRESSURE"], "devices": ["made-up"]}
    a = fake_agent([{"code": "D1", "name": "n", "state": "silent", "detail": ""}], {"summary": "s", "groups": [group]})
    a.conn = type("C", (), {"transaction": lambda self: contextlib.nullcontext()})()
    a.tools.data_now = lambda: datetime(2026, 12, 24, tzinfo=timezone.utc)
    a.tools.issue_records = lambda: [rec("D1", "P1_PRESSURE")]
    seen = []
    llm = a.llm
    a.llm = lambda payload: seen.append(payload) or llm(payload)
    out = a.triage("eng")
    assert out["groups"][0]["devices"] == ["D1"] and len(seen) == 1 and a.saved == ["triage"]
    assert "DEVICES" in seen[0]["contents"][0]["parts"][0]["text"]


def rec(device, tag, rule="FLATLINE", site="INTAKE", name="Intake Well"):
    return {"device": device, "tag": tag, "rule_code": rule, "rule": "Flatline", "site_code": site, "site": name}


def test_links_come_from_issue_records():
    records = [rec("D1", "P1_PRESSURE"), rec("D2", "LEVEL"), rec("D3", "LEVEL", site="PH-X", name="X Pump House")]

    def linked(issues, devices=(), title="t"):
        return link_devices([{"title": title, "issues": issues, "devices": list(devices)}], records)[0]["devices"]

    assert linked(["FLATLINE Intake Well P1_PRESSURE"]) == ["D1"]  # site by name, no code from the model
    assert linked(["FLATLINE INTAKE"]) == ["D1", "D2"]             # no tag named: every match at the site
    assert linked(["OUT_OF_RANGE INTAKE P1_PRESSURE"]) == []       # no such open issue
    assert linked(["FLATLINE INTAKE P1_PRESSURE"], ["D3", "nope"]) == ["D1"]  # unsupported claims are dropped


URL = os.getenv("TEST_DATABASE_URL")


@pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")
def test_status_and_saving_on_a_real_database():
    import psycopg
    from psycopg.rows import dict_row

    from app.migrate import apply_migrations
    from app.services.agent_tools import AgentTools

    apply_migrations(URL)
    with psycopg.connect(URL, row_factory=dict_row) as conn:
        body = AgentTools(conn).data_quality_status()
        assert {"devices", "data_as_of", "checked_up_to"} <= body.keys()
        # the run can be saved: the migration allows the new agent name
        conn.execute("insert into wg.agent_run(agent, actor, model, input, status) "
                     "values ('data_quality', 't', 'm', 'q', 'ok')")
        conn.rollback()
