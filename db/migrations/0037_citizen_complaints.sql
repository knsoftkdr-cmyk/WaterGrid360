-- WG-033 citizen complaints and the public portal.
-- Citizens never sign in and never touch these tables directly: the public API runs as the table owner and only ever
-- reads one complaint, when the reference number and the mobile number on that complaint both match.
-- Name and mobile number are encrypted by the application; the mobile number is also kept as a keyed hash for matching.

create table wg.complaint (
    id                 uuid primary key default gen_random_uuid(),
    ref                text not null unique check (ref ~ '^CMP-[A-Z0-9]{8}$'),
    tenant_id          uuid references wg.tenant(id),
    name_enc           text not null,
    mobile_enc         text not null,
    mobile_hash        text,                          -- null once anonymised
    village            text not null check (length(village) between 2 and 80),
    category           text not null check (category in
                       ('no_supply', 'low_pressure', 'water_quality', 'leakage', 'pipe_damage', 'overflow', 'other')),
    description        text not null check (length(description) between 10 and 1500),
    latitude           numeric(8, 5) check (latitude between -90 and 90),
    longitude          numeric(8, 5) check (longitude between -180 and 180),
    language           text not null default 'en' check (language in ('en', 'te')),
    consent_at         timestamptz not null,
    status             text not null default 'new' check (status in ('new', 'assigned', 'in_progress', 'resolved', 'rejected')),
    priority           text not null default 'medium' check (priority in ('low', 'medium', 'high', 'critical')),
    site_id            uuid references wg.site(id),
    assigned_to        text,
    incident_id        uuid references wg.incident(id),
    first_response_at  timestamptz,
    resolution_note    text,
    resolved_at        timestamptz,
    upload_token_hash  text,
    upload_until       timestamptz,
    created_at         timestamptz not null default now(),
    updated_at         timestamptz not null default now(),
    anonymised_at      timestamptz,
    check ((latitude is null) = (longitude is null))
);
create index complaint_status_idx on wg.complaint(status, created_at desc);
create index complaint_mobile_idx on wg.complaint(mobile_hash, created_at desc);
create index complaint_tenant_idx on wg.complaint(tenant_id);

create table wg.complaint_event (
    id            bigint generated always as identity primary key,
    complaint_id  uuid not null references wg.complaint(id) on delete cascade,
    at            timestamptz not null default now(),
    actor         text not null,                      -- a username, 'citizen' or 'scheduler'
    action        text not null,                      -- machine code: registered, assigned, in_progress, update, resolved, rejected, note, ...
    from_status   text,
    to_status     text,
    note          text,
    public        boolean not null default false      -- true: the citizen sees this line when tracking
);
create index complaint_event_idx on wg.complaint_event(complaint_id, at);

create table wg.complaint_photo (
    id            uuid primary key default gen_random_uuid(),
    complaint_id  uuid not null references wg.complaint(id) on delete cascade,
    content_type  text not null check (content_type = 'image/jpeg'),   -- always re-encoded, which also removes EXIF data
    size_bytes    integer not null check (size_bytes between 1 and 8388608),
    sha256        text not null,
    data          bytea not null,
    created_at    timestamptz not null default now()
);
create index complaint_photo_idx on wg.complaint_photo(complaint_id);

-- Fixed-window request counters for the public endpoints. The key is a keyed hash, never a raw address or number.
create table wg.public_rate_limit (
    bucket        text not null,
    key_hash      text not null,
    window_start  timestamptz not null,
    hits          integer not null default 0,
    primary key (bucket, key_hash, window_start)
);

alter table wg.complaint enable row level security;
create policy tenant_isolation on wg.complaint to wg_tenant_app
    using (wg.tenant_ok(tenant_id)) with check (wg.tenant_ok(tenant_id));
alter table wg.complaint_event enable row level security;
create policy tenant_isolation on wg.complaint_event to wg_tenant_app
    using (complaint_id in (select id from wg.complaint)) with check (complaint_id in (select id from wg.complaint));
alter table wg.complaint_photo enable row level security;
create policy tenant_isolation on wg.complaint_photo to wg_tenant_app
    using (complaint_id in (select id from wg.complaint)) with check (complaint_id in (select id from wg.complaint));

-- Staff may read complaints and change only the triage and resolution fields; citizen-supplied fields are fixed.
revoke all on wg.complaint, wg.complaint_event, wg.complaint_photo, wg.public_rate_limit from wg_tenant_app;
grant select on wg.complaint to wg_tenant_app;
grant update (status, priority, site_id, assigned_to, incident_id, first_response_at, resolution_note, resolved_at,
              updated_at) on wg.complaint to wg_tenant_app;
grant select, insert on wg.complaint_event to wg_tenant_app;
grant select on wg.complaint_photo to wg_tenant_app;

-- Notifications also cover complaints.
alter table wg.notification add column complaint_id uuid references wg.complaint(id);
alter table wg.notification drop constraint notification_kind_check;
alter table wg.notification add constraint notification_kind_check check (kind in
    ('upcoming', 'due', 'overdue', 'submitted', 'approved', 'returned', 'sla_warning', 'sla_overdue', 'escalated',
     'complaint_new', 'complaint_assigned'));
drop policy tenant_isolation on wg.notification;
create policy tenant_isolation on wg.notification to wg_tenant_app
    using ((schedule_id is null or schedule_id in (select id from wg.maintenance_schedule))
       and (record_id is null or record_id in (select id from wg.maintenance_record))
       and (incident_id is null or incident_id in (select id from wg.incident))
       and (complaint_id is null or complaint_id in (select id from wg.complaint)))
    with check ((schedule_id is null or schedule_id in (select id from wg.maintenance_schedule))
       and (record_id is null or record_id in (select id from wg.maintenance_record))
       and (incident_id is null or incident_id in (select id from wg.incident))
       and (complaint_id is null or complaint_id in (select id from wg.complaint)));

-- Complaints are a fourth kind of SLA task. They have a response deadline like incidents do.
do $$
declare r record;
begin
    for r in select conname from pg_constraint where conrelid = 'wg.sla_policy'::regclass and contype = 'c'
             and (pg_get_constraintdef(oid) like '%''work_order''%' or pg_get_constraintdef(oid) like '%response_minutes IS NOT NULL%')
    loop
        execute format('alter table wg.sla_policy drop constraint %I', r.conname);
    end loop;
end $$;
alter table wg.sla_policy add constraint sla_policy_kind_check
    check (kind in ('incident', 'work_order', 'maintenance', 'complaint'));
alter table wg.sla_policy add constraint sla_policy_response_check
    check ((kind in ('incident', 'complaint')) = (response_minutes is not null));
alter table wg.sla_escalation drop constraint sla_escalation_item_kind_check;
alter table wg.sla_escalation add constraint sla_escalation_item_kind_check
    check (item_kind in ('incident', 'work_order', 'maintenance', 'complaint'));
insert into wg.sla_policy(kind, level, response_minutes, resolution_minutes, warn_minutes, escalate_after_minutes, escalate_admin_after_minutes) values
 ('complaint', 'critical',   30,   480,  120,  60,  240),
 ('complaint', 'high',      120,  1440,  240, 120,  480),
 ('complaint', 'medium',    480,  4320,  720, 240, 1440),
 ('complaint', 'low',      1440, 10080, 1440, 480, 2880);
