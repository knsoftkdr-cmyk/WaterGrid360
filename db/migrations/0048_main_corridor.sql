-- Task 151: one row per physical raw or gravity main corridor, so it is counted once.
create table wg.main_corridor (
    id           uuid primary key default gen_random_uuid(),
    tenant_id    uuid references wg.tenant(id),
    name         text not null,
    main_type    text not null check (main_type in ('raw_main', 'gravity_main')),
    category     text check (category in ('jjm', 'legacy')),
    length_km    numeric(8, 3) not null check (length_km > 0),
    overlap_km   numeric(8, 3) not null default 0 check (overlap_km >= 0 and overlap_km <= length_km),
    verified     boolean not null default false,
    difficulty   text not null default 'normal' check (difficulty in ('normal', 'difficult')),
    rate_staff   numeric(7, 3) check (rate_staff > 0),
    rate_km      numeric(7, 2) check (rate_km > 0),
    rate_reason  text,
    shared_with  text,
    created_by   text not null,
    created_at   timestamptz not null default now(),
    check ((rate_staff is null) = (rate_km is null))
);
create unique index main_corridor_name on wg.main_corridor (tenant_id, lower(name)) nulls not distinct;
alter table wg.main_corridor enable row level security;
create policy tenant_isolation on wg.main_corridor to wg_tenant_app
    using (wg.tenant_ok(tenant_id)) with check (wg.tenant_ok(tenant_id));
revoke all on wg.main_corridor from wg_tenant_app;
grant select, insert, update, delete on wg.main_corridor to wg_tenant_app;
