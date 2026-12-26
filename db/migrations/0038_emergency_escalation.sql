-- P1 Emergency Intelligence: escalation hierarchy (Operator -> Supervisor -> Operations Manager), acknowledgement,
-- severity rules and human approval of physical equipment actions.
-- Extends the WG-032 SLA engine: the response and resolution time limits stay in wg.sla_policy and the history stays in
-- wg.sla_escalation. WaterGrid still never operates field equipment; an approval only allows a person to do the work.

-- ---- roles
insert into wg.app_role(code, name, description, rank) values
 ('supervisor', 'Supervisor', 'Shift / section supervisor: receives escalations, assigns work, approves fixes and equipment actions.', 3),
 ('ops_manager', 'Operations Manager', 'Top of the escalation hierarchy: everything a supervisor can do, plus alert rules.', 3)
on conflict (code) do nothing;

insert into wg.role_permission(role, permission)
select r, p from unnest(array['supervisor', 'ops_manager']) r,
     unnest(array['incident.create', 'incident.work', 'incident.assign', 'incident.approve', 'incident.escalate',
                  'equipment.authorize', 'quality.acknowledge', 'alerts.acknowledge']) p
on conflict do nothing;
insert into wg.role_permission(role, permission) values
 ('ops_manager', 'alerts.manage'),
 ('operator', 'incident.escalate'), ('engineer', 'incident.escalate'), ('admin', 'incident.escalate'),
 ('engineer', 'equipment.authorize'), ('admin', 'equipment.authorize')
on conflict do nothing;

-- ---- the hierarchy and the severity rules
create table wg.escalation_level (
    level         integer primary key check (level between 1 and 3),
    name          text not null check (length(name) between 2 and 60),
    role          text not null references wg.app_role(code),
    fallback_role text not null references wg.app_role(code),   -- told when nobody active has the role
    updated_by    text,
    updated_at    timestamptz not null default now()
);
insert into wg.escalation_level(level, name, role, fallback_role) values
 (1, 'Operator', 'operator', 'engineer'),
 (2, 'Supervisor', 'supervisor', 'engineer'),
 (3, 'Operations Manager', 'ops_manager', 'admin');

create table wg.escalation_rule (
    severity           text primary key check (severity in ('low', 'medium', 'high', 'critical')),
    start_level        integer not null check (start_level between 1 and 3),
    max_level          integer not null check (max_level between 1 and 3),
    level2_ack_minutes integer not null check (level2_ack_minutes between 1 and 525600),
    notify_next_level  boolean not null default false,     -- also tell the level above, for information
    updated_by         text,
    updated_at         timestamptz not null default now(),
    check (start_level <= max_level)
);
insert into wg.escalation_rule(severity, start_level, max_level, level2_ack_minutes, notify_next_level) values
 ('critical', 1, 3, 15, true),
 ('high', 1, 3, 60, false),
 ('medium', 1, 3, 240, false),
 ('low', 1, 2, 1440, false);

-- ---- incidents: who has acknowledged, and where the incident stands in the hierarchy
alter table wg.incident
    add column escalation_level integer not null default 1 check (escalation_level between 1 and 3),
    add column level_since      timestamptz not null default now(),   -- the running timer starts here
    add column escalation_cycle integer not null default 0,           -- goes up when a closed incident is reopened
    add column acknowledged_by  text,
    add column acknowledged_at  timestamptz;

-- Incidents a person already responded to count as acknowledged, so nothing old escalates again and SLA history
-- does not change. The rest get a fresh response window starting now (level_since = now()).
update wg.incident i set acknowledged_at = e.at, acknowledged_by = e.actor
  from (select distinct on (incident_id) incident_id, at, actor from wg.incident_event
         where to_status in ('assigned', 'in_progress', 'pending_approval', 'closed')
           and actor not in ('system', 'scheduler')
         order by incident_id, at, id) e
 where e.incident_id = i.id;

-- ---- escalation history: the existing table, now with up to three levels, manual steps and the people involved
alter table wg.sla_escalation drop constraint sla_escalation_level_check;
alter table wg.sla_escalation drop constraint sla_escalation_reason_check;
alter table wg.sla_escalation drop constraint sla_escalation_item_kind_item_id_level_key;
alter table wg.sla_escalation
    add column cycle        integer not null default 0,
    add column level_name   text,
    add column escalated_by text,        -- null = the scheduler
    add column owner        text,        -- who the incident was assigned to at that moment
    add column note         text;

-- Old incident steps were 1 = engineer, 2 = administrator. They become hierarchy levels 2 and 3.
update wg.sla_escalation set level = level + 1 where item_kind = 'incident';
update wg.incident i set escalation_level = e.level
  from (select item_id, max(level) as level from wg.sla_escalation where item_kind = 'incident' group by item_id) e
 where e.item_id = i.id;

alter table wg.sla_escalation add constraint sla_escalation_level_check check (level between 1 and 3);
alter table wg.sla_escalation add constraint sla_escalation_reason_check
    check (reason in ('response', 'resolution', 'manual'));
alter table wg.sla_escalation add constraint sla_escalation_once unique (item_kind, item_id, level, cycle);

-- ---- equipment actions are work orders that need a second person's approval
alter table wg.work_order
    add column equipment_control boolean not null default false,
    add column approval_status   text check (approval_status in ('pending', 'approved', 'rejected')),
    add column approved_by       text,
    add column approved_at       timestamptz,
    add column approval_note     text;
alter table wg.work_order add constraint work_order_approval_shape
    check (equipment_control = (approval_status is not null));
alter table wg.work_order add constraint work_order_no_unapproved_equipment
    check (not equipment_control or status <> 'done' or approval_status = 'approved');
alter table wg.work_order add constraint work_order_second_person
    check (approval_status is distinct from 'approved'
           or (approved_by is not null and lower(approved_by) <> lower(created_by)));

-- ---- notifications and AI runs
alter table wg.notification drop constraint notification_kind_check;
alter table wg.notification add constraint notification_kind_check check (kind in
    ('upcoming', 'due', 'overdue', 'submitted', 'approved', 'returned', 'sla_warning', 'sla_overdue', 'escalated',
     'complaint_new', 'complaint_assigned', 'incident_new', 'equipment_request', 'equipment_decision'));

alter table wg.agent_run drop constraint agent_run_agent_check;
alter table wg.agent_run add constraint agent_run_agent_check check (agent in
    ('ask', 'investigator', 'briefing', 'triage', 'tank', 'water_quality', 'treatment', 'energy', 'distribution',
     'leakage', 'pressure', 'supervisor', 'data_quality', 'emergency'));

-- ---- access for signed-in requests (see 0023)
revoke all on wg.escalation_level, wg.escalation_rule from wg_tenant_app;
grant select on wg.escalation_level, wg.escalation_rule to wg_tenant_app;
grant update (name, role, fallback_role, updated_by, updated_at) on wg.escalation_level to wg_tenant_app;
grant update (start_level, max_level, level2_ack_minutes, notify_next_level, updated_by, updated_at)
    on wg.escalation_rule to wg_tenant_app;
grant insert on wg.sla_escalation to wg_tenant_app;   -- manual escalation; RLS still limits it to visible sites
