-- Task 1, dynamic workflow engine: templates per document type, and a history nobody can edit.
create table wg.workflow_template (
    id           uuid primary key default gen_random_uuid(),
    code         text not null check (code ~ '^[a-z][a-z0-9_]{2,40}$'),
    version      integer not null check (version > 0),
    name         text not null,
    entity_type  text not null check (entity_type ~ '^[a-z][a-z0-9_]{2,40}$'),
    definition   jsonb not null,                       -- {"states": [...], "transitions": [...]}, see services/workflow.py
    status       text not null default 'draft' check (status in ('draft', 'active', 'retired')),
    created_by   text not null,
    created_at   timestamptz not null default now(),
    activated_by text,
    activated_at timestamptz,
    unique (code, version),
    check (status <> 'active' or activated_by is not null)
);
create unique index workflow_template_active on wg.workflow_template(code) where status = 'active';

create sequence wg.workflow_ref_seq;
create table wg.workflow_instance (
    id           uuid primary key default gen_random_uuid(),
    ref          text not null unique default ('WF-' || lpad(nextval('wg.workflow_ref_seq')::text, 5, '0')),
    tenant_id    uuid references wg.tenant(id) default wg.request_tenant(),
    template_id  uuid not null references wg.workflow_template(id),   -- the version it started with, for good
    entity_type  text not null,
    entity_id    text,                                 -- id or reference number of the thing being approved
    title        text not null check (length(title) between 3 and 300),
    state        text not null,
    assigned_to  text,
    created_by   text not null,
    submitted_by text not null,                        -- who sent it last; that person cannot approve it
    due_at       timestamptz,
    escalated_at timestamptz,
    created_at   timestamptz not null default now(),
    updated_at   timestamptz not null default now(),
    finished_at  timestamptz
);
create index workflow_instance_open on wg.workflow_instance(due_at) where finished_at is null;
create index workflow_instance_entity on wg.workflow_instance(entity_type, entity_id);

create table wg.workflow_event (
    id          bigint generated always as identity primary key,
    instance_id uuid not null references wg.workflow_instance(id),
    at          timestamptz not null default now(),
    actor       text not null,
    action      text not null,
    from_state  text,
    to_state    text not null,
    note        text
);
create index workflow_event_idx on wg.workflow_event(instance_id, id);
create trigger workflow_event_fixed before update or delete on wg.workflow_event
    for each row execute function wg.refuse_change();

-- Once in use, a template version stays as it is; a change is a new version.
create or replace function wg.template_fixed() returns trigger language plpgsql as $$
begin
    if old.status <> 'draft' and (new.definition, new.code, new.version, new.entity_type)
       is distinct from (old.definition, old.code, old.version, old.entity_type) then
        raise exception 'an active workflow version cannot be changed; make a new version' using errcode = 'restrict_violation';
    end if;
    return new;
end $$;
create trigger workflow_template_fixed before update on wg.workflow_template
    for each row execute function wg.template_fixed();

alter table wg.workflow_instance enable row level security;
create policy tenant_isolation on wg.workflow_instance to wg_tenant_app
    using (wg.tenant_ok(tenant_id)) with check (wg.tenant_ok(tenant_id));
alter table wg.workflow_event enable row level security;
create policy tenant_isolation on wg.workflow_event to wg_tenant_app
    using (instance_id in (select id from wg.workflow_instance))
    with check (instance_id in (select id from wg.workflow_instance));
revoke all on wg.workflow_template, wg.workflow_instance, wg.workflow_event from wg_tenant_app;
grant select, insert on wg.workflow_template, wg.workflow_instance, wg.workflow_event to wg_tenant_app;
grant update (status, activated_by, activated_at) on wg.workflow_template to wg_tenant_app;
grant update (state, assigned_to, submitted_by, due_at, escalated_at, updated_at, finished_at)
    on wg.workflow_instance to wg_tenant_app;
grant usage on sequence wg.workflow_ref_seq to wg_tenant_app;

insert into wg.role_permission(role, permission) values
 ('admin', 'workflow.manage'),
 ('engineer', 'workflow.start'), ('supervisor', 'workflow.start'), ('ops_manager', 'workflow.start'), ('admin', 'workflow.start'),
 ('supervisor', 'workflow.review'), ('engineer', 'workflow.review'), ('ops_manager', 'workflow.review'), ('admin', 'workflow.review'),
 ('ops_manager', 'workflow.approve'), ('admin', 'workflow.approve')
on conflict do nothing;

-- Starting set. sla_hours is left out: no department time limit has been given for these yet.
insert into wg.workflow_template(code, version, name, entity_type, status, created_by, activated_by, activated_at, definition) values
('dpr_approval', 1, 'DPR approval', 'dpr', 'active', 'system', 'system', now(), '{
  "states": [{"code": "technical_review", "label": "Technical review"},
             {"code": "administrative_approval", "label": "Administrative approval"},
             {"code": "returned", "label": "Returned for correction"},
             {"code": "approved", "label": "Approved", "final": true},
             {"code": "rejected", "label": "Rejected", "final": true}],
  "transitions": [
    {"action": "clear", "label": "Technically cleared", "from": ["technical_review"], "to": "administrative_approval", "permission": "workflow.review", "second_person": true},
    {"action": "approve", "label": "Approve", "from": ["administrative_approval"], "to": "approved", "permission": "workflow.approve", "second_person": true},
    {"action": "return", "label": "Return", "from": ["technical_review", "administrative_approval"], "to": "returned", "permission": "workflow.review", "note_required": true},
    {"action": "resubmit", "label": "Send again", "from": ["returned"], "to": "technical_review", "permission": "workflow.start", "submits": true, "note_required": true},
    {"action": "reject", "label": "Reject", "from": ["administrative_approval"], "to": "rejected", "permission": "workflow.approve", "note_required": true, "second_person": true}]}'),
('complaint_closure', 1, 'Complaint closure approval', 'complaint', 'active', 'system', 'system', now(), '{
  "states": [{"code": "closure_requested", "label": "Closure requested"},
             {"code": "field_work", "label": "Back to field work"},
             {"code": "closed", "label": "Closure approved", "final": true}],
  "transitions": [
    {"action": "approve", "label": "Approve closure", "from": ["closure_requested"], "to": "closed", "permission": "incident.approve", "second_person": true},
    {"action": "return", "label": "Send back to field", "from": ["closure_requested"], "to": "field_work", "permission": "incident.approve", "note_required": true},
    {"action": "resubmit", "label": "Ask again", "from": ["field_work"], "to": "closure_requested", "permission": "incident.work", "submits": true, "note_required": true}]}'),
('report_publication', 1, 'Report publication', 'report_snapshot', 'active', 'system', 'system', now(), '{
  "states": [{"code": "draft", "label": "Waiting for approval"},
             {"code": "published", "label": "Published", "final": true},
             {"code": "rejected", "label": "Rejected", "final": true}],
  "transitions": [
    {"action": "approve", "label": "Publish", "from": ["draft"], "to": "published", "permission": "workflow.approve", "second_person": true},
    {"action": "reject", "label": "Reject", "from": ["draft"], "to": "rejected", "permission": "workflow.approve", "note_required": true}]}'),
('form_verification', 1, 'Field form verification', 'form_submission', 'active', 'system', 'system', now(), '{
  "states": [{"code": "submitted", "label": "Waiting for verification"},
             {"code": "verified", "label": "Verified", "final": true},
             {"code": "rejected", "label": "Rejected", "final": true}],
  "transitions": [
    {"action": "approve", "label": "Verify", "from": ["submitted"], "to": "verified", "permission": "incident.approve", "second_person": true},
    {"action": "reject", "label": "Reject", "from": ["submitted"], "to": "rejected", "permission": "incident.approve", "note_required": true}]}'),
('rule_change', 1, 'Business rule change', 'rule_change', 'active', 'system', 'system', now(), '{
  "states": [{"code": "proposed", "label": "Waiting for approval"},
             {"code": "approved", "label": "Approved", "final": true},
             {"code": "rejected", "label": "Rejected", "final": true}],
  "transitions": [
    {"action": "approve", "label": "Approve", "from": ["proposed"], "to": "approved", "permission": "workflow.approve", "second_person": true},
    {"action": "reject", "label": "Reject", "from": ["proposed"], "to": "rejected", "permission": "workflow.approve", "note_required": true}]}'),
('document_confirmation', 1, 'Extracted document confirmation', 'document', 'active', 'system', 'system', now(), '{
  "states": [{"code": "draft", "label": "Draft, not confirmed"},
             {"code": "confirmed", "label": "Confirmed by officer", "final": true},
             {"code": "rejected", "label": "Rejected", "final": true}],
  "transitions": [
    {"action": "confirm", "label": "Confirm", "from": ["draft"], "to": "confirmed", "permission": "workflow.review"},
    {"action": "reject", "label": "Reject", "from": ["draft"], "to": "rejected", "permission": "workflow.review", "note_required": true}]}');
