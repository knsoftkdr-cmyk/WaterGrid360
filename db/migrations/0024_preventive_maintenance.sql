-- WG-030 preventive maintenance: schedules per asset and the record of what was done.
-- An asset is a site, optionally narrowed to one device and/or a named part (e.g. "Pump 2").
-- Uses the existing incident.assign (plan) and incident.work (record) permissions.

create sequence wg.maintenance_schedule_ref_seq;
create sequence wg.maintenance_record_ref_seq;

create table wg.maintenance_schedule (
    id             uuid primary key default gen_random_uuid(),
    ref            text not null unique default ('PM-' || lpad(nextval('wg.maintenance_schedule_ref_seq')::text, 4, '0')),
    site_id        uuid not null references wg.site(id),
    device_id      uuid references wg.device(id),
    component      text check (length(component) <= 80),
    title          text not null check (length(title) between 3 and 200),
    instructions   text check (length(instructions) <= 2000),
    interval_days  integer not null check (interval_days between 1 and 3650),
    next_due       date not null,
    last_done_on   date,
    assigned_to    text,
    active         boolean not null default true,
    created_by     text not null,
    created_at     timestamptz not null default now(),
    updated_at     timestamptz not null default now()
);
create index maintenance_schedule_due_idx on wg.maintenance_schedule(next_due) where active;
create index maintenance_schedule_device_idx on wg.maintenance_schedule(device_id);

-- History is append-only: the application has no update or delete for these rows.
create table wg.maintenance_record (
    id            uuid primary key default gen_random_uuid(),
    ref           text not null unique default ('MR-' || lpad(nextval('wg.maintenance_record_ref_seq')::text, 5, '0')),
    schedule_id   uuid references wg.maintenance_schedule(id),
    site_id       uuid not null references wg.site(id),
    device_id     uuid references wg.device(id),
    component     text,
    title         text not null check (length(title) between 3 and 200),
    due_on        date,
    performed_on  date not null,
    performed_by  text not null,
    outcome       text not null check (outcome in ('completed', 'partial', 'not_possible')),
    notes         text not null check (length(notes) between 10 and 2000),
    recorded_at   timestamptz not null default now()
);
create index maintenance_record_asset_idx on wg.maintenance_record(site_id, device_id, performed_on desc);

-- Tenant isolation (follows 0023_tenant_isolation): a row is visible only if its site and device are.
alter table wg.maintenance_schedule enable row level security;
create policy tenant_isolation on wg.maintenance_schedule to wg_tenant_app
    using (site_id in (select id from wg.site) and (device_id is null or device_id in (select id from wg.device)))
    with check (site_id in (select id from wg.site) and (device_id is null or device_id in (select id from wg.device)));

alter table wg.maintenance_record enable row level security;
create policy tenant_isolation on wg.maintenance_record to wg_tenant_app
    using (site_id in (select id from wg.site) and (device_id is null or device_id in (select id from wg.device)))
    with check (site_id in (select id from wg.site) and (device_id is null or device_id in (select id from wg.device)));

-- 0023 grants everything on new tables by default; narrow it so data requests cannot rewrite history.
revoke all on wg.maintenance_schedule, wg.maintenance_record from wg_tenant_app;
grant select, insert, update on wg.maintenance_schedule to wg_tenant_app;
grant select, insert on wg.maintenance_record to wg_tenant_app;
grant usage on sequence wg.maintenance_schedule_ref_seq, wg.maintenance_record_ref_seq to wg_tenant_app;
