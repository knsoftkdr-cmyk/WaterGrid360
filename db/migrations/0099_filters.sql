-- Rapid sand filters: monitoring, operating checklist and backwash records. Nothing here operates equipment.
create sequence wg.backwash_ref_seq;
create table wg.filter_unit (
    id                 uuid primary key default gen_random_uuid(),
    site_id            uuid not null references wg.site(id),
    name               text not null check (length(name) between 2 and 60),
    sop_id             uuid not null references wg.sop_document(id),   -- approved SOP the limits come from
    limit_source       text not null check (length(limit_source) between 3 and 200),
    head_loss_limit    numeric check (head_loss_limit > 0),
    backwash_hours     integer check (backwash_hours between 1 and 720),
    inlet_valve_tag    uuid references wg.tag(id),
    outlet_valve_tag   uuid references wg.tag(id),
    level_tag          uuid references wg.tag(id),
    head_loss_tag      uuid references wg.tag(id),
    inlet_turbidity_tag  uuid references wg.tag(id),
    outlet_turbidity_tag uuid references wg.tag(id),
    updated_by         text not null,
    updated_at         timestamptz not null default now()
);
create unique index filter_unit_name on wg.filter_unit(site_id, lower(name));
create table wg.filter_check (
    id           uuid primary key default gen_random_uuid(),
    filter_id    uuid not null references wg.filter_unit(id),
    sop_id       uuid not null references wg.sop_document(id),      -- exact version used
    operator     text not null,
    shift        text not null check (shift in ('morning', 'afternoon', 'night')),
    sand_bed     text not null check (sand_bed in ('good', 'attention')),
    media        text not null check (media in ('good', 'attention')),
    observations text check (length(observations) <= 1000),
    done_tasks   uuid[] not null,
    at           timestamptz not null default clock_timestamp()
);
create table wg.filter_backwash (
    id            uuid primary key default gen_random_uuid(),
    ref           text not null unique default 'BW-' || lpad(nextval('wg.backwash_ref_seq')::text, 5, '0'),
    filter_id     uuid not null references wg.filter_unit(id),
    sop_id        uuid not null references wg.sop_document(id),
    started_at    timestamptz not null,
    ended_at      timestamptz not null,
    observations  text not null check (length(observations) between 3 and 1000),
    evidence      bytea,
    evidence_type text,
    status        text not null default 'submitted' check (status in ('submitted', 'approved', 'rejected')),
    recorded_by   text not null,
    recorded_at   timestamptz not null default now(),
    reviewed_by   text,
    reviewed_at   timestamptz,
    review_note   text check (length(review_note) <= 500),
    check (ended_at > started_at),
    check (reviewed_by is null or lower(reviewed_by) <> lower(recorded_by))
);
create unique index filter_backwash_once on wg.filter_backwash(filter_id, started_at) where status <> 'rejected';
-- the review task raised for a filter is an ordinary incident
create table wg.filter_alarm (
    filter_id   uuid not null references wg.filter_unit(id),
    reason      text not null check (reason in ('head_loss', 'due')),
    incident_id uuid not null references wg.incident(id) on delete cascade,
    raised_at   timestamptz not null default now(),
    primary key (filter_id, reason, incident_id)
);
alter table wg.filter_unit enable row level security;
create policy tenant_isolation on wg.filter_unit to wg_tenant_app
    using (site_id in (select id from wg.site)) with check (site_id in (select id from wg.site));
do $$ declare t text; begin
  foreach t in array array['filter_check', 'filter_backwash', 'filter_alarm'] loop
    execute format('alter table wg.%I enable row level security', t);
    execute format('create policy tenant_isolation on wg.%I to wg_tenant_app using (filter_id in (select id from '
                   'wg.filter_unit)) with check (filter_id in (select id from wg.filter_unit))', t);
  end loop;
end $$;
revoke all on wg.filter_unit, wg.filter_check, wg.filter_backwash, wg.filter_alarm from wg_tenant_app;
grant select, insert, update on wg.filter_unit to wg_tenant_app;
grant select, insert on wg.filter_check, wg.filter_alarm to wg_tenant_app;
grant select, insert, update on wg.filter_backwash to wg_tenant_app;
grant usage on sequence wg.backwash_ref_seq to wg_tenant_app;
