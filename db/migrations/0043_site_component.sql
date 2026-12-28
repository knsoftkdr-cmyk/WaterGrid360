-- Task 142, component inventory and duty category. One site can hold several components (e.g. a tank inside a plant).
create table wg.site_component (
    id              uuid primary key default gen_random_uuid(),
    site_id         uuid not null references wg.site(id),
    component_type  text not null check (component_type in ('intake', 'headworks', 'pump_station', 'rsfp', 'ssfp',
                    'oht', 'gsr', 'raw_main', 'gravity_main', 'rising_main', 'distribution', 'not_staffed')),
    skill_level     text check (skill_level in ('highly_skilled', 'skilled', 'semi_skilled')),
    village_position text check (village_position in ('in_village', 'out_village')),
    co_located      boolean not null default false,   -- true: shares premises with another component
    op_status       text not null default 'operational'
                    check (op_status in ('operational', 'not_operational', 'under_construction')),
    updated_by      text not null,
    updated_at      timestamptz not null default now(),
    unique (site_id, component_type)
);
alter table wg.site_component enable row level security;
create policy tenant_isolation on wg.site_component to wg_tenant_app
    using (site_id in (select id from wg.site)) with check (site_id in (select id from wg.site));
revoke all on wg.site_component from wg_tenant_app;
grant select, insert, update, delete on wg.site_component to wg_tenant_app;
