-- Main pipeline patrols and distribution inspections. SOPs, schedules, records and incidents are the existing ones.
create table wg.net_item (
    id uuid primary key default gen_random_uuid(),
    scheme_id uuid not null references wg.scheme(id),
    mode text not null check (mode in ('main','distribution')),
    name text not null check (length(name) between 2 and 150),
    main_type text check (main_type in ('raw','gravity','rising')),
    pipeline_id uuid references wg.network_feature(id),
    link_from text, link_to text,                 -- one of the diagram connections; these have no mapped route
    area_id uuid references wg.network_feature(id),
    valve_id uuid references wg.network_feature(id),
    village text,
    sop_family uuid not null,
    schedule_id uuid not null unique references wg.maintenance_schedule(id),
    created_by text not null,
    check (mode <> 'main' or (main_type is not null and num_nonnulls(pipeline_id, link_from) = 1)),
    check (mode <> 'distribution' or num_nonnulls(area_id, valve_id, village) >= 1)
);
create unique index net_item_name on wg.net_item(scheme_id, mode, lower(name));
create table wg.net_inspection (
    id uuid primary key default gen_random_uuid(),
    item_id uuid not null references wg.net_item(id),
    sop_id uuid not null references wg.sop_document(id),
    record_id uuid not null references wg.maintenance_record(id),
    operator text not null, at timestamptz not null default now(),
    lat double precision check (lat between -90 and 90), lon double precision check (lon between -180 and 180),
    gps_accuracy_m double precision, readings jsonb not null
);
create table wg.net_defect (
    id uuid primary key default gen_random_uuid(),
    item_id uuid not null references wg.net_item(id),
    task_text text not null, severity text not null,
    incident_id uuid not null references wg.incident(id),
    lat double precision, lon double precision,
    raised_by text not null, raised_at timestamptz not null default now()
);
create table wg.net_finding (
    inspection_id uuid not null references wg.net_inspection(id),
    position int not null, task_text text not null,
    result text not null check (result in ('normal','defect','not_inspected','not_applicable')),
    note text, defect_id uuid references wg.net_defect(id),
    primary key (inspection_id, position)
);
create table wg.net_interruption (
    id uuid primary key default gen_random_uuid(),
    item_id uuid not null references wg.net_item(id),
    incident_id uuid not null references wg.incident(id),
    started_at timestamptz not null, ended_at timestamptz,
    note text not null, restore_note text, recorded_by text not null, restored_by text,
    check (ended_at is null or ended_at >= started_at)
);
create unique index net_one_open_interruption on wg.net_interruption(item_id) where ended_at is null;
alter table wg.net_item enable row level security;
create policy tenant_isolation on wg.net_item to wg_tenant_app
    using (scheme_id in (select id from wg.scheme)) with check (scheme_id in (select id from wg.scheme));
do $$ declare t text; begin
  foreach t in array array['net_inspection','net_defect','net_interruption'] loop
    execute format('alter table wg.%I enable row level security', t);
    execute format('create policy tenant_isolation on wg.%I to wg_tenant_app using (item_id in (select id from wg.net_item)) with check (item_id in (select id from wg.net_item))', t);
  end loop;
end $$;
alter table wg.net_finding enable row level security;
create policy tenant_isolation on wg.net_finding to wg_tenant_app
    using (inspection_id in (select id from wg.net_inspection)) with check (inspection_id in (select id from wg.net_inspection));
revoke update, delete on wg.net_inspection, wg.net_finding, wg.net_defect from wg_tenant_app;
revoke delete on wg.net_interruption from wg_tenant_app;
