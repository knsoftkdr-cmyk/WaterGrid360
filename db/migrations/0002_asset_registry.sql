-- Asset & tag registry (backlog DATA-01, DATA-02, EDGE-01, EDGE-03)
-- Hierarchy: tenant -> scheme -> site -> device -> tag

create table wg.tenant (
    id          uuid primary key default gen_random_uuid(),
    code        text not null unique,
    name        text not null,
    created_at  timestamptz not null default now()
);

create table wg.scheme (
    id          uuid primary key default gen_random_uuid(),
    tenant_id   uuid not null references wg.tenant(id),
    code        text not null,
    name        text not null,
    state       text,
    district    text,
    mandal      text,
    created_at  timestamptz not null default now(),
    unique (tenant_id, code)
);

create table wg.site (
    id          uuid primary key default gen_random_uuid(),
    scheme_id   uuid not null references wg.scheme(id),
    code        text not null,
    name        text not null,
    name_te     text,
    site_type   text not null check (site_type in (
                    'intake', 'wtp', 'pump_house', 'glbr', 'glsr', 'sump',
                    'trunk_main', 'branch_line', 'bulk_industrial', 'municipal_supply',
                    'housing', 'office')),
    location    extensions.geography(Point, 4326),
    status      text not null default 'active' check (status in ('active', 'inactive', 'planned')),
    notes       text,
    created_at  timestamptz not null default now(),
    unique (scheme_id, code)
);

-- Alternative spellings seen in Mirrant, documents and government records.
create table wg.site_alias (
    site_id     uuid not null references wg.site(id) on delete cascade,
    alias       text not null,
    source      text not null,
    primary key (site_id, alias)
);

create table wg.device (
    id                  uuid primary key default gen_random_uuid(),
    site_id             uuid not null references wg.site(id),
    code                text not null unique,
    name                text not null,
    vendor              text not null default 'mirrant',
    vendor_device_id    text unique,          -- e.g. MA263FM_H2; null until mapped
    vendor_device_type  text,                 -- Mirrant page type: custom_sections_01, flowmeter_093, generic01
    status              text not null default 'active'
                        check (status in ('active', 'stale', 'inactive', 'pending_mapping')),
    added_on            date,
    last_calibration_on date,
    notes               text,
    created_at          timestamptz not null default now()
);
create index device_site_idx on wg.device(site_id);

create table wg.tag (
    id              uuid primary key default gen_random_uuid(),
    device_id       uuid not null references wg.device(id),
    code            text not null,            -- stable WaterGrid code, e.g. FM1_FLOW_RATE
    name            text not null,
    quantity        text not null check (quantity in (
                        'level', 'pressure', 'flow_rate', 'volume', 'ph', 'turbidity',
                        'chlorine', 'energy', 'runtime', 'state', 'digital', 'unknown')),
    unit            text,
    kind            text not null check (kind in (
                        'instant', 'counter', 'daily_counter', 'monthly_counter', 'state', 'digital')),
    range_min       double precision,         -- expected physical range; used by quality rules
    range_max       double precision,
    vendor_label    text,                     -- label as shown in Mirrant
    created_at      timestamptz not null default now(),
    unique (device_id, code)
);
create index tag_device_idx on wg.tag(device_id);
