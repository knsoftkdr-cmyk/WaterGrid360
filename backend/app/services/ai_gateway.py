"""AI model gateway: the one place WaterGrid calls a model. Retries, a limit on calls at once, a log line and
running totals for every call. Questions, answers and the API key are never logged."""

from __future__ import annotations

import logging
import threading
import time
from typing import Callable

import httpx

from .agents import AgentError

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
RETRY_STATUS = (429, 500, 503)  # the service is sometimes briefly overloaded: wait and retry
ATTEMPTS = 3
MAX_AT_ONCE = 4

log = logging.getLogger("uvicorn.error")
_slots = threading.BoundedSemaphore(MAX_AT_ONCE)
_lock = threading.Lock()
# Since this server process started.
STATS = {"calls": 0, "failed": 0, "retries": 0, "tokens_in": 0, "tokens_out": 0, "ms": 0, "last_error": None}


def stats() -> dict:
    with _lock:
        s = dict(STATS)
    s["avg_ms"] = round(s.pop("ms") / s["calls"]) if s["calls"] else None
    return s


def _record(model: str, started: float, retries: int, usage: dict, error: str | None) -> None:
    ms = round((time.monotonic() - started) * 1000)
    tin, tout = usage.get("promptTokenCount") or 0, usage.get("candidatesTokenCount") or 0
    with _lock:
        STATS["calls"] += 1
        STATS["retries"] += retries
        STATS["ms"] += ms
        STATS["tokens_in"] += tin
        STATS["tokens_out"] += tout
        if error:
            STATS["failed"] += 1
            STATS["last_error"] = error
    log.info("ai call model=%s ms=%s retries=%s tokens=%s/%s %s", model, ms, retries, tin, tout,
             f"failed: {error}" if error else "ok")


def gateway_caller(api_key: str, model: str, timeout: float = 60,
                   attempts: int = ATTEMPTS) -> Callable[[dict], dict]:
    def call(payload: dict) -> dict:
        started, retries = time.monotonic(), 0
        try:
            with _slots:
                while True:
                    try:
                        r = httpx.post(GEMINI_URL.format(model=model), json=payload, timeout=timeout,
                                       headers={"x-goog-api-key": api_key, "Content-Type": "application/json"})
                    except httpx.HTTPError as exc:
                        raise AgentError(f"Could not reach the AI service: {exc.__class__.__name__}") from exc
                    if r.status_code not in RETRY_STATUS or retries == attempts - 1:
                        break
                    time.sleep(2 + 4 * retries)
                    retries += 1
            if r.status_code != 200:
                try:
                    msg = r.json().get("error", {}).get("message", "")
                except ValueError:
                    msg = r.text[:200]
                raise AgentError(f"AI service error {r.status_code}: {msg[:300]}")
            body = r.json()
        except AgentError as exc:
            _record(model, started, retries, {}, str(exc)[:200])
            raise
        _record(model, started, retries, body.get("usageMetadata") or {}, None)
        return body
    return call
