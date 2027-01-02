-- RSFP inspections. Checklists are approved SOPs, visits are maintenance records, defects are incidents.
create table wg.rsfp_item (
    id uuid primary key default gen_random_uuid(),
    site_id uuid not null references wg.site(id),
    name text not null check (length(name) between 2 and 100),
    category text not null check (category in ('pump','motor','valve','lubrication','filter_media','under_drain',
        'gallery','hygiene','mechanical','electrical')),
    device_id uuid references wg.device(id),
    filter_id uuid references wg.filter_unit(id),
    sop_family uuid not null,
    schedule_id uuid not null unique references wg.maintenance_schedule(id),
    created_by text not null
);
create unique index rsfp_item_name on wg.rsfp_item(site_id, lower(name));
create table wg.rsfp_inspection (
    id uuid primary key default gen_random_uuid(),
    item_id uuid not null references wg.rsfp_item(id),
    sop_id uuid not null references wg.sop_document(id),          -- the exact version used
    record_id uuid not null references wg.maintenance_record(id),
    operator text not null, at timestamptz not null default now(),
    readings jsonb not null                                        -- what the sensors showed, or that they showed nothing
);
create table wg.rsfp_defect (
    id uuid primary key default gen_random_uuid(),
    item_id uuid not null references wg.rsfp_item(id),
    task_text text not null,
    severity text not null check (severity in ('low','medium','high','critical')),
    incident_id uuid not null references wg.incident(id),
    raised_by text not null, raised_at timestamptz not null default now()
);
create table wg.rsfp_finding (
    inspection_id uuid not null references wg.rsfp_inspection(id),
    position int not null, task_text text not null,
    result text not null check (result in ('normal','defect','not_inspected','not_applicable')),
    note text, defect_id uuid references wg.rsfp_defect(id),
    primary key (inspection_id, position)
);
alter table wg.rsfp_item enable row level security;
create policy tenant_isolation on wg.rsfp_item to wg_tenant_app
    using (site_id in (select id from wg.site)) with check (site_id in (select id from wg.site));
do $$ declare t text; begin
  foreach t in array array['rsfp_inspection','rsfp_defect'] loop
    execute format('alter table wg.%I enable row level security', t);
    execute format('create policy tenant_isolation on wg.%I to wg_tenant_app using (item_id in (select id from wg.rsfp_item)) with check (item_id in (select id from wg.rsfp_item))', t);
  end loop;
end $$;
alter table wg.rsfp_finding enable row level security;
create policy tenant_isolation on wg.rsfp_finding to wg_tenant_app
    using (inspection_id in (select id from wg.rsfp_inspection)) with check (inspection_id in (select id from wg.rsfp_inspection));
revoke update, delete on wg.rsfp_inspection, wg.rsfp_finding, wg.rsfp_defect from wg_tenant_app;
