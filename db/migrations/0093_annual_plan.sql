-- Annual maintenance plan versions. Activities come from the existing schedules; only submitted snapshots are stored.
create table wg.maintenance_plan (
    id            uuid primary key default gen_random_uuid(),
    scheme_id     uuid not null references wg.scheme(id),
    year          integer not null check (year between 2020 and 2100),
    version       integer not null,
    status        text not null default 'submitted' check (status in ('submitted', 'approved', 'returned')),
    items         jsonb not null,
    submitted_by  text not null,
    submitted_at  timestamptz not null default now(),
    reviewed_by   text,
    reviewed_at   timestamptz,
    review_note   text check (length(review_note) <= 500),
    unique (scheme_id, year, version),
    check (reviewed_by is null or lower(reviewed_by) <> lower(submitted_by))
);
create unique index maintenance_plan_one_open on wg.maintenance_plan(scheme_id, year) where status = 'submitted';
alter table wg.maintenance_plan enable row level security;
create policy tenant_isolation on wg.maintenance_plan to wg_tenant_app
    using (scheme_id in (select id from wg.scheme)) with check (scheme_id in (select id from wg.scheme));
revoke all on wg.maintenance_plan from wg_tenant_app;
grant select, insert on wg.maintenance_plan to wg_tenant_app;
grant update (status, reviewed_by, reviewed_at, review_note) on wg.maintenance_plan to wg_tenant_app;
