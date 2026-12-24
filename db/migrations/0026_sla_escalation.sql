-- WG-032 SLA and escalation engine. Deadlines are computed from these policies; nothing already stored is changed.
-- Level is the incident severity. Work orders inherit their incident's severity; a maintenance schedule has its own priority.

alter table wg.maintenance_schedule
    add column priority text not null default 'medium' check (priority in ('low', 'medium', 'high', 'critical'));

create table wg.sla_policy (
    kind                         text not null check (kind in ('incident', 'work_order', 'maintenance')),
    level                        text not null check (level in ('low', 'medium', 'high', 'critical')),
    response_minutes             integer check (response_minutes between 1 and 525600),   -- incidents only
    resolution_minutes           integer not null check (resolution_minutes between 1 and 525600),
    warn_minutes                 integer not null check (warn_minutes between 1 and 525600),
    escalate_after_minutes       integer not null check (escalate_after_minutes between 0 and 525600),
    escalate_admin_after_minutes integer not null check (escalate_admin_after_minutes between 0 and 525600),
    updated_by                   text,
    updated_at                   timestamptz not null default now(),
    primary key (kind, level),
    check ((kind = 'incident') = (response_minutes is not null)),
    check (response_minutes is null or response_minutes <= resolution_minutes),
    check (warn_minutes < resolution_minutes)
);
insert into wg.sla_policy(kind, level, response_minutes, resolution_minutes, warn_minutes, escalate_after_minutes, escalate_admin_after_minutes) values
 ('incident', 'critical',   15,   240,   60,  60,  240),
 ('incident', 'high',       60,  1440,  240, 120,  480),
 ('incident', 'medium',    240,  4320,  720, 240, 1440),
 ('incident', 'low',      1440, 10080, 1440, 480, 2880),
 ('work_order', 'critical', null,   240,   60,  60,  240),
 ('work_order', 'high',     null,  1440,  240, 120,  480),
 ('work_order', 'medium',   null,  4320,  720, 240, 1440),
 ('work_order', 'low',      null, 10080, 1440, 480, 2880),
 ('maintenance', 'critical', null,  1440,  240,  60,  240),
 ('maintenance', 'high',     null,  2880,  480, 120,  480),
 ('maintenance', 'medium',   null, 10080, 1440, 240, 1440),
 ('maintenance', 'low',      null, 20160, 2880, 480, 2880);

-- One row per escalation step of one task: the unique key is what stops repeats.
create table wg.sla_escalation (
    id          bigint generated always as identity primary key,
    item_kind   text not null check (item_kind in ('incident', 'work_order', 'maintenance')),
    item_id     uuid not null,
    item_ref    text not null,
    title       text not null,
    level       integer not null check (level in (1, 2)),
    reason      text not null check (reason in ('response', 'resolution')),
    site_id     uuid references wg.site(id),
    notified    text[] not null default '{}',
    created_at  timestamptz not null default now(),
    unique (item_kind, item_id, level)
);
create index sla_escalation_recent_idx on wg.sla_escalation(created_at desc);

-- Notifications also cover incidents now.
alter table wg.notification add column incident_id uuid references wg.incident(id);
alter table wg.notification drop constraint notification_kind_check;
alter table wg.notification add constraint notification_kind_check check (kind in
    ('upcoming', 'due', 'overdue', 'submitted', 'approved', 'returned', 'sla_warning', 'sla_overdue', 'escalated'));
drop policy tenant_isolation on wg.notification;
create policy tenant_isolation on wg.notification to wg_tenant_app
    using ((schedule_id is null or schedule_id in (select id from wg.maintenance_schedule))
       and (record_id is null or record_id in (select id from wg.maintenance_record))
       and (incident_id is null or incident_id in (select id from wg.incident)))
    with check ((schedule_id is null or schedule_id in (select id from wg.maintenance_schedule))
       and (record_id is null or record_id in (select id from wg.maintenance_record))
       and (incident_id is null or incident_id in (select id from wg.incident)));

alter table wg.sla_escalation enable row level security;
create policy tenant_isolation on wg.sla_escalation to wg_tenant_app
    using (site_id is null or site_id in (select id from wg.site))
    with check (site_id is null or site_id in (select id from wg.site));

revoke all on wg.sla_policy, wg.sla_escalation from wg_tenant_app;
grant select on wg.sla_policy to wg_tenant_app;
grant update (response_minutes, resolution_minutes, warn_minutes, escalate_after_minutes,
              escalate_admin_after_minutes, updated_by, updated_at) on wg.sla_policy to wg_tenant_app;
grant select on wg.sla_escalation to wg_tenant_app;

insert into wg.role_permission(role, permission) values ('admin', 'sla.manage') on conflict do nothing;
