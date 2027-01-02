-- Chlorination control evidence. Records only: nothing here doses or controls equipment. Nothing is seeded.
create table wg.chlorination_unit (
    id uuid primary key default gen_random_uuid(),
    site_id uuid not null references wg.site(id),
    name text not null, serial_no text, installation_ref text not null, installed_on date not null,
    schedule_id uuid references wg.maintenance_schedule(id),
    frc_interval_hours int check (frc_interval_hours > 0), frc_interval_ref text,
    created_by text not null, approved_by text, approved_at timestamptz,
    unique (site_id, name),
    check (frc_interval_hours is null or frc_interval_ref is not null)
);
create table wg.treatment_sop (
    id uuid primary key default gen_random_uuid(),
    site_id uuid not null references wg.site(id),
    title text not null, reference text not null, created_by text not null, approved_by text, approved_at timestamptz
);
create table wg.chlorination_record (
    id uuid primary key default gen_random_uuid(),
    site_id uuid not null references wg.site(id),
    unit_id uuid references wg.chlorination_unit(id),
    kind text not null check (kind in ('function_check', 'dosing', 'corrective')),
    happened_at timestamptz not null,
    working boolean,                      -- function checks
    quantity numeric check (quantity > 0), quantity_unit text, chemical text,   -- what was actually dosed
    note text not null,
    sop_id uuid references wg.treatment_sop(id),
    incident_id uuid references wg.incident(id),
    recorded_by text not null, recorded_at timestamptz not null default now(),
    verified_by text, verified_at timestamptz,
    check (kind <> 'function_check' or working is not null),
    check (kind <> 'dosing' or (quantity is not null and quantity_unit is not null and chemical is not null))
);
create table wg.chlorination_incident (       -- one open incident per site and issue
    site_id uuid not null references wg.site(id), issue text not null,
    incident_id uuid not null references wg.incident(id) on delete cascade,
    primary key (site_id, issue, incident_id)
);
do $$
declare t text;
begin
    foreach t in array array['chlorination_unit','treatment_sop','chlorination_record','chlorination_incident'] loop
        execute format('alter table wg.%I enable row level security', t);
        execute format('create policy tenant_isolation on wg.%I to wg_tenant_app using (site_id in (select id from wg.site)) with check (site_id in (select id from wg.site))', t);
    end loop;
end $$;
insert into wg.role_permission (role, permission) values
 ('operator','chlorination.record'), ('engineer','chlorination.record'), ('admin','chlorination.record'),
 ('engineer','chlorination.approve'), ('admin','chlorination.approve')
on conflict do nothing;
