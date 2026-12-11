-- Incident workflow: Incident -> Assign -> Work -> Evidence -> Approval -> Audit.
-- WaterGrid never acts on field equipment; an incident records what people did and who approved it.

create sequence wg.incident_ref_seq;

create table wg.incident (
    id               uuid primary key default gen_random_uuid(),
    ref              text not null unique default ('INC-' || lpad(nextval('wg.incident_ref_seq')::text, 4, '0')),
    title            text not null check (length(title) between 3 and 200),
    description      text,
    category         text not null default 'other'
                     check (category in ('data_quality', 'equipment', 'water_quality', 'supply', 'energy', 'other')),
    severity         text not null check (severity in ('low', 'medium', 'high', 'critical')),
    status           text not null default 'open'
                     check (status in ('open', 'assigned', 'in_progress', 'pending_approval', 'closed')),
    site_id          uuid references wg.site(id),
    device_id        uuid references wg.device(id),
    quality_issue_id uuid references wg.quality_issue(id),
    reported_by      text not null,
    assigned_to      text,
    due_at           timestamptz,
    resolution       text,
    resolved_by      text,
    approved_by      text,
    created_at       timestamptz not null default now(),
    updated_at       timestamptz not null default now(),
    closed_at        timestamptz
);
create index incident_status_idx on wg.incident(status, severity);
create index incident_site_idx on wg.incident(site_id);
create unique index incident_open_issue_uq on wg.incident(quality_issue_id) where status <> 'closed';

create table wg.incident_event (
    id          bigint generated always as identity primary key,
    incident_id uuid not null references wg.incident(id) on delete cascade,
    at          timestamptz not null default now(),
    actor       text not null,
    action      text not null,
    from_status text,
    to_status   text,
    note        text
);
create index incident_event_idx on wg.incident_event(incident_id, at);

create table wg.incident_evidence (
    id          bigint generated always as identity primary key,
    incident_id uuid not null references wg.incident(id) on delete cascade,
    at          timestamptz not null default now(),
    actor       text not null,
    kind        text not null check (kind in ('note', 'photo', 'reading', 'document', 'link')),
    description text not null,
    url         text
);
create index incident_evidence_idx on wg.incident_evidence(incident_id);
