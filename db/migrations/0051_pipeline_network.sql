-- Task 062: pipelines, valves and service areas. Sites (reservoirs, OHTs, pump houses) are reused from wg.site.
-- Nothing is seeded: every route comes from a survey file or an officer's drawing, and counts only once verified.
create table wg.network_feature (
    id          uuid primary key default gen_random_uuid(),
    scheme_id   uuid not null references wg.scheme(id),
    kind        text not null check (kind in ('pipeline','valve','service_area')),
    code        text not null check (length(code) between 1 and 60),
    name        text,
    geom        extensions.geometry(Geometry, 4326) not null,
    length_m    double precision generated always as
                  (case when kind = 'pipeline' then extensions.st_length(geom::extensions.geography) end) stored,
    from_site_id uuid references wg.site(id),
    to_site_id  uuid references wg.site(id),
    site_id     uuid references wg.site(id),              -- reservoir/OHT that serves a service area
    pipe_id     uuid references wg.network_feature(id),   -- pipeline a valve sits on
    area_id     uuid references wg.network_feature(id),   -- service area a pipeline serves
    villages    text[] not null default '{}',
    material    text,
    diameter_mm int check (diameter_mm > 0),
    source      text not null check (source in ('survey','manual')),
    source_ref  text not null check (length(source_ref) >= 3),
    note        text,
    status      text not null default 'pending' check (status in ('pending','verified','rejected','retired')),
    created_by  text not null,
    created_at  timestamptz not null default now(),
    reviewed_by text,
    reviewed_at timestamptz,
    review_note text,
    check (extensions.geometrytype(geom) = any (case kind when 'pipeline' then array['LINESTRING']
              when 'valve' then array['POINT'] else array['POLYGON','MULTIPOLYGON'] end)),
    check (extensions.st_isvalid(geom))
);
create unique index network_feature_code on wg.network_feature(scheme_id, kind, code) where status in ('pending','verified');
alter table wg.network_feature enable row level security;
create policy tenant_isolation on wg.network_feature to wg_tenant_app
    using (scheme_id in (select id from wg.scheme)) with check (scheme_id in (select id from wg.scheme));
