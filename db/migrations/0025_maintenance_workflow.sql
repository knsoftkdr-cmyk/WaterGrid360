-- WG-030 follow-up: automatic maintenance work orders, engineer review, files and notifications.
-- Additive: existing rows keep their meaning (earlier maintenance records count as approved).

-- A work order now belongs to an incident OR to one round of a maintenance schedule.
alter table wg.work_order alter column incident_id drop not null;
alter table wg.work_order add column maintenance_schedule_id uuid references wg.maintenance_schedule(id);
alter table wg.work_order add column cycle_due date;
alter table wg.work_order add constraint work_order_one_parent check (
    (incident_id is not null and maintenance_schedule_id is null and cycle_due is null) or
    (incident_id is null and maintenance_schedule_id is not null and cycle_due is not null));
create unique index work_order_maintenance_cycle on wg.work_order(maintenance_schedule_id, cycle_due)
    where status <> 'cancelled';

alter table wg.maintenance_record
    add column review_status text not null default 'approved'
        check (review_status in ('submitted', 'approved', 'returned')),
    add column reviewed_by text,
    add column reviewed_at timestamptz,
    add column review_note text;
alter table wg.maintenance_record alter column review_status set default 'submitted';
create unique index maintenance_record_pending on wg.maintenance_record(schedule_id, due_on)
    where review_status = 'submitted';

create table wg.maintenance_file (
    id            uuid primary key default gen_random_uuid(),
    record_id     uuid not null references wg.maintenance_record(id),
    filename      text not null,
    content_type  text not null check (content_type in ('image/jpeg', 'image/png', 'image/webp', 'application/pdf')),
    size_bytes    integer not null check (size_bytes between 1 and 8388608),
    sha256        text not null,
    data          bytea not null,
    uploaded_by   text not null,
    created_at    timestamptz not null default now()
);
create index maintenance_file_record_idx on wg.maintenance_file(record_id);

create table wg.notification (
    id           bigint generated always as identity primary key,
    username     text not null,
    kind         text not null check (kind in ('upcoming', 'due', 'overdue', 'submitted', 'approved', 'returned')),
    title        text not null,
    schedule_id  uuid references wg.maintenance_schedule(id),
    record_id    uuid references wg.maintenance_record(id),
    dedupe_key   text not null,
    created_at   timestamptz not null default now(),
    read_at      timestamptz,
    emailed_at   timestamptz,
    unique (username, dedupe_key)
);

alter table wg.maintenance_file enable row level security;
create policy tenant_isolation on wg.maintenance_file to wg_tenant_app
    using (record_id in (select id from wg.maintenance_record))
    with check (record_id in (select id from wg.maintenance_record));
alter table wg.notification enable row level security;
create policy tenant_isolation on wg.notification to wg_tenant_app
    using ((schedule_id is null or schedule_id in (select id from wg.maintenance_schedule))
       and (record_id is null or record_id in (select id from wg.maintenance_record)))
    with check ((schedule_id is null or schedule_id in (select id from wg.maintenance_schedule))
       and (record_id is null or record_id in (select id from wg.maintenance_record)));

revoke all on wg.maintenance_file, wg.notification from wg_tenant_app;
grant select, insert on wg.maintenance_file to wg_tenant_app;
grant select, insert, update on wg.notification to wg_tenant_app;
grant update (review_status, reviewed_by, reviewed_at, review_note) on wg.maintenance_record to wg_tenant_app;
