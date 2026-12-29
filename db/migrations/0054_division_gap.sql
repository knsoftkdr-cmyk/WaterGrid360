-- Task 157: assessed required and available staff per division.
create table wg.division_gap (
    id          uuid primary key default gen_random_uuid(),
    tenant_id   uuid references wg.tenant(id),
    division    text not null,
    required    numeric(9, 2) not null check (required >= 0),
    available   numeric(9, 2) not null check (available >= 0),
    source      text not null,
    updated_by  text not null,
    updated_at  timestamptz not null default now()
);
create unique index division_gap_key on wg.division_gap (tenant_id, lower(division)) nulls not distinct;
alter table wg.division_gap enable row level security;
create policy tenant_isolation on wg.division_gap to wg_tenant_app
    using (wg.tenant_ok(tenant_id)) with check (wg.tenant_ok(tenant_id));
revoke all on wg.division_gap from wg_tenant_app;
grant select, insert, update, delete on wg.division_gap to wg_tenant_app;
