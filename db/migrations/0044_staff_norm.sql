-- Task 143, staffing norm registry. A changed norm is a new row with a later effective date.
create table wg.staff_norm (
    id              uuid primary key default gen_random_uuid(),
    tenant_id       uuid references wg.tenant(id),
    component_type  text not null check (component_type in ('intake', 'headworks', 'pump_station', 'rsfp', 'ssfp',
                    'oht', 'gsr', 'raw_main', 'gravity_main', 'rising_main', 'distribution')),
    category        text not null check (category in ('jjm', 'legacy')),
    jurisdiction    text not null,
    unit            text not null check (unit in ('asset', 'km')),
    per_qty         numeric(7, 2) not null check (per_qty > 0),   -- staff are needed for this many assets or km
    staff           numeric(7, 3) not null check (staff >= 0),
    benchmark_staff numeric(7, 3) check (benchmark_staff >= 0),   -- CPHEEO figure for the same per_qty
    min_mld         numeric(8, 2) check (min_mld >= 0),
    max_mld         numeric(8, 2) check (max_mld >= min_mld),
    rounding        text not null default 'none' check (rounding in ('none', 'nearest', 'up')),
    source          text not null,
    note            text,                                          -- applicability or exception reason
    effective_from  date not null,
    approval_ref    text,
    approved_by     text,
    approved_at     timestamptz,
    created_by      text not null,
    created_at      timestamptz not null default now()
);
alter table wg.staff_norm enable row level security;
create policy tenant_isolation on wg.staff_norm to wg_tenant_app
    using (wg.tenant_ok(tenant_id)) with check (wg.tenant_ok(tenant_id));
revoke all on wg.staff_norm from wg_tenant_app;
grant select, insert, update, delete on wg.staff_norm to wg_tenant_app;
