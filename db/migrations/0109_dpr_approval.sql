-- Simple DPR approval: an engineer sends a DPR with its PDF, an administrator approves or rejects it.
-- Safe to run more than once, so it can be run in the Supabase SQL editor or by the migrate command.
insert into wg.role_permission(role, permission) values ('engineer', 'dpr.send'), ('admin', 'dpr.approve') on conflict do nothing;

create table if not exists wg.dpr (
    workflow_id    uuid primary key references wg.workflow_instance(id),
    tenant_id      uuid references wg.tenant(id) default wg.request_tenant(),
    site_id        uuid references wg.site(id),
    purpose        text not null check (length(purpose) between 10 and 1000),
    estimated_cost numeric(14, 2) check (estimated_cost > 0),       -- rupees
    filename       text not null,
    content_type   text not null default 'application/pdf' check (content_type = 'application/pdf'),
    size_bytes     integer not null check (size_bytes between 1 and 8388608),
    sha256         text not null,
    scan_status    text not null check (scan_status in ('basic', 'clean')),
    data           bytea not null,
    created_by     text not null,
    created_at     timestamptz not null default now()
);
drop trigger if exists dpr_fixed on wg.dpr;
create trigger dpr_fixed before update or delete on wg.dpr for each row execute function wg.refuse_change();

alter table wg.dpr enable row level security;
drop policy if exists tenant_isolation on wg.dpr;
create policy tenant_isolation on wg.dpr to wg_tenant_app
    using (wg.tenant_ok(tenant_id))
    with check (wg.tenant_ok(tenant_id) and workflow_id in (select id from wg.workflow_instance)
                and (site_id is null or site_id in (select id from wg.site)));
revoke all on wg.dpr from wg_tenant_app;
grant select, insert on wg.dpr to wg_tenant_app;

-- Items already running keep the old steps they started with.
update wg.workflow_template set status = 'retired' where code = 'dpr_approval' and version = 1 and status = 'active';
insert into wg.workflow_template(code, version, name, entity_type, status, created_by, activated_by, activated_at, definition) values
('dpr_approval', 2, 'DPR approval', 'dpr', 'active', 'system', 'system', now(), '{
  "states": [{"code": "submitted", "label": "Waiting for admin approval"},
             {"code": "approved", "label": "Approved", "final": true},
             {"code": "rejected", "label": "Rejected", "final": true}],
  "transitions": [
    {"action": "approve", "label": "Approve", "from": ["submitted"], "to": "approved", "permission": "dpr.approve", "second_person": true},
    {"action": "reject", "label": "Reject", "from": ["submitted"], "to": "rejected", "permission": "dpr.approve", "second_person": true, "note_required": true}]}')
on conflict (code, version) do nothing;

-- Recorded here because the SQL editor does not do it.
insert into wg.schema_migrations(name) values ('0108_shared_table_access.sql'), ('0109_dpr_approval.sql') on conflict do nothing;
