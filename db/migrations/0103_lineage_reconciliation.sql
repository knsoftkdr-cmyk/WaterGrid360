-- Tasks 5 and 7: approved report snapshots, and comparison with other sources.
create sequence wg.report_snapshot_ref_seq;
create table wg.report_snapshot (
    id           uuid primary key default gen_random_uuid(),
    ref          text not null unique default ('RS-' || lpad(nextval('wg.report_snapshot_ref_seq')::text, 5, '0')),
    tenant_id    uuid references wg.tenant(id) default wg.request_tenant(),
    report_id    text not null,
    title        text not null,
    params       jsonb not null,
    content      text not null,                        -- the report exactly as shown, as JSON text
    sha256       text not null,
    lineage      jsonb not null,                       -- tags, source files and rule versions behind it
    workflow_id  uuid not null references wg.workflow_instance(id),
    created_by   text not null,
    created_at   timestamptz not null default now()
);
create index report_snapshot_created on wg.report_snapshot(created_at desc);
create trigger report_snapshot_fixed before update or delete on wg.report_snapshot
    for each row execute function wg.refuse_change();
alter table wg.report_snapshot enable row level security;
create policy tenant_isolation on wg.report_snapshot to wg_tenant_app
    using (wg.tenant_ok(tenant_id)) with check (wg.tenant_ok(tenant_id));
revoke all on wg.report_snapshot from wg_tenant_app;
grant select, insert on wg.report_snapshot to wg_tenant_app;
grant usage on sequence wg.report_snapshot_ref_seq to wg_tenant_app;

-- Null tenant = a check of the Mirrant import itself.
alter table wg.reconciliation_run add column tenant_id uuid references wg.tenant(id);
alter table wg.reconciliation_run add column created_by text;
alter table wg.reconciliation_run enable row level security;
create policy tenant_isolation on wg.reconciliation_run to wg_tenant_app
    using (tenant_id is null or wg.tenant_ok(tenant_id)) with check (wg.tenant_ok(tenant_id));
