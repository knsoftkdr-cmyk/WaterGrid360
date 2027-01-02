-- Source automation: approved seasonal calendar, one-time source facts, and links to confirmed incidents.
-- No season dates, requirements or thresholds are seeded.
create table wg.season_calendar (
    id                 uuid primary key default gen_random_uuid(),
    scheme_id          uuid not null references wg.scheme(id),
    season             text not null check (season in ('pre_monsoon','post_monsoon')),
    start_month        int not null check (start_month between 1 and 12),
    start_day          int not null check (start_day between 1 and 31),
    end_month          int not null check (end_month between 1 and 12),
    end_day            int not null check (end_day between 1 and 31),
    due_days           int not null check (due_days between 0 and 90),
    approval_reference text not null,
    status             text not null default 'draft' check (status in ('draft','approved','retired')),
    created_by         text not null,
    created_at         timestamptz not null default now(),
    approved_by        text,
    approved_at        timestamptz
);
create unique index season_calendar_one_approved on wg.season_calendar(scheme_id, season) where status = 'approved';
alter table wg.season_calendar enable row level security;
create policy tenant_isolation on wg.season_calendar to wg_tenant_app
    using (scheme_id in (select id from wg.scheme)) with check (scheme_id in (select id from wg.scheme));

alter table wg.water_source
    add column required_mld double precision check (required_mld > 0),
    add column required_ref text,
    add column required_by text,
    add column shortages_checked_on date,
    add column shortages_checked_by text;

alter table wg.source_shortage add column incident_id uuid references wg.incident(id);
create unique index source_shortage_incident on wg.source_shortage(source_id, incident_id);
