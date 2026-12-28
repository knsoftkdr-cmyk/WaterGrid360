-- Task 154: share of one physical asset or corridor between schemes.
create table wg.asset_share (
    id            uuid primary key default gen_random_uuid(),
    tenant_id     uuid references wg.tenant(id),
    component_id  uuid references wg.site_component(id) on delete cascade,
    corridor_id   uuid references wg.main_corridor(id) on delete cascade,
    scheme        text not null,
    share_pct     numeric(5, 2) not null check (share_pct > 0 and share_pct <= 100),
    is_host       boolean not null default false,
    rationale     text not null,
    duties        text not null,
    created_by    text not null,
    created_at    timestamptz not null default now(),
    check ((component_id is null) <> (corridor_id is null))
);
create unique index asset_share_scheme on wg.asset_share (coalesce(component_id, corridor_id), lower(scheme));
create unique index asset_share_host on wg.asset_share (coalesce(component_id, corridor_id)) where is_host;
alter table wg.asset_share enable row level security;
create policy tenant_isolation on wg.asset_share to wg_tenant_app
    using (wg.tenant_ok(tenant_id)) with check (wg.tenant_ok(tenant_id));
revoke all on wg.asset_share from wg_tenant_app;
grant select, insert, update, delete on wg.asset_share to wg_tenant_app;
