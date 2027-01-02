-- Seasonal (pre/post-monsoon) assessments of a water source. No season dates or readings are seeded.
create table wg.source_level_sensor (
    source_id  uuid primary key references wg.water_source(id) on delete cascade,
    tag_id     uuid not null unique references wg.tag(id),
    basis      text not null check (basis in ('height','depth')),
    note       text not null,
    mapped_by  text not null,
    mapped_at  timestamptz not null default now()
);
create table wg.source_seasonal (
    id                 uuid primary key default gen_random_uuid(),
    source_id          uuid not null references wg.water_source(id) on delete cascade,
    season             text not null check (season in ('pre_monsoon','post_monsoon')),
    year               int not null,
    window_start       date not null,
    window_end         date not null,
    due_date           date not null,
    status             text not null default 'scheduled' check (status in ('scheduled','submitted','verified','rejected')),
    data_source        text check (data_source in ('sensor','manual')),
    tag_id             uuid references wg.tag(id),
    level              double precision,
    level_unit         text,
    level_basis        text check (level_basis in ('height','depth')),
    measured_at        timestamptz,
    availability_mld   double precision check (availability_mld >= 0),
    availability_ref   text,
    observations       text,
    filename           text,
    content_type       text,
    sha256             text,
    data               bytea,
    official_level     double precision,
    official_mld       double precision check (official_mld >= 0),
    official_ref       text,
    decision_note      text,
    scheduled_by       text not null,
    submitted_by       text,
    decided_by         text,
    decided_at         timestamptz,
    unique (source_id, season, year),
    check (window_start <= window_end and window_end <= due_date)
);
do $$
declare t text;
begin
    foreach t in array array['source_level_sensor','source_seasonal'] loop
        execute format('alter table wg.%I enable row level security', t);
        execute format('create policy tenant_isolation on wg.%I to wg_tenant_app using (source_id in (select id from wg.water_source)) with check (source_id in (select id from wg.water_source))', t);
    end loop;
end $$;
