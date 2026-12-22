import httpx
import pytest

from app.services import ai_gateway
from app.services.agents import AgentError


def test_retries_then_counts_the_call(monkeypatch):
    replies = [httpx.Response(503, json={}),
               httpx.Response(200, json={"usageMetadata": {"promptTokenCount": 7, "candidatesTokenCount": 3}})]
    monkeypatch.setattr(ai_gateway.httpx, "post", lambda *a, **k: replies.pop(0))
    monkeypatch.setattr(ai_gateway.time, "sleep", lambda s: None)
    before = ai_gateway.stats()
    ai_gateway.gateway_caller("key", "m")({})
    after = ai_gateway.stats()
    assert after["calls"] == before["calls"] + 1 and after["retries"] == before["retries"] + 1
    assert after["tokens_in"] == before["tokens_in"] + 7


def test_failure_is_counted(monkeypatch):
    monkeypatch.setattr(ai_gateway.httpx, "post", lambda *a, **k: httpx.Response(400, json={"error": {"message": "bad"}}))
    before = ai_gateway.stats()["failed"]
    with pytest.raises(AgentError, match="400"):
        ai_gateway.gateway_caller("key", "m")({})
    assert ai_gateway.stats()["failed"] == before + 1
