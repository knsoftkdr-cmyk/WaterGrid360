import json

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from ..config import get_settings
from ..services.leak_findings import findings
from ..services.conflicts import find_conflicts
from ..services.emergency import affected_assets, playbook
from ..services.messages import agent_messages
from ..services.shadow import shadow
from ..services.agent_tools import AgentTools
from ..services.agents import Agent, AgentError, SuggestionRepo, latest_run, link_devices
from ..services.ai_gateway import gateway_caller, stats as gateway_stats
from ..services.ai_accuracy import accuracy
from ..services.auth import User
from ..services.replay import replay as run_replay
from ..services.incident_flow import WorkflowError
from ..services.incident_repo import IncidentRepo
from .deps import active_user, require, tenant_conn

router = APIRouter(prefix="/api/v1", tags=["agents"])


class Turn(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    text: str = Field(max_length=4000)


class Ask(BaseModel):
    question: str = Field(min_length=2, max_length=1000)
    history: list[Turn] = Field(default_factory=list, max_length=12)
    language: str = Field(default="en", pattern="^(en|te)$")  # the screen language the person chose


class Decision(BaseModel):
    accept: bool
    note: str | None = Field(default=None, max_length=1000)
    work_orders: list[int] = Field(default_factory=list, max_length=4)  # indexes of suggested work orders to create


def get_llm():
    """The model caller; tests replace this dependency with a fake."""
    s = get_settings()
    if not s.gemini_api_key.strip():
        raise HTTPException(503, "AI agents are not set up: add GEMINI_API_KEY to the server's .env file")
    return gateway_caller(s.gemini_api_key.strip(), s.gemini_model), s.gemini_model


def get_verifier():
    """The second model (Task 50), or None when not set up or the same as the first model."""
    s = get_settings()
    model = s.gemini_verify_model.strip()
    if not s.gemini_api_key.strip() or not model or model == s.gemini_model:
        return None
    return gateway_caller(s.gemini_api_key.strip(), model, timeout=30, attempts=1), model


def get_conn(request: Request):
    with tenant_conn(request) as conn:
        yield conn


@router.get("/agents/status")
def status() -> dict:
    s = get_settings()
    return {"enabled": bool(s.gemini_api_key.strip()), "model": s.gemini_model}


@router.post("/agents/ask")
def ask(body: Ask, user: User = Depends(active_user), llm=Depends(get_llm), conn=Depends(get_conn),
        verifier=Depends(get_verifier)) -> dict:
    """Ask WaterGrid: questions answered from WaterGrid data through read-only tools."""
    call, model = llm
    try:
        return Agent(conn, call, model, get_settings().data_mode, verifier).ask(
            user.username, body.question.strip(), [h.model_dump() for h in body.history], body.language)
    except AgentError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.post("/incidents/{ref}/investigate")
def investigate(ref: str, user: User = Depends(require("incident.work")), llm=Depends(get_llm),
                conn=Depends(get_conn)) -> dict:
    """Incident Investigator: probable causes with evidence and suggested work orders, for a person to review."""
    call, model = llm
    try:
        return Agent(conn, call, model, get_settings().data_mode, get_verifier()).investigate(user.username, ref)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except AgentError as exc:
        raise HTTPException(502, str(exc)) from exc


def _emergency(conn, ref: str) -> tuple[dict, dict, list[dict]]:
    incident = IncidentRepo(conn).get(ref)
    if incident is None:
        raise HTTPException(404, "Incident not found")
    assets = affected_assets(conn, incident)
    return incident, assets, playbook(incident, assets)


@router.get("/incidents/{ref}/emergency")
def emergency(ref: str, conn=Depends(get_conn)) -> dict:
    """Affected assets, the fixed first actions and the latest AI advice. No model call."""
    incident, assets, actions = _emergency(conn, ref)
    row = conn.execute("select output, model, actor, created_at from wg.agent_run where agent = 'emergency'"
                       " and status = 'ok' and incident_id = %s order by created_at desc limit 1",
                       (incident["id"],)).fetchone()
    ai = {**json.loads(row["output"]), "model": row["model"], "created_by": row["actor"],
          "created_at": row["created_at"]} if row else None
    return {"severity": incident["severity"], "assets": assets, "actions": actions, "ai": ai,
            "ai_enabled": bool(get_settings().gemini_api_key.strip())}


@router.post("/incidents/{ref}/emergency")
def emergency_ai(ref: str, user: User = Depends(require("incident.work")), llm=Depends(get_llm),
                 conn=Depends(get_conn)) -> dict:
    call, model = llm
    incident, assets, actions = _emergency(conn, ref)
    try:
        return Agent(conn, call, model, get_settings().data_mode, get_verifier()).emergency_advice(
            user.username, incident, assets, actions)
    except AgentError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get("/incidents/{ref}/suggestions")
def suggestions(ref: str, conn=Depends(get_conn)) -> list[dict]:
    return SuggestionRepo(conn).for_incident(ref)


@router.post("/suggestions/{suggestion_id}/decide")
def decide(suggestion_id: str, body: Decision, user: User = Depends(require("incident.assign")),
           conn=Depends(get_conn)) -> dict:
    """An engineer accepts (optionally creating the chosen work orders) or rejects an AI suggestion."""
    incidents = IncidentRepo(conn)
    try:
        row = SuggestionRepo(conn).decide(
            suggestion_id, user.username, body.accept, (body.note or "").strip() or None, body.work_orders,
            lambda ref, task: incidents.add_work_order(ref, user.username, task, None, None))
    except (ValueError, WorkflowError) as exc:
        raise HTTPException(409, str(exc)) from exc
    if row is None:
        raise HTTPException(404, "Suggestion not found")
    return row


@router.get("/agents/briefing")
def latest_briefing(conn=Depends(get_conn)) -> dict | None:
    return latest_run(conn, "briefing")


@router.post("/agents/briefing")
def new_briefing(user: User = Depends(require("incident.work")), llm=Depends(get_llm), conn=Depends(get_conn)) -> dict:
    """Daily Briefing: yesterday's supply and energy, what needs attention, overdue work, faulty sensors (EN + TE)."""
    call, model = llm
    try:
        return Agent(conn, call, model, get_settings().data_mode, get_verifier()).briefing(user.username)
    except AgentError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get("/agents/tanks")
def tanks(conn=Depends(get_conn)) -> dict:
    """Tank management: live tank states (no AI needed) and the latest saved AI advice."""
    return {**AgentTools(conn, get_settings().data_mode).tank_status(), "advice": latest_run(conn, "tank")}


@router.post("/agents/tanks")
def new_tank_advice(user: User = Depends(require("incident.work")), llm=Depends(get_llm),
                    conn=Depends(get_conn)) -> dict:
    call, model = llm
    try:
        return Agent(conn, call, model, get_settings().data_mode, get_verifier()).tank_advice(user.username)
    except AgentError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get("/agents/water-quality")
def water_quality(conn=Depends(get_conn)) -> dict:
    """Water quality: latest readings checked by fixed rules (no AI needed) and the latest saved AI advice."""
    return {**AgentTools(conn, get_settings().data_mode).water_quality_status(),
            "advice": latest_run(conn, "water_quality")}


@router.post("/agents/water-quality")
def new_water_quality_advice(user: User = Depends(require("incident.work")), llm=Depends(get_llm),
                             conn=Depends(get_conn)) -> dict:
    call, model = llm
    try:
        return Agent(conn, call, model, get_settings().data_mode, get_verifier()).quality_advice(user.username)
    except AgentError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get("/agents/treatment")
def treatment(conn=Depends(get_conn)) -> dict:
    """Treatment intelligence: plant checks from fixed rules (no AI needed) and the latest saved AI advice."""
    return {**AgentTools(conn, get_settings().data_mode).treatment_status(), "advice": latest_run(conn, "treatment")}


@router.post("/agents/treatment")
def new_treatment_advice(user: User = Depends(require("incident.work")), llm=Depends(get_llm),
                         conn=Depends(get_conn)) -> dict:
    call, model = llm
    try:
        return Agent(conn, call, model, get_settings().data_mode, get_verifier()).treatment_advice(user.username)
    except AgentError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get("/agents/energy")
def energy(conn=Depends(get_conn)) -> dict:
    """Energy optimisation: kWh per m3 checks from fixed rules (no AI needed) and the latest saved AI advice."""
    return {**AgentTools(conn, get_settings().data_mode).energy_status(), "advice": latest_run(conn, "energy")}


@router.post("/agents/energy")
def new_energy_advice(user: User = Depends(require("incident.work")), llm=Depends(get_llm),
                      conn=Depends(get_conn)) -> dict:
    call, model = llm
    try:
        return Agent(conn, call, model, get_settings().data_mode, get_verifier()).energy_advice(user.username)
    except AgentError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get("/agents/distribution")
def distribution(conn=Depends(get_conn)) -> dict:
    """Distribution intelligence: daily supply checks from fixed rules (no AI needed) and the latest saved AI advice."""
    return {**AgentTools(conn, get_settings().data_mode).distribution_status(),
            "advice": latest_run(conn, "distribution")}


@router.post("/agents/distribution")
def new_distribution_advice(user: User = Depends(require("incident.work")), llm=Depends(get_llm),
                            conn=Depends(get_conn)) -> dict:
    call, model = llm
    try:
        return Agent(conn, call, model, get_settings().data_mode, get_verifier()).distribution_advice(user.username)
    except AgentError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get("/agents/leakage")
def leakage(conn=Depends(get_conn)) -> dict:
    """Leakage intelligence: balance and night flow checks from fixed rules and the latest saved AI advice."""
    tools = AgentTools(conn, get_settings().data_mode)
    status = tools.leakage_status()
    return {**status, **findings(tools, status), "advice": latest_run(conn, "leakage")}


@router.post("/agents/leakage")
def new_leakage_advice(user: User = Depends(require("incident.work")), llm=Depends(get_llm),
                       conn=Depends(get_conn)) -> dict:
    call, model = llm
    try:
        return Agent(conn, call, model, get_settings().data_mode, get_verifier()).leakage_advice(user.username)
    except AgentError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get("/agents/pressure")
def pressure(conn=Depends(get_conn)) -> dict:
    """Pressure intelligence: each pressure sensor against its own usual, and the latest saved AI advice."""
    return {**AgentTools(conn, get_settings().data_mode).pressure_status(), "advice": latest_run(conn, "pressure")}


@router.post("/agents/pressure")
def new_pressure_advice(user: User = Depends(require("incident.work")), llm=Depends(get_llm),
                        conn=Depends(get_conn)) -> dict:
    call, model = llm
    try:
        return Agent(conn, call, model, get_settings().data_mode, get_verifier()).pressure_advice(user.username)
    except AgentError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get("/agents/supervisor")
def supervisor(conn=Depends(get_conn)) -> dict:
    """Supervisory AI: the other agents' rule results in priority order, and the latest saved AI advice."""
    status = AgentTools(conn, get_settings().data_mode).supervisor_status()
    advice = {area: (latest_run(conn, agent) or {}).get("actions", []) for area, agent in (
        ("Water quality", "water_quality"), ("Tanks", "tank"), ("Distribution", "distribution"), ("Pressure", "pressure"),
        ("Leakage", "leakage"), ("Treatment", "treatment"), ("Energy", "energy"))}
    return {**status, "messages": agent_messages(status["items"]), "conflicts": find_conflicts(status["items"], advice), "advice": latest_run(conn, "supervisor")}


@router.post("/agents/supervisor")
def new_supervisor_advice(user: User = Depends(require("incident.work")), llm=Depends(get_llm),
                          conn=Depends(get_conn)) -> dict:
    call, model = llm
    try:
        return Agent(conn, call, model, get_settings().data_mode, get_verifier()).supervisor_advice(user.username)
    except AgentError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get("/agents/gateway")
def gateway() -> dict:
    """AI model gateway: calls, failures, retries, tokens and average time since the server started."""
    return {"model": get_settings().gemini_model, **gateway_stats()}


@router.get("/agents/replay")
def scenario_replay(days: int = Query(7, ge=1, le=30), conn=Depends(get_conn)) -> dict:
    """Historical scenario replay: read-only."""
    return run_replay(conn, get_settings().data_mode, days)


@router.get("/agents/accuracy")
def ai_accuracy(conn=Depends(get_conn)) -> dict:
    """AI accuracy monitoring: read-only."""
    return accuracy(conn)


@router.get("/agents/shadow")
def shadow_mode(conn=Depends(get_conn)) -> dict:
    """AI shadow mode: read-only."""
    return shadow(conn)


@router.get("/agents/memory")
def shared_memory(conn=Depends(get_conn)) -> dict:
    """Shared AI memory: exactly what the advice agents are given from before."""
    return AgentTools(conn, get_settings().data_mode).shared_memory()


@router.get("/agents/data-quality")
def data_quality(conn=Depends(get_conn)) -> dict:
    """Data quality agent: each device's data trust state from fixed rules, and the latest saved AI advice."""
    return {**AgentTools(conn, get_settings().data_mode).data_quality_status(),
            "advice": latest_run(conn, "data_quality")}


@router.post("/agents/data-quality")
def new_data_quality_advice(user: User = Depends(require("quality.acknowledge")), llm=Depends(get_llm),
                            conn=Depends(get_conn)) -> dict:
    call, model = llm
    try:
        return Agent(conn, call, model, get_settings().data_mode, get_verifier()).data_quality_advice(user.username)
    except AgentError as exc:
        raise HTTPException(502, str(exc)) from exc


@router.get("/agents/triage")
def latest_triage(conn=Depends(get_conn)) -> dict | None:
    run = latest_run(conn, "triage")
    if run:  # relink on every load, so older analyses get links and resolved issues lose them
        run["groups"] = link_devices(run["groups"], AgentTools(conn, get_settings().data_mode).issue_records())
    return run


@router.post("/agents/triage")
def new_triage(user: User = Depends(require("quality.acknowledge")), llm=Depends(get_llm),
               conn=Depends(get_conn)) -> dict:
    """Data Quality Triage: groups open issues by root cause and separates sensor faults from real problems."""
    call, model = llm
    try:
        return Agent(conn, call, model, get_settings().data_mode, get_verifier()).triage(user.username)
    except AgentError as exc:
        raise HTTPException(502, str(exc)) from exc
