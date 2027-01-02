-- Tank cleaning register: marks one preventive maintenance schedule per tank as its cleaning schedule. Records,
-- photos, approval, reminders and SOP checklists are the existing maintenance ones.
create table wg.tank_cleaning (
    site_id        uuid primary key references wg.site(id),
    schedule_id    uuid not null unique references wg.maintenance_schedule(id),
    months         integer not null default 6 check (months between 1 and 6),
    rule_reference text not null check (length(rule_reference) between 3 and 200),  -- the approved rule applied
    set_by         text not null,
    set_at         timestamptz not null default now()
);
alter table wg.tank_cleaning enable row level security;
create policy tenant_isolation on wg.tank_cleaning to wg_tenant_app
    using (site_id in (select id from wg.site)) with check (site_id in (select id from wg.site));
revoke all on wg.tank_cleaning from wg_tenant_app;
grant select, insert, update on wg.tank_cleaning to wg_tenant_app;
