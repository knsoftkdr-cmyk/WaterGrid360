-- Data quality rules & issues (backlog DATA-04, DATA-07) and audit trail (IAM-06)

create table wg.quality_rule (
    code        text primary key,
    name        text not null,
    description text not null,
    severity    text not null check (severity in ('info', 'warning', 'critical')),
    params      jsonb not null default '{}'::jsonb,
    enabled     boolean not null default true
);

create table wg.quality_issue (
    id          uuid primary key default gen_random_uuid(),
    tag_id      uuid not null references wg.tag(id),
    rule_code   text not null references wg.quality_rule(code),
    severity    text not null check (severity in ('info', 'warning', 'critical')),
    started_at  timestamptz not null,
    ended_at    timestamptz,
    detail      jsonb not null default '{}'::jsonb,
    status      text not null default 'open' check (status in ('open', 'acknowledged', 'resolved')),
    assigned_to text,
    created_at  timestamptz not null default now(),
    updated_at  timestamptz not null default now()
);
create index quality_issue_open_idx on wg.quality_issue(status, severity) where status <> 'resolved';
create index quality_issue_tag_idx on wg.quality_issue(tag_id);

create table wg.audit_log (
    id          bigint generated always as identity primary key,
    at          timestamptz not null default now(),
    actor       text not null,
    action      text not null,
    entity      text not null,
    entity_id   text,
    detail      jsonb not null default '{}'::jsonb
);
create index audit_log_entity_idx on wg.audit_log(entity, entity_id);

-- Rule catalogue. Each rule is grounded in a problem seen in the real Mirrant data
-- (see docs/Mirrant_Cloud_Live_Discovery_2026-12-09.md).
insert into wg.quality_rule (code, name, description, severity, params) values
 ('STALE',      'Stale data',          'No new reading for longer than the allowed gap (e.g. Nagarur sump since July).', 'critical', '{"max_gap_minutes": 30}'),
 ('RANGE',      'Out of physical range','Value outside the tag''s expected range (e.g. GLBR level 130 m).',             'critical', '{}'),
 ('STEP',       'Sudden step change',  'Level shift far beyond normal variation (e.g. chlorine 1 -> 328 mg/L).',      'critical', '{"window_hours": 6, "factor": 10}'),
 ('FLATLINE',   'Stuck sensor',        'Value unchanged for a long period (e.g. levels fixed at 0.01 m).',            'warning',  '{"min_hours": 12}'),
 ('PHYSICS',    'Cross-signal mismatch','Pump running but no flow, or flow without a running pump.',                  'warning',  '{}'),
 ('COUNTER',    'Counter inconsistency','Totaliser decreasing, or monthly kWh greater than total kWh.',                'warning',  '{}'),
 ('GAP',        'Missing samples',     'Expected 30-second samples missing inside a period.',                         'info',     '{"expected_seconds": 30}');
