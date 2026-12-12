-- Vertical slice: photo/file evidence and work orders inside an incident.
-- Work orders are tasks people do in the field; WaterGrid only records them, it never operates equipment.

create table wg.evidence_file (
    id            uuid primary key default gen_random_uuid(),
    evidence_id   bigint not null unique references wg.incident_evidence(id) on delete cascade,
    filename      text not null,
    content_type  text not null check (content_type in ('image/jpeg', 'image/png', 'image/webp', 'application/pdf')),
    size_bytes    integer not null check (size_bytes between 1 and 8388608),
    sha256        text not null,
    data          bytea not null,
    created_at    timestamptz not null default now()
);

create sequence wg.work_order_ref_seq;
create table wg.work_order (
    id           uuid primary key default gen_random_uuid(),
    ref          text not null unique default ('WO-' || lpad(nextval('wg.work_order_ref_seq')::text, 4, '0')),
    incident_id  uuid not null references wg.incident(id) on delete cascade,
    task         text not null check (length(task) between 3 and 500),
    assigned_to  text,
    due_at       timestamptz,
    status       text not null default 'open' check (status in ('open', 'done', 'cancelled')),
    created_by   text not null,
    created_at   timestamptz not null default now(),
    done_by      text,
    done_at      timestamptz,
    done_note    text
);
create index work_order_incident_idx on wg.work_order(incident_id);
create index work_order_open_idx on wg.work_order(assigned_to) where status = 'open';
