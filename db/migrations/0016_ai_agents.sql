-- AI agents, phase 1 (Incident Investigator, Ask WaterGrid).
-- Agents only read data through WaterGrid's read-only tools. What they produce is stored here as a run (for audit)
-- and, for the investigator, as a suggestion that a person must accept or reject. Nothing acts on field equipment.

create table wg.agent_run (
    id            uuid primary key default gen_random_uuid(),
    agent         text not null check (agent in ('ask', 'investigator')),
    actor         text not null,                  -- the signed-in user who asked
    model         text not null,
    input         text not null,
    output        text,
    tool_calls    jsonb not null default '[]'::jsonb,   -- every tool the agent called, with its arguments
    status        text not null check (status in ('ok', 'error')),
    error         text,
    input_tokens  integer,
    output_tokens integer,
    duration_ms   integer,
    incident_id   uuid references wg.incident(id) on delete set null,
    created_at    timestamptz not null default now()
);
create index agent_run_actor_idx on wg.agent_run(actor, created_at desc);

create table wg.agent_suggestion (
    id           uuid primary key default gen_random_uuid(),
    run_id       uuid not null references wg.agent_run(id),
    incident_id  uuid not null references wg.incident(id) on delete cascade,
    content      jsonb not null,                  -- summary, causes with evidence, suggested work orders, data gaps
    status       text not null default 'pending' check (status in ('pending', 'accepted', 'rejected')),
    decided_by   text,
    decided_at   timestamptz,
    decision_note text,
    created_at   timestamptz not null default now()
);
create index agent_suggestion_incident_idx on wg.agent_suggestion(incident_id, created_at desc);
